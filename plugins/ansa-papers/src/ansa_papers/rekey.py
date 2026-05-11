"""Citekey recomputation pass.

`verify` rewrites a paper's metadata in place but deliberately leaves the
citekey untouched (citekeys appear in PDF filenames and may be referenced
externally). After a bulk verify run, citekeys derived from the old
(wrong) metadata can drift from the new title/year/first-author.

`rekey` is the identity-update pass: derive a fresh citekey from the
current metadata, rename the PDF + text sidecar in storage, and update
the paper's `citekey` and `pdf.path`.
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


def rekey_paper(
    client: Client, paper_id: str, *, dry_run: bool = False,
) -> RekeyResult:
    """Recompute citekey + rename storage files atomically.

    Order: move PDF → move sidecar → update DB. If the PDF move fails,
    no DB change. If the sidecar move fails after the PDF moved, the DB
    is still updated and a warning is emitted (sidecars are
    regenerable via `enrich --refresh-text`).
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
    warnings: list[str] = []

    if dry_run:
        return RekeyResult(
            paper_id=paper_id, old_citekey=old_citekey,
            new_citekey=new_citekey, status="would-rename", warnings=warnings,
        )

    # Move PDF if present.
    pdf = props.get("pdf") or {}
    pdf_path = pdf.get("path")
    moved_pdf = False
    if pdf_path and old_citekey:
        try:
            client.move_file(
                "papers", "pdfs",
                f"{old_citekey}.pdf", f"{new_citekey}.pdf",
            )
            moved_pdf = True
        except ClientError as e:
            return RekeyResult(
                paper_id=paper_id, old_citekey=old_citekey,
                new_citekey=new_citekey,
                status=f"failed:pdf-move:{e.status}", warnings=warnings,
            )

    # Move sidecar if present (HEAD first; absence is fine).
    if old_citekey:
        try:
            sidecar = client.head_file("papers", "ocr", f"{old_citekey}.txt")
        except ClientError:
            sidecar = None
        if sidecar is not None:
            try:
                client.move_file(
                    "papers", "ocr",
                    f"{old_citekey}.txt", f"{new_citekey}.txt",
                )
            except ClientError as e:
                warnings.append(f"sidecar-move-failed:{e.status}")

    # Move scratchpad if tracked (HEAD first; absence is fine — file may
    # have been deleted out-of-band, in which case warn + continue).
    scratchpad_path = props.get("scratchpad_path")
    moved_scratchpad = False
    if scratchpad_path and old_citekey:
        try:
            sp_head = client.head_file(
                "papers", "scratchpads", f"{old_citekey}.md",
            )
        except ClientError:
            sp_head = None
        if sp_head is None:
            warnings.append("scratchpad-missing")
        else:
            try:
                client.move_file(
                    "papers", "scratchpads",
                    f"{old_citekey}.md", f"{new_citekey}.md",
                )
                moved_scratchpad = True
            except ClientError as e:
                warnings.append(f"scratchpad-move-failed:{e.status}")

    # Update DB.
    new_props: dict[str, Any] = dict(props)
    new_props["citekey"] = new_citekey
    if moved_pdf and pdf_path:
        new_pdf = dict(pdf)
        new_pdf["path"] = f"papers/pdfs/{new_citekey}.pdf"
        new_props["pdf"] = new_pdf
    if moved_scratchpad:
        new_props["scratchpad_path"] = f"papers/scratchpads/{new_citekey}.md"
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
