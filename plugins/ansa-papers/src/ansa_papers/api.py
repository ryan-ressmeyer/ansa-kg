"""HTTP routes for the papers plugin.

Mounted on the running FastAPI app via the `ansa_register_routes` hook.
Single endpoint for now: `POST /papers/import`, accepting either a PDF
upload (multipart `pdf` part) or a `doi` / `arxiv` form field. Dispatches
to the existing importers in `ansa_papers.importers`.

The handler is sync so FastAPI runs it in its threadpool; this lets us
spin a private event loop inside `Client.in_process(graph)` without
nesting against the request's running loop.
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel

from ansa_cli.client import Client


_DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")


class DOIUpdateBody(BaseModel):
    doi: str
    fetch: bool = True
    dry_run: bool = False
    rebuild_authors: bool = True


class ScratchpadBody(BaseModel):
    body: str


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
    }


def register(app: FastAPI) -> None:
    @app.post("/api/papers/import")
    def papers_import(
        request: Request,
        pdf: UploadFile | None = File(None),
        doi: str | None = Form(None),
        arxiv: str | None = Form(None),
        title: str | None = Form(None),
        authors: str | None = Form(None),
        year: int | None = Form(None),
        citekey: str | None = Form(None),
        provenance: str | None = Form(None),
        enrich_crossref: bool = Form(True),
    ):
        sources = [bool(pdf), bool(doi), bool(arxiv)]
        if sum(sources) != 1:
            raise HTTPException(
                status_code=400,
                detail="provide exactly one of: pdf upload, doi, arxiv",
            )

        graph = request.app.state.graph
        client = Client.in_process(graph)
        try:
            if pdf is not None:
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
                )
            else:
                from ansa_papers.importers import import_arxiv

                summary = import_arxiv(
                    client, arxiv.strip(),
                    provenance=provenance or "arxiv-import-web",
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
        graph = request.app.state.graph
        client = Client.in_process(graph)
        try:
            from ansa_papers.doi_override import DOIOverrideError, set_paper_doi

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
