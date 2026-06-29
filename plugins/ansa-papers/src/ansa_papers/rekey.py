"""Citekey recomputation pass.

`verify` rewrites a paper's metadata in place but deliberately leaves the
citekey untouched (citekeys appear in PDF filenames and may be referenced
externally). After a bulk verify run, citekeys derived from the old
(wrong) metadata can drift from the new title/year/first-author.

`rekey` is the identity-update pass: derive a fresh citekey from the
current metadata, rename *every* managed file (pdf, ocr/text sidecar,
scratchpad), and update *every* file_ref to match — atomically, rolling
back any moves already made if a later one fails.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ansa_cli.client import Client, ClientError
from ansa_papers.importers import make_citekey, unique_citekey


@dataclass
class RekeyResult:
    paper_id: str
    old_citekey: str | None
    new_citekey: str | None
    status: str  # unchanged | renamed | renamed-with-warning |
                 # collision-resolved | would-rename | failed:<reason>
    warnings: list[str]


@dataclass
class _Move:
    """A planned rename of one managed file within a single storage root."""
    root: str
    src_rel: str
    dst_rel: str
    ref_field: str | None  # property to repoint at the new path, if any
    new_path: str          # full storage path written into the ref
    warn_if_missing: str | None  # warning token to emit if src is absent


def _first_author_name(client: Client, paper_id: str) -> str | None:
    edges = client.list_edges(source=paper_id, type="authored_by")
    if not edges:
        return None
    edges_sorted = sorted(
        edges, key=lambda e: (e.get("properties") or {}).get("position", 1_000_000),
    )
    target_id = edges_sorted[0]["target"]
    try:
        author = client.get_node(target_id)
    except ClientError:
        return None
    return (author.get("properties") or {}).get("name")


def compute_proposed_citekey(client: Client, paper: dict) -> str | None:
    """Return the natural citekey for `paper` based on current metadata.

    Returns None if title is missing. Does **not** apply collision
    suffixes — that's `rekey_paper`'s job once it knows whether a rename
    is actually happening.
    """
    props = paper.get("properties") or {}
    title = props.get("title")
    if not title:
        return None
    year = props.get("year")
    first = _first_author_name(client, paper["id"]) or "anon"
    return make_citekey(first_author=first, year=year, title=title)


def _suffix(rel: str, default: str) -> str:
    return f".{rel.rsplit('.', 1)[-1]}" if "." in rel else default


def _build_plan(props: dict, *, old_citekey: str | None, new_citekey: str) -> list[_Move]:
    """Plan the rename of every managed file from old → new citekey.

    Each file's source is taken from its file_ref path when present, falling
    back to the ``<old_citekey>.<ext>`` convention so legacy papers and
    sidecars without an explicit ref still move. The destination always keys
    on the new citekey.
    """
    plan: list[_Move] = []

    # PDF — ref under `pdf`, root `pdfs`.
    pdf = props.get("pdf")
    pdf_path = pdf.get("path") if isinstance(pdf, dict) else None
    if pdf_path or old_citekey:
        src_rel = pdf_path.split("/", 2)[-1] if pdf_path else f"{old_citekey}.pdf"
        suffix = _suffix(src_rel, ".pdf")
        plan.append(_Move(
            root="pdfs", src_rel=src_rel, dst_rel=f"{new_citekey}{suffix}",
            ref_field="pdf" if isinstance(pdf, dict) else None,
            new_path=f"papers/pdfs/{new_citekey}{suffix}", warn_if_missing=None,
        ))

    # OCR sidecar — ref under `text`, root `ocr`. Falls back to the
    # <old>.txt convention when no explicit `text` ref exists.
    text = props.get("text")
    text_path = text.get("path") if isinstance(text, dict) else None
    if text_path or old_citekey:
        src_rel = text_path.split("/", 2)[-1] if text_path else f"{old_citekey}.txt"
        suffix = _suffix(src_rel, ".txt")
        plan.append(_Move(
            root="ocr", src_rel=src_rel, dst_rel=f"{new_citekey}{suffix}",
            ref_field="text" if isinstance(text, dict) else None,
            new_path=f"papers/ocr/{new_citekey}{suffix}", warn_if_missing=None,
        ))

    # Scratchpad — bare string `scratchpad_path`, root `scratchpads`. Warn
    # when the ref is set but the file is gone (it may have been deleted
    # out-of-band); skip silently when no scratchpad was ever stamped.
    scratchpad_path = props.get("scratchpad_path")
    if isinstance(scratchpad_path, str) and scratchpad_path:
        src_rel = scratchpad_path.split("/", 2)[-1]
        suffix = _suffix(src_rel, ".md")
        plan.append(_Move(
            root="scratchpads", src_rel=src_rel, dst_rel=f"{new_citekey}{suffix}",
            ref_field="scratchpad_path",
            new_path=f"papers/scratchpads/{new_citekey}{suffix}",
            warn_if_missing="scratchpad-missing",
        ))

    return plan


def rekey_paper(
    client: Client, paper_id: str, *, dry_run: bool = False,
) -> RekeyResult:
    """Recompute citekey + rename every managed file, atomically.

    All managed files (pdf, ocr/text, scratchpad) are renamed and every
    corresponding file_ref is repointed in a single node update. If any
    move fails, the moves already made are rolled back and the DB is left
    untouched. A pre-existing destination is overwritten: the new citekey
    is collision-free among papers (see `unique_citekey`), so any file
    already sitting there is a confirmed orphan.
    """
    paper = client.get_node(paper_id)
    props = paper.get("properties") or {}
    old_citekey = props.get("citekey")

    base = compute_proposed_citekey(client, paper)
    if base is None:
        return RekeyResult(
            paper_id=paper_id, old_citekey=old_citekey, new_citekey=None,
            status="failed:no-title", warnings=[],
        )

    if base == old_citekey:
        return RekeyResult(
            paper_id=paper_id, old_citekey=old_citekey, new_citekey=old_citekey,
            status="unchanged", warnings=[],
        )

    # Resolve collisions. The paper itself doesn't currently own `base`
    # (we just established base != old_citekey), so any conflict is a
    # genuine third-party clash.
    seed = (props.get("pdf") or {}).get("content_hash") or paper_id
    new_citekey = unique_citekey(client, base, content_seed=seed)
    collision = new_citekey != base

    if dry_run:
        return RekeyResult(
            paper_id=paper_id, old_citekey=old_citekey,
            new_citekey=new_citekey, status="would-rename", warnings=[],
        )

    plan = _build_plan(props, old_citekey=old_citekey, new_citekey=new_citekey)
    warnings: list[str] = []
    done: list[_Move] = []

    try:
        for mv in plan:
            try:
                present = client.head_file("papers", mv.root, mv.src_rel) is not None
            except ClientError:
                present = False
            if not present:
                if mv.warn_if_missing:
                    warnings.append(mv.warn_if_missing)
                continue
            if mv.src_rel != mv.dst_rel:
                client.move_file(
                    "papers", mv.root, mv.src_rel, mv.dst_rel, overwrite=True,
                )
            done.append(mv)
    except ClientError as e:
        # Roll back every move already made, restoring the original names.
        for mv in reversed(done):
            if mv.src_rel == mv.dst_rel:
                continue
            try:
                client.move_file(
                    "papers", mv.root, mv.dst_rel, mv.src_rel, overwrite=True,
                )
            except ClientError:
                pass
        return RekeyResult(
            paper_id=paper_id, old_citekey=old_citekey, new_citekey=new_citekey,
            status=f"failed:move:{e.status}", warnings=warnings,
        )

    # Update DB: citekey + every ref whose file actually moved.
    new_props: dict[str, Any] = dict(props)
    new_props["citekey"] = new_citekey
    for mv in done:
        if mv.ref_field is None:
            continue
        if mv.ref_field == "scratchpad_path":
            new_props["scratchpad_path"] = mv.new_path
        else:
            ref = dict(props.get(mv.ref_field) or {})
            ref["path"] = mv.new_path
            new_props[mv.ref_field] = ref
    client.update_node(paper_id, properties=new_props)

    if warnings:
        status = "renamed-with-warning"
    elif collision:
        status = "collision-resolved"
    else:
        status = "renamed"
    return RekeyResult(
        paper_id=paper_id, old_citekey=old_citekey,
        new_citekey=new_citekey, status=status, warnings=warnings,
    )
