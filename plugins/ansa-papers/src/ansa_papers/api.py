"""HTTP routes for the papers plugin.

Mounted on the running FastAPI app via the `ansa_register_routes` hook.

Handlers are sync so FastAPI runs them in its threadpool; this lets us
spin a private event loop inside `Client.for_app(request.app)` without
nesting against the request's running loop. Bulk endpoints return
`StreamingResponse` over NDJSON — each line is a JSON object with a
`type` field: `info` for mid-stream progress events, `result` for the
terminal summary payload (always exactly one).
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import re
import tempfile
from dataclasses import asdict
from pathlib import Path, PurePosixPath
from typing import Annotated
from uuid import UUID

from ansa_api.routes import parse_fields
from ansa_cli.client import Client, ClientError
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, StringConstraints

from ansa_papers.resolution import IDENTIFIER_BATCH_SIZE, resolve_papers

_DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")


class PaperGetBody(BaseModel):
    identifiers: list[Annotated[str, StringConstraints(min_length=1)]] = Field(
        min_length=1,
        max_length=IDENTIFIER_BATCH_SIZE,
    )


class DOIUpdateBody(BaseModel):
    doi: str | None = None
    fetch: bool = True
    dry_run: bool = False
    rebuild_authors: bool = True
    clear: bool = False


class MetadataUpdateBody(BaseModel):
    title: str | None = None
    year: int | None = None
    journal: str | None = None
    abstract: str | None = None
    authors: list[str] | None = None
    clear: list[str] | None = None


# Descriptive fields `paper edit` may unset. `title` is required by the schema
# and identity/storage fields (citekey, doi, pdf, embedding) have their own
# dedicated commands, so neither is clearable here.
CLEARABLE_METADATA_FIELDS = ("year", "journal", "abstract")


class ScratchpadBody(BaseModel):
    body: str


class VerifyBody(BaseModel):
    dry_run: bool = False
    force: bool = False
    no_s2: bool = False
    no_rebuild_authors: bool = False


class BulkVerifyBody(VerifyBody):
    ids: list[str] | None = None
    all: bool = False
    limit: int | None = None


class RekeyBody(BaseModel):
    dry_run: bool = False


class BulkRekeyBody(RekeyBody):
    ids: list[str] | None = None
    all: bool = False
    limit: int | None = None


class AttachmentUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    kind: str | None = None


class EnrichBody(BaseModel):
    ocr: bool = False
    refresh_text: bool = False
    embed: bool = False
    force: bool = False
    model: str | None = None


class BulkEnrichBody(EnrichBody):
    ids: list[str] | None = None
    all_missing: bool = False
    all: bool = False
    limit: int | None = None


class FetchPdfBody(BaseModel):
    tiers: list[str] | None = None
    force: bool = False


class BulkFetchPdfBody(FetchPdfBody):
    ids: list[str] | None = None
    all_missing: bool = False
    limit: int | None = None


_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._\- ]+")


def _sanitize_filename(raw: str) -> str:
    """Strip directory components and dangerous chars; reject empty/'.'/'..'.

    Keeps spaces and the common punctuation users actually put in filenames;
    everything else collapses to underscore. Storage's `_safe_join` is the
    real defense — this is for friendly URLs and predictable on-disk names.
    """
    name = PurePosixPath(raw.replace("\\", "/")).name
    cleaned = _SAFE_FILENAME_RE.sub("_", name).strip()
    if not cleaned or cleaned in (".", ".."):
        raise HTTPException(
            status_code=400, detail=f"invalid filename: {raw!r}",
        )
    return cleaned


def _require_attachment(graph, attachment_id: str):
    try:
        uid = UUID(attachment_id)
    except ValueError:
        raise HTTPException(
            status_code=404, detail=f"attachment {attachment_id} not found",
        )
    node = graph.get_node(uid)
    if node is None or node.type != "attachment":
        raise HTTPException(
            status_code=404, detail=f"attachment {attachment_id} not found",
        )
    return node


def _attachment_rel(paper_id: str, filename: str) -> str:
    return f"{paper_id}/{filename}"


def _attachment_file_ref(paper_id: str, filename: str) -> dict:
    return {
        "kind": "file_ref",
        "path": f"papers/attachments/{_attachment_rel(paper_id, filename)}",
        "managed_by_plugin": "papers",
    }


def _serialize_attachment(node, *, paper_id: str | None = None) -> dict:
    """Attachment node → JSON dict. `paper_id` filled when known by caller."""
    props = dict(node.properties or {})
    return {
        "id": str(node.id),
        "type": node.type,
        "paper_id": paper_id,
        "filename": props.get("filename"),
        "kind": props.get("kind"),
        "mime_type": props.get("mime_type"),
        "title": props.get("title"),
        "description": props.get("description"),
        "size_bytes": props.get("size_bytes"),
        "provenance": node.provenance,
        "created_at": node.created_at.isoformat() if node.created_at else None,
        "updated_at": node.updated_at.isoformat() if node.updated_at else None,
    }


def _paper_for_attachment(graph, attachment_node) -> str | None:
    """Walk `attached_to` to the paper this attachment belongs to."""
    for _edge, neighbor in graph.neighbors(
        attachment_node.id, edge_type="attached_to", direction="out",
    ):
        if neighbor.type == "paper":
            return str(neighbor.id)
    return None


def _require_paper(graph, paper_id: str) -> None:
    """404 if `paper_id` is not a paper (or not a valid UUID)."""
    try:
        uid = UUID(paper_id)
    except ValueError:
        raise HTTPException(status_code=404, detail=f"paper {paper_id} not found")
    node = graph.get_node(uid)
    if node is None or node.type != "paper":
        raise HTTPException(status_code=404, detail=f"paper {paper_id} not found")


def _resolve_targets(
    client: Client, *, ids: list[str] | None, all_flag: bool, limit: int | None,
) -> list[str]:
    """Resolve a bulk selector to an explicit list of paper IDs.

    Validates that any provided IDs exist (404 if not). With `all_flag`,
    runs a `paper` query and applies `limit`. Mutually exclusive — raises
    400 if neither or both are supplied.
    """
    if bool(ids) == bool(all_flag):
        raise HTTPException(
            status_code=400,
            detail="provide exactly one of: ids, all",
        )
    if ids:
        # Validate each id; a single bad id 404s the whole bulk request.
        for pid in ids:
            try:
                node = client.get_node(pid)
            except ClientError as e:
                raise HTTPException(status_code=e.status, detail=e.detail)
            if node.get("type") != "paper":
                raise HTTPException(
                    status_code=404, detail=f"paper {pid} not found",
                )
        return list(ids)
    papers = client.query({"type": "paper", "limit": limit or 100000})
    out = [p["id"] for p in papers]
    if limit:
        out = out[:limit]
    return out


def _split_authors(raw: str | None) -> list[str] | None:
    if not raw:
        return None
    parts = [p.strip() for p in re.split(r"\s+and\s+|;", raw) if p.strip()]
    return parts or None


def _summary_to_dict(summary, paper_id: str | None) -> dict:
    return {
        "paper_id": paper_id,
        "papers_added": summary.papers_added,
        "authors_added": summary.authors_added,
        "edges_added": summary.edges_added,
        "skipped": summary.skipped,
        "paper_ids": summary.paper_ids,
        "pdf_fetch": getattr(summary, "pdf_fetch", None),
        "warnings": getattr(summary, "warnings", None) or [],
    }


# Response-shaping helpers: route responses match the CLI's stdout shape
# so both the static and the dynamic CLI can render via plain JSON dump.
# `Client.verify_paper` / `rekey_paper` / `enrich_paper` and the bulk
# streaming variants return these shapes too.

def _trim_verify_row(row: dict) -> dict:
    trimmed = {
        "id": row["paper_id"],
        "citekey": row.get("citekey"),
        "status": row["status"],
        "source": row.get("source"),
        "score": row.get("score"),
    }
    old_t = row.get("old_title")
    new_t = row.get("new_title")
    if old_t != new_t and new_t:
        trimmed["old_title"] = old_t
        trimmed["new_title"] = new_t
    return trimmed


def _verify_summary(rows: list[dict], *, dry_run: bool) -> dict:
    matched = sum(1 for r in rows if r["status"] == "matched")
    skipped = sum(1 for r in rows if r["status"].startswith("skipped"))
    failed = sum(1 for r in rows if r["status"].startswith("failed"))
    return {
        "total": len(rows),
        "matched": matched,
        "skipped": skipped,
        "failed": failed,
        "dry_run": dry_run,
        "results": [_trim_verify_row(r) for r in rows],
    }


def _trim_rekey_row(row: dict) -> dict:
    trimmed = {
        "id": row["paper_id"],
        "old_citekey": row.get("old_citekey"),
        "new_citekey": row.get("new_citekey"),
        "status": row["status"],
    }
    if row.get("warnings"):
        trimmed["warnings"] = row["warnings"]
    return trimmed


def _rekey_summary(scanned: int, rows: list[dict], *, dry_run: bool) -> dict:
    return {
        "scanned": scanned,
        "changed": len(rows),
        "dry_run": dry_run,
        "results": [_trim_rekey_row(r) for r in rows],
    }


def _trim_ocr_row(row: dict) -> dict:
    return {
        "id": row["paper_id"],
        "citekey": row.get("citekey"),
        "status": row["status"],
    }


def _trim_embed_row(row: dict) -> dict:
    return {
        "id": row["paper_id"],
        "citekey": row.get("citekey"),
        "status": row["status"],
        "dim": row.get("dim", 0),
    }


def register(app: FastAPI) -> None:
    @app.post("/api/papers/get")
    def papers_get(
        body: PaperGetBody,
        request: Request,
        summary: bool = False,
        fields: str | None = None,
    ):
        """Resolve literal citekeys, UUIDs, or DOIs without mutating the graph."""
        matches = resolve_papers(
            request.app.state.graph, body.identifiers, summary=summary, fields=parse_fields(fields),
        )
        single = len(body.identifiers) == 1
        result = []
        for identifier, papers in zip(body.identifiers, matches, strict=True):
            if len(papers) == 1:
                result.append(papers[0])
                continue

            if papers:
                error = {
                    "identifier": identifier,
                    "status": 409,
                    "error": "ambiguous paper identifier",
                    "candidates": sorted(str(paper.id) for paper in papers),
                }
            else:
                error = {
                    "identifier": identifier,
                    "status": 404,
                    "error": "paper not found",
                }
            if single:
                raise HTTPException(status_code=error["status"], detail=error)
            result.append(error)
        return result[0] if single else result

    @app.post("/api/papers/import")
    def papers_import(
        request: Request,
        pdf: UploadFile | None = File(None),
        bib: Annotated[UploadFile | None, File()] = None,
        doi: str | None = Form(None),
        arxiv: str | None = Form(None),
        title: str | None = Form(None),
        authors: str | None = Form(None),
        year: int | None = Form(None),
        citekey: str | None = Form(None),
        provenance: str | None = Form(None),
        enrich_crossref: bool = Form(True),
        fetch_pdf: bool = Form(True),
    ):
        sources = [bool(pdf), bool(bib), bool(doi), bool(arxiv)]
        if sum(sources) != 1:
            raise HTTPException(
                status_code=400,
                detail="provide exactly one of: pdf upload, bib upload, doi, arxiv",
            )

        client = Client.for_app(request.app)
        try:
            if bib is not None:
                from ansa_papers.importers import import_bibtex

                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / "import.bib"
                    path.write_bytes(bib.file.read())
                    summary = import_bibtex(client, path, provenance=provenance or "bibtex-import")
            elif pdf is not None:
                # UploadFile.file is a SpooledTemporaryFile; safe to read sync.
                data = pdf.file.read()
                if not data:
                    raise HTTPException(status_code=400, detail="empty pdf upload")
                with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
                    tmp.write(data)
                    tmp_path = Path(tmp.name)
                try:
                    from ansa_papers.importers import import_pdf

                    summary = import_pdf(
                        client, tmp_path,
                        title=title,
                        authors=_split_authors(authors),
                        year=year,
                        citekey=citekey,
                        enrich_crossref=enrich_crossref,
                        provenance=provenance or "pdf-drop-web",
                    )
                finally:
                    tmp_path.unlink(missing_ok=True)
            elif doi:
                if not _DOI_RE.match(doi.strip()):
                    raise HTTPException(status_code=400, detail=f"invalid DOI: {doi!r}")
                from ansa_papers.importers import import_doi

                summary = import_doi(
                    client, doi.strip(),
                    provenance=provenance or "crossref-import-web",
                    fetch_pdf=fetch_pdf,
                )
            else:
                from ansa_papers.importers import import_arxiv

                summary = import_arxiv(
                    client, arxiv.strip(),
                    provenance=provenance or "arxiv-import-web",
                    fetch_pdf=fetch_pdf,
                )
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))
        finally:
            client.close()

        paper_id = summary.paper_ids[0] if summary.paper_ids else None
        return _summary_to_dict(summary, paper_id)

    @app.get("/api/papers/{paper_id}/scratchpad")
    def papers_get_scratchpad(paper_id: str, request: Request):
        graph = request.app.state.graph
        from uuid import UUID

        node = graph.get_node(UUID(paper_id))
        if node is None or node.type != "paper":
            raise HTTPException(status_code=404, detail=f"paper {paper_id} not found")
        props = dict(node.properties or {})
        citekey = props.get("citekey") or paper_id
        rel = f"{citekey}.md"
        stored_path = props.get("scratchpad_path")

        try:
            full = graph.storage.get("papers", "scratchpads", rel)
        except Exception:
            full = None

        if full is None:
            title = props.get("title") or ""
            stub = f"# {citekey} — {title}\n\n"
            full = graph.storage.put(
                "papers", "scratchpads", rel, stub.encode("utf-8"),
            )
            new_path = f"papers/scratchpads/{rel}"
            if stored_path != new_path:
                props["scratchpad_path"] = new_path
                node.properties = props
                graph.update_node(node)

        body = full.read_text(encoding="utf-8")
        return {
            "path": f"papers/scratchpads/{rel}",
            "body": body,
            "mtime": full.stat().st_mtime,
        }

    @app.put("/api/papers/{paper_id}/scratchpad")
    def papers_put_scratchpad(paper_id: str, body: ScratchpadBody, request: Request):
        graph = request.app.state.graph
        from uuid import UUID

        node = graph.get_node(UUID(paper_id))
        if node is None or node.type != "paper":
            raise HTTPException(status_code=404, detail=f"paper {paper_id} not found")
        props = dict(node.properties or {})
        citekey = props.get("citekey") or paper_id
        rel = f"{citekey}.md"
        full = graph.storage.put(
            "papers", "scratchpads", rel, body.body.encode("utf-8"),
        )
        new_path = f"papers/scratchpads/{rel}"
        if props.get("scratchpad_path") != new_path:
            props["scratchpad_path"] = new_path
            node.properties = props
            graph.update_node(node)
        return {
            "path": new_path,
            "mtime": full.stat().st_mtime,
        }

    @app.post("/api/papers/{paper_id}/doi")
    def papers_set_doi(paper_id: str, body: DOIUpdateBody, request: Request):
        if body.clear and body.doi:
            raise HTTPException(
                status_code=400,
                detail="--clear and an explicit DOI are mutually exclusive",
            )
        if not body.clear and not body.doi:
            raise HTTPException(
                status_code=400,
                detail="provide a DOI or set clear=true",
            )
        client = Client.for_app(request.app)
        try:
            from ansa_papers.doi_override import (
                DOIOverrideError,
                clear_paper_doi,
                set_paper_doi,
            )

            if body.clear:
                result = clear_paper_doi(client, paper_id)
            else:
                result = set_paper_doi(
                    client,
                    paper_id,
                    body.doi,
                    fetch=body.fetch,
                    dry_run=body.dry_run,
                    rebuild_authors=body.rebuild_authors,
                )
            return result.as_dict()
        except DOIOverrideError as e:
            status = 409 if "already used" in str(e) else 400
            raise HTTPException(status_code=status, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))
        finally:
            client.close()

    @app.post("/api/papers/{paper_id}/metadata")
    def papers_set_metadata(
        paper_id: str, body: MetadataUpdateBody, request: Request,
    ):
        """Edit a paper's descriptive metadata (title/year/journal/abstract/authors).

        Scalar fields are *merged* into the existing properties — read-modify-write,
        never a full replace — so identity/storage/enrichment fields (`citekey`,
        `doi`, `_raw`, `pdf`, `embedding`, …) are preserved. Only fields present in
        the body are touched. A non-empty `authors` list rebuilds the `authored_by`
        edges with `provenance="manual"`; an absent or empty list leaves authors
        alone (this endpoint never clears all authors). `clear` names optional
        fields to unset — the only way to remove a value rather than overwrite
        it, since an absent field means "leave alone".
        """
        graph = request.app.state.graph
        try:
            uid = UUID(paper_id)
        except ValueError:
            raise HTTPException(status_code=404, detail=f"paper {paper_id} not found")
        node = graph.get_node(uid)
        if node is None or node.type != "paper":
            raise HTTPException(status_code=404, detail=f"paper {paper_id} not found")

        to_clear = list(body.clear or [])
        for field in to_clear:
            if field not in CLEARABLE_METADATA_FIELDS:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"cannot clear {field!r}; clearable fields are "
                        f"{', '.join(CLEARABLE_METADATA_FIELDS)}"
                    ),
                )
            if getattr(body, field, None) is not None:
                raise HTTPException(
                    status_code=400,
                    detail=f"cannot set and clear {field!r} in the same call",
                )

        props = dict(node.properties or {})
        for field in ("title", "year", "journal", "abstract"):
            val = getattr(body, field)
            if val is not None:
                props[field] = val
        for field in to_clear:
            props.pop(field, None)

        client = Client.for_app(request.app)
        try:
            updated = client.update_node(paper_id, properties=props)
            if body.authors:
                from ansa_papers.metadata_resolver import _rebuild_authored_by

                _rebuild_authored_by(
                    client, paper_id, body.authors, provenance="manual",
                )
                updated = client.get_node(paper_id)
            return updated
        finally:
            client.close()

    @app.post("/api/papers/{paper_id}/pdf")
    def papers_replace_pdf(
        paper_id: str,
        request: Request,
        file: UploadFile = File(...),
    ):
        """Upload (or replace) the primary PDF for a paper.

        Overwrites `papers/pdfs/<citekey>.pdf`, updates `properties.pdf`
        with the new path + content_hash, and runs `refresh_text` so the
        extracted-text sidecar matches. Embedding is left alone — re-run
        `enrich --embed` if the text materially changed.
        """
        graph = request.app.state.graph
        try:
            uid = UUID(paper_id)
        except ValueError:
            raise HTTPException(status_code=404, detail=f"paper {paper_id} not found")
        node = graph.get_node(uid)
        if node is None or node.type != "paper":
            raise HTTPException(status_code=404, detail=f"paper {paper_id} not found")

        data = file.file.read()
        if not data:
            raise HTTPException(status_code=400, detail="empty pdf upload")
        if not data.startswith(b"%PDF-"):
            raise HTTPException(
                status_code=400,
                detail="not a PDF (missing %PDF- header)",
            )

        props = dict(node.properties or {})
        citekey = props.get("citekey") or paper_id
        rel_path = f"{citekey}.pdf"
        old_pdf = props.get("pdf") or {}
        replaced = bool(old_pdf.get("path"))
        content_hash = hashlib.sha256(data).hexdigest()

        graph.storage.put("papers", "pdfs", rel_path, data)
        props["pdf"] = {
            "kind": "file_ref",
            "path": f"papers/pdfs/{rel_path}",
            "content_hash": content_hash,
            "managed_by_plugin": "papers",
        }
        node.properties = props
        graph.update_node(node)

        client = Client.for_app(request.app)
        try:
            from ansa_papers.enrichers import refresh_text

            result = refresh_text(client, paper_id)
            text_status = result.status
        finally:
            client.close()

        return {
            "paper_id": paper_id,
            "citekey": props.get("citekey"),
            "pdf_path": props["pdf"]["path"],
            "content_hash": content_hash,
            "replaced": replaced,
            "text_status": text_status,
            "size_bytes": len(data),
        }

    @app.post("/api/papers/{paper_id}/pdf/fetch")
    def papers_fetch_pdf(paper_id: str, body: FetchPdfBody, request: Request):
        """Best-effort fetch a public PDF for a paper via tiered resolvers."""
        graph = request.app.state.graph
        _require_paper(graph, paper_id)
        client = Client.for_app(request.app)
        try:
            from ansa_papers.pdf_fetch import fetch_pdf

            result = fetch_pdf(
                client, paper_id, tiers=body.tiers, force=body.force,
            )
            return result.as_dict()
        finally:
            client.close()

    @app.post("/api/papers/pdf/fetch")
    def papers_fetch_pdf_bulk(body: BulkFetchPdfBody, request: Request):
        """Bulk PDF fetch. Streams `info` per paper + final `result`."""
        selectors = sum(bool(x) for x in (body.ids, body.all_missing))
        if selectors != 1:
            raise HTTPException(
                status_code=400,
                detail="provide exactly one of: ids, all_missing",
            )
        client = Client.for_app(request.app)

        if body.ids:
            for pid in body.ids:
                try:
                    node = client.get_node(pid)
                except ClientError as e:
                    client.close()
                    raise HTTPException(status_code=e.status, detail=e.detail)
                if node.get("type") != "paper":
                    client.close()
                    raise HTTPException(
                        status_code=404, detail=f"paper {pid} not found",
                    )
            targets = list(body.ids)
        else:
            papers = client.query({"type": "paper", "limit": 100000})
            targets = [
                p["id"] for p in papers
                if not (p.get("properties") or {}).get("pdf", {}).get("path")
            ]
        if body.limit:
            targets = targets[: body.limit]

        def gen():
            from ansa_papers.pdf_fetch import fetch_pdf

            results: list[dict] = []
            fetched = 0
            failed = 0
            skipped = 0
            try:
                for i, pid in enumerate(targets, 1):
                    res = fetch_pdf(
                        client, pid, tiers=body.tiers, force=body.force,
                    )
                    row = res.as_dict()
                    results.append(row)
                    if res.status == "fetched":
                        fetched += 1
                    elif res.status.startswith("skipped"):
                        skipped += 1
                    else:
                        failed += 1
                    yield {
                        "type": "info", "index": i, "total": len(targets),
                        "id": res.paper_id, "citekey": res.citekey,
                        "status": res.status,
                        "source": res.candidate.source if res.candidate else None,
                    }
                yield {
                    "type": "result",
                    "total": len(targets),
                    "fetched": fetched,
                    "skipped": skipped,
                    "failed": failed,
                    "results": results,
                }
            finally:
                client.close()

        return StreamingResponse(_ndjson(gen()), media_type="application/x-ndjson")

    # ---- single-id ops ------------------------------------------------

    @app.post("/api/papers/extract")
    def papers_extract(pdf: UploadFile = File(...)):
        """Dry-run metadata extraction from an uploaded PDF. No DB writes."""
        data = pdf.file.read()
        if not data:
            raise HTTPException(status_code=400, detail="empty pdf upload")
        from ansa_papers import pdf_meta

        meta = pdf_meta.extract(data)
        # Match the legacy CLI output shape (no `_raw` field).
        return {
            "title": meta.title,
            "authors": meta.authors,
            "year": meta.year,
            "doi": meta.doi,
            "abstract": meta.abstract,
            "title_candidates": meta.title_candidates,
            "doi_candidates": meta.doi_candidates,
            "arxiv_candidates": meta.arxiv_candidates,
        }

    @app.post("/api/papers/{paper_id}/verify")
    def papers_verify(paper_id: str, body: VerifyBody, request: Request):
        graph = request.app.state.graph
        _require_paper(graph, paper_id)
        client = Client.for_app(request.app)
        try:
            from ansa_papers.metadata_resolver import verify_paper

            res = verify_paper(
                client, paper_id,
                force=body.force, dry_run=body.dry_run,
                use_s2=not body.no_s2,
                rebuild_authors=not body.no_rebuild_authors,
            )
            return _verify_summary([asdict(res)], dry_run=body.dry_run)
        finally:
            client.close()

    @app.post("/api/papers/{paper_id}/rekey")
    def papers_rekey(paper_id: str, body: RekeyBody, request: Request):
        graph = request.app.state.graph
        _require_paper(graph, paper_id)
        client = Client.for_app(request.app)
        try:
            from ansa_papers.rekey import rekey_paper

            res = rekey_paper(client, paper_id, dry_run=body.dry_run)
            rows = [] if res.status == "unchanged" else [asdict(res)]
            return _rekey_summary(1, rows, dry_run=body.dry_run)
        finally:
            client.close()

    @app.post("/api/papers/{paper_id}/enrich")
    def papers_enrich(paper_id: str, body: EnrichBody, request: Request):
        if not (body.ocr or body.embed or body.refresh_text):
            raise HTTPException(
                status_code=400,
                detail="specify at least one of: ocr, embed, refresh_text",
            )
        graph = request.app.state.graph
        _require_paper(graph, paper_id)
        client = Client.for_app(request.app)
        try:
            from ansa_papers.enrichers import refresh_text, run_embed, run_ocr

            out: dict = {}
            if body.ocr:
                out["ocr"] = [_trim_ocr_row(asdict(run_ocr(
                    client, paper_id, force=body.force,
                )))]
            if body.embed:
                out["embed"] = [_trim_embed_row(asdict(run_embed(
                    client, paper_id, model=body.model, force=body.force,
                )))]
            if body.refresh_text:
                out["refresh_text"] = [_trim_ocr_row(asdict(refresh_text(
                    client, paper_id,
                )))]
            return out
        finally:
            client.close()

    # ---- bulk streaming ops -------------------------------------------

    def _ndjson(events):
        """Wrap an iterator of dicts as an NDJSON byte stream."""
        for ev in events:
            yield (json.dumps(ev) + "\n").encode("utf-8")

    @app.post("/api/papers/verify")
    def papers_verify_bulk(body: BulkVerifyBody, request: Request):
        """Bulk verify. Streams `info` per paper + final `result`."""
        client = Client.for_app(request.app)
        targets = _resolve_targets(
            client, ids=body.ids, all_flag=body.all, limit=body.limit,
        )

        def gen():
            from ansa_papers.metadata_resolver import verify_paper

            results: list[dict] = []
            try:
                for i, pid in enumerate(targets, 1):
                    res = verify_paper(
                        client, pid,
                        force=body.force, dry_run=body.dry_run,
                        use_s2=not body.no_s2,
                        rebuild_authors=not body.no_rebuild_authors,
                    )
                    row = asdict(res)
                    results.append(row)
                    yield {
                        "type": "info", "index": i, "total": len(targets),
                        "citekey": res.citekey, "id": res.paper_id,
                        "status": res.status,
                    }
                summary = _verify_summary(results, dry_run=body.dry_run)
                yield {"type": "result", **summary}
            finally:
                client.close()

        return StreamingResponse(_ndjson(gen()), media_type="application/x-ndjson")

    @app.post("/api/papers/rekey")
    def papers_rekey_bulk(body: BulkRekeyBody, request: Request):
        """Bulk rekey. Streams `info` per renamed paper + final `result`."""
        client = Client.for_app(request.app)
        targets = _resolve_targets(
            client, ids=body.ids, all_flag=body.all, limit=body.limit,
        )

        def gen():
            from ansa_papers.rekey import rekey_paper

            results: list[dict] = []
            try:
                for pid in targets:
                    res = rekey_paper(client, pid, dry_run=body.dry_run)
                    if res.status == "unchanged":
                        continue
                    row = asdict(res)
                    results.append(row)
                    yield {
                        "type": "info", "index": len(results),
                        "id": res.paper_id,
                        "old_citekey": res.old_citekey,
                        "new_citekey": res.new_citekey,
                        "status": res.status,
                    }
                summary = _rekey_summary(
                    len(targets), results, dry_run=body.dry_run,
                )
                yield {"type": "result", **summary}
            finally:
                client.close()

        return StreamingResponse(_ndjson(gen()), media_type="application/x-ndjson")

    @app.post("/api/papers/enrich")
    def papers_enrich_bulk(body: BulkEnrichBody, request: Request):
        """Bulk enrich. Streams `info` per (kind, paper) + final `result`."""
        if not (body.ocr or body.embed or body.refresh_text):
            raise HTTPException(
                status_code=400,
                detail="specify at least one of: ocr, embed, refresh_text",
            )
        selectors = sum(bool(x) for x in (body.ids, body.all_missing, body.all))
        if selectors != 1:
            raise HTTPException(
                status_code=400,
                detail="provide exactly one of: ids, all_missing, all",
            )
        client = Client.for_app(request.app)

        def gen():
            from ansa_papers.enrichers import (
                iter_targets, refresh_text, run_embed, run_ocr,
            )

            out: dict = {}
            try:
                paper_ids = body.ids or []

                if body.ocr:
                    targets = iter_targets(
                        client, all_missing=body.all_missing,
                        paper_ids=paper_ids, kind="ocr",
                    )
                    if body.limit:
                        targets = targets[: body.limit]
                    out["ocr"] = []
                    for i, t in enumerate(targets, 1):
                        res = run_ocr(client, t["id"], force=body.force)
                        out["ocr"].append(_trim_ocr_row(asdict(res)))
                        yield {
                            "type": "info", "kind": "ocr",
                            "index": i, "total": len(targets),
                            "id": res.paper_id, "citekey": res.citekey,
                            "status": res.status,
                        }

                if body.embed:
                    targets = iter_targets(
                        client, all_missing=body.all_missing,
                        paper_ids=paper_ids, kind="embed",
                    )
                    if body.limit:
                        targets = targets[: body.limit]
                    out["embed"] = []
                    for i, t in enumerate(targets, 1):
                        res = run_embed(
                            client, t["id"], model=body.model, force=body.force,
                        )
                        out["embed"].append(_trim_embed_row(asdict(res)))
                        yield {
                            "type": "info", "kind": "embed",
                            "index": i, "total": len(targets),
                            "id": res.paper_id, "citekey": res.citekey,
                            "status": res.status,
                        }

                if body.refresh_text:
                    if paper_ids:
                        targets = [client.get_node(pid) for pid in paper_ids]
                    else:
                        # Both --all-missing and --all walk the same predicate.
                        targets = iter_targets(
                            client, all_missing=True, paper_ids=[],
                            kind="refresh-text",
                        )
                    if body.limit:
                        targets = targets[: body.limit]
                    out["refresh_text"] = []
                    for i, t in enumerate(targets, 1):
                        res = refresh_text(client, t["id"])
                        out["refresh_text"].append(_trim_ocr_row(asdict(res)))
                        yield {
                            "type": "info", "kind": "refresh_text",
                            "index": i, "total": len(targets),
                            "id": res.paper_id, "citekey": res.citekey,
                            "status": res.status,
                        }

                yield {"type": "result", **out}
            finally:
                client.close()

        return StreamingResponse(_ndjson(gen()), media_type="application/x-ndjson")

    # ---- citations ----------------------------------------------------

    @app.post("/api/papers/{paper_id}/cites/extract")
    def papers_cites_extract(paper_id: str, request: Request):
        """Build `cites` edges (+ candidates) for one paper from cached Crossref."""
        graph = request.app.state.graph
        _require_paper(graph, paper_id)
        client = Client.for_app(request.app)
        try:
            from ansa_papers.citations import materialize_cites

            res = materialize_cites(client, paper_id)
            return res.as_dict()
        finally:
            client.close()

    @app.post("/api/papers/cites/extract")
    def papers_cites_extract_bulk(body: dict, request: Request):
        """Bulk citation extraction. Streams `info` per paper + final `result`."""
        client = Client.for_app(request.app)
        ids = body.get("ids")
        all_flag = bool(body.get("all"))
        limit = body.get("limit")
        targets = _resolve_targets(client, ids=ids, all_flag=all_flag, limit=limit)

        def gen():
            from ansa_papers.citations import materialize_cites

            results: list[dict] = []
            totals = {
                "edges_added": 0,
                "edges_skipped": 0,
                "candidates_added": 0,
                "candidates_skipped": 0,
            }
            try:
                for i, pid in enumerate(targets, 1):
                    res = materialize_cites(client, pid)
                    row = res.as_dict()
                    results.append(row)
                    for k in totals:
                        totals[k] += row[k]
                    yield {
                        "type": "info", "index": i, "total": len(targets),
                        "id": pid,
                        "edges_added": row["edges_added"],
                        "candidates_added": row["candidates_added"],
                    }
                yield {
                    "type": "result",
                    "total": len(targets),
                    **totals,
                    "results": results,
                }
            finally:
                client.close()

        return StreamingResponse(_ndjson(gen()), media_type="application/x-ndjson")

    @app.post("/api/papers/cites/reconcile")
    def papers_cites_reconcile(request: Request):
        """One-shot reconciliation of dangling cite_candidates against the graph."""
        client = Client.for_app(request.app)

        def gen():
            from ansa_papers.citations import reconcile_all_candidates

            try:
                summary = reconcile_all_candidates(client)
                yield {"type": "result", **summary}
            finally:
                client.close()

        return StreamingResponse(_ndjson(gen()), media_type="application/x-ndjson")

    # ---- attachments --------------------------------------------------

    @app.post("/api/papers/{paper_id}/attachments", status_code=201)
    def attachments_create(
        paper_id: str,
        request: Request,
        file: UploadFile = File(...),
        kind: str = Form(...),
        title: str | None = Form(None),
        description: str | None = Form(None),
        mime_type: str | None = Form(None),
        provenance: str | None = Form(None),
    ):
        graph = request.app.state.graph
        _require_paper(graph, paper_id)

        data = file.file.read()
        if not data:
            raise HTTPException(status_code=400, detail="empty file upload")
        filename = _sanitize_filename(file.filename or "upload.bin")
        mime = mime_type or file.content_type or (
            mimetypes.guess_type(filename)[0] or "application/octet-stream"
        )

        # Collision check: refuse duplicate filename within the paper folder.
        existing = graph.storage.resolve(
            "papers", "attachments", _attachment_rel(paper_id, filename),
        )
        if existing.exists():
            raise HTTPException(
                status_code=409,
                detail=(
                    f"attachment {filename!r} already exists for paper "
                    f"{paper_id}; delete it first or rename your upload"
                ),
            )

        from ansa_core.graph import GraphValidationError

        try:
            node = graph.add_node(
                "attachment",
                properties={
                    "filename": filename,
                    "kind": kind,
                    "mime_type": mime,
                    "title": title,
                    "description": description,
                    "size_bytes": len(data),
                },
                provenance=provenance or "manual",
            )
        except GraphValidationError as e:
            raise HTTPException(
                status_code=422, detail={"errors": e.result.errors},
            )

        graph.storage.put(
            "papers", "attachments",
            _attachment_rel(paper_id, filename), data,
        )

        props = dict(node.properties or {})
        props["file"] = _attachment_file_ref(paper_id, filename)
        node.properties = props
        node = graph.update_node(node)

        graph.add_edge(
            source=node.id, target=UUID(paper_id), type="attached_to",
            provenance=provenance or "manual",
        )

        return _serialize_attachment(node, paper_id=paper_id)

    @app.get("/api/papers/{paper_id}/attachments")
    def attachments_list_for_paper(paper_id: str, request: Request):
        graph = request.app.state.graph
        _require_paper(graph, paper_id)
        out: list[dict] = []
        for _edge, neighbor in graph.neighbors(
            UUID(paper_id), edge_type="attached_to", direction="in",
        ):
            if neighbor.type != "attachment":
                continue
            out.append(_serialize_attachment(neighbor, paper_id=paper_id))
        # Stable order: newest last (created_at ascending).
        out.sort(key=lambda r: r.get("created_at") or "")
        return out

    @app.get("/api/attachments/{attachment_id}")
    def attachments_get(attachment_id: str, request: Request):
        graph = request.app.state.graph
        node = _require_attachment(graph, attachment_id)
        return _serialize_attachment(
            node, paper_id=_paper_for_attachment(graph, node),
        )

    @app.patch("/api/attachments/{attachment_id}")
    def attachments_update(
        attachment_id: str, body: AttachmentUpdate, request: Request,
    ):
        graph = request.app.state.graph
        node = _require_attachment(graph, attachment_id)
        props = dict(node.properties or {})
        changed = False
        for field in ("title", "description", "kind"):
            val = getattr(body, field)
            if val is not None:
                props[field] = val
                changed = True
        if changed:
            node.properties = props
            node = graph.update_node(node)
        return _serialize_attachment(
            node, paper_id=_paper_for_attachment(graph, node),
        )

    @app.get("/api/attachments/{attachment_id}/content")
    def attachments_get_content(attachment_id: str, request: Request):
        graph = request.app.state.graph
        node = _require_attachment(graph, attachment_id)
        props = dict(node.properties or {})
        filename = props.get("filename")
        file_ref = props.get("file") or {}
        file_parts = str(file_ref.get("path") or "").split("/", 2)
        try:
            if len(file_parts) == 3:
                full = graph.storage.get(file_parts[0], file_parts[1], file_parts[2])
            else:
                # Compatibility for attachment nodes created before file refs
                # were stored explicitly.
                paper_id = _paper_for_attachment(graph, node)
                if not paper_id or not filename:
                    raise FileNotFoundError
                full = graph.storage.get(
                    "papers", "attachments", _attachment_rel(paper_id, filename)
                )
        except Exception:
            raise HTTPException(
                status_code=404,
                detail=f"attachment {attachment_id} file missing on disk",
            )

        mime = props.get("mime_type") or (
            mimetypes.guess_type(filename)[0] or "application/octet-stream"
        )

        def iterfile(chunk_size: int = 64 * 1024):
            with full.open("rb") as f:
                while True:
                    chunk = f.read(chunk_size)
                    if not chunk:
                        break
                    yield chunk

        return StreamingResponse(
            iterfile(),
            media_type=mime,
            headers={
                "Content-Length": str(full.stat().st_size),
                "Content-Disposition": (
                    f'attachment; filename="{filename}"'
                ),
            },
        )

    @app.delete("/api/attachments/{attachment_id}")
    def attachments_delete(attachment_id: str, request: Request):
        graph = request.app.state.graph
        node = _require_attachment(graph, attachment_id)
        paper_id = _paper_for_attachment(graph, node)
        filename = (node.properties or {}).get("filename")

        # Best-effort file unlink; edges + node deletion follow regardless.
        if paper_id and filename:
            try:
                full = graph.storage.resolve(
                    "papers", "attachments",
                    _attachment_rel(paper_id, filename),
                )
                if full.is_file():
                    full.unlink()
                # Try to clean up the now-empty paper-id directory.
                try:
                    full.parent.rmdir()
                except OSError:
                    pass
            except Exception:
                pass

        ok = graph.delete_node(node.id)
        return {"deleted": ok, "id": attachment_id}
