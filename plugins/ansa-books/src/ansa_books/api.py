"""HTTP routes for the books plugin."""

from __future__ import annotations

from dataclasses import asdict
import hashlib
import mimetypes
from pathlib import Path, PurePosixPath
import re
import tempfile
from uuid import UUID

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel

from ansa_cli.client import Client
from ansa_books.importers import (
    _bounded_metadata_ocr,
    _env_flag,
    import_bibtex,
    import_isbn,
    import_pdf,
    lookup_isbn,
)
from ansa_books.pdf_meta import extract


_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._\- ]+")


class EnrichBody(BaseModel):
    ocr: bool = False
    embed: bool = False
    model: str | None = None
    force: bool = False


class CitationBody(BaseModel):
    target_id: str
    context: str | None = None


class MetadataBody(BaseModel):
    title: str | None = None
    subtitle: str | None = None
    year: int | None = None
    publication_date: str | None = None
    edition: str | None = None
    publisher: str | None = None
    publication_place: str | None = None
    series: str | None = None
    volume: str | None = None
    description: str | None = None
    subjects: list[str] | None = None
    language: str | None = None
    page_count: int | None = None
    authors: list[str] | None = None
    clear: list[str] | None = None


def _require_book(graph, book_id: str):
    try:
        node = graph.get_node(UUID(book_id))
    except ValueError:
        node = None
    if node is None or node.type != "book":
        raise HTTPException(status_code=404, detail=f"book {book_id} not found")
    return node


def _safe_filename(raw: str) -> str:
    name = PurePosixPath(raw.replace("\\", "/")).name
    cleaned = _SAFE_FILENAME_RE.sub("_", name).strip()
    if not cleaned or cleaned in (".", ".."):
        raise HTTPException(status_code=400, detail="invalid attachment filename")
    return cleaned


def _serialize_attachment(node, *, book_id: str) -> dict:
    props = node.properties or {}
    return {
        "id": str(node.id),
        "book_id": book_id,
        "filename": props.get("filename"),
        "kind": props.get("kind"),
        "mime_type": props.get("mime_type"),
        "title": props.get("title"),
        "description": props.get("description"),
        "size_bytes": props.get("size_bytes"),
        "provenance": node.provenance,
    }


def register(app: FastAPI) -> None:
    @app.post("/api/books/import")
    def books_import(
        request: Request,
        isbn: str | None = Form(None),
        pdf: UploadFile | None = File(None),
        bib: UploadFile | None = File(None),
        provenance: str | None = Form(None),
        fetch_cover: bool = Form(True),
    ):
        if sum(value is not None for value in (isbn, pdf, bib)) != 1:
            raise HTTPException(
                status_code=400,
                detail="provide exactly one source: isbn, pdf, or bib",
            )
        client = Client.in_process(request.app.state.graph)
        try:
            if isbn is not None:
                summary = import_isbn(
                    client,
                    isbn,
                    provenance=provenance or "openlibrary-import",
                    fetch_cover=fetch_cover,
                )
            elif pdf is not None:
                data = pdf.file.read()
                if not data:
                    raise HTTPException(status_code=400, detail="empty PDF upload")
                with tempfile.TemporaryDirectory() as directory:
                    path = Path(directory) / (pdf.filename or "book.pdf")
                    path.write_bytes(data)
                    summary = import_pdf(
                        client,
                        path,
                        provenance=provenance or "book-pdf-import",
                        fetch_cover=fetch_cover,
                    )
            else:
                assert bib is not None
                data = bib.file.read()
                if not data:
                    raise HTTPException(status_code=400, detail="empty BibTeX upload")
                with tempfile.TemporaryDirectory() as directory:
                    path = Path(directory) / (bib.filename or "book.bib")
                    path.write_bytes(data)
                    summary = import_bibtex(
                        client,
                        path,
                        provenance=provenance or "book-bibtex-import",
                    )
            return asdict(summary)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error))
        finally:
            client.close()

    @app.post("/api/books/extract")
    def books_extract(request: Request, pdf: UploadFile = File(...)):
        data = pdf.file.read()
        if not data:
            raise HTTPException(status_code=400, detail="empty PDF upload")
        extracted = extract(data)
        ocr_warning = None
        if (
            extracted.isbn is None
            and not extracted.front_matter_text.strip()
            and _env_flag("ANSA_AUTO_OCR_FOR_METADATA", True)
        ):
            try:
                extracted = extract(_bounded_metadata_ocr(data))
            except Exception as error:
                ocr_warning = f"front-matter OCR failed: {type(error).__name__}: {error}"
        isbn_10 = None
        isbn_13 = None
        preview = {}
        if extracted.isbn:
            from ansa_books.isbn import normalize_isbn

            normalized = normalize_isbn(extracted.isbn)
            isbn_10 = normalized.isbn_10
            isbn_13 = normalized.isbn_13
            try:
                preview = lookup_isbn(normalized.isbn_13)
            except Exception as error:
                ocr_warning = ocr_warning or f"metadata lookup failed: {type(error).__name__}: {error}"
        preview.update({
            "isbn_10": isbn_10,
            "isbn_13": isbn_13,
            "pdf_page_count": extracted.pdf_page_count,
            "front_matter_text": extracted.front_matter_text,
        })
        raw = dict(preview.get("_raw") or {})
        raw["pdf_meta"] = extracted.raw
        preview["_raw"] = raw
        if ocr_warning:
            preview["warnings"] = [ocr_warning]
        return preview

    @app.post("/api/books/{book_id}/pdf")
    def books_set_pdf(
        book_id: str, request: Request, file: UploadFile = File(...)
    ):
        graph = request.app.state.graph
        book = _require_book(graph, book_id)
        data = file.file.read()
        if not data:
            raise HTTPException(status_code=400, detail="empty PDF upload")
        extracted = extract(data)
        if extracted.pdf_page_count is None:
            raise HTTPException(status_code=400, detail="invalid PDF upload")
        props = dict(book.properties or {})
        stem = props.get("citekey") or book_id
        relative_path = f"{stem}.pdf"
        graph.storage.put("books", "pdfs", relative_path, data)
        for field_name in ("searchable_pdf", "text", "page_map"):
            old_ref = props.pop(field_name, None)
            if isinstance(old_ref, dict):
                parts = str(old_ref.get("path") or "").split("/", 2)
                if len(parts) == 3:
                    graph.storage.delete(parts[0], parts[1], parts[2])
        props["pdf"] = {
            "kind": "file_ref",
            "path": f"books/pdfs/{relative_path}",
            "content_hash": hashlib.sha256(data).hexdigest(),
            "managed_by_plugin": "books",
        }
        props["pdf_page_count"] = extracted.pdf_page_count
        props["text_status"] = "pending"
        book.properties = props
        return graph.update_node(book).model_dump(mode="json")

    @app.post("/api/books/{book_id}/cover")
    def books_set_cover(
        book_id: str, request: Request, file: UploadFile = File(...)
    ):
        graph = request.app.state.graph
        book = _require_book(graph, book_id)
        data = file.file.read()
        if not data:
            raise HTTPException(status_code=400, detail="empty cover upload")
        content_type = file.content_type or ""
        if not content_type.startswith("image/"):
            raise HTTPException(status_code=400, detail="cover must be an image")
        suffix = Path(file.filename or "cover.jpg").suffix.lower() or ".jpg"
        if not re.fullmatch(r"\.[a-z0-9]{1,5}", suffix):
            suffix = ".jpg"
        props = dict(book.properties or {})
        stem = props.get("citekey") or book_id
        relative_path = f"{stem}{suffix}"
        graph.storage.put("books", "covers", relative_path, data)
        props["cover"] = {
            "kind": "file_ref",
            "path": f"books/covers/{relative_path}",
            "content_hash": hashlib.sha256(data).hexdigest(),
            "managed_by_plugin": "books",
        }
        book.properties = props
        return graph.update_node(book).model_dump(mode="json")

    @app.post("/api/books/{book_id}/metadata")
    def books_update_metadata(book_id: str, body: MetadataBody, request: Request):
        graph = request.app.state.graph
        book = _require_book(graph, book_id)
        props = dict(book.properties or {})
        changes = body.model_dump(exclude_none=True, exclude={"authors", "clear"})
        props.update(changes)
        for field_name in body.clear or []:
            if field_name == "title":
                raise HTTPException(status_code=400, detail="title cannot be cleared")
            props.pop(field_name, None)
        book.properties = props
        book = graph.update_node(book)

        if body.authors is not None:
            old_edges = [
                edge for edge, _neighbor in graph.neighbors(
                    book.id, edge_type="contributed_by", direction="out"
                )
            ]
            for edge in old_edges:
                graph.delete_edge(edge.id)
            for position, name in enumerate(body.authors):
                author = next(
                    (
                        node for node in graph.list_nodes(type="author")
                        if (node.properties or {}).get("name") == name
                    ),
                    None,
                )
                if author is None:
                    author = graph.add_node(
                        "author", {"name": name}, provenance="manual"
                    )
                graph.add_edge(
                    book.id,
                    author.id,
                    "contributed_by",
                    {"position": position, "role": "author"},
                    provenance="manual",
                )
        return book.model_dump(mode="json")

    @app.post("/api/books/{book_id}/enrich")
    def books_enrich(book_id: str, body: EnrichBody, request: Request):
        _require_book(request.app.state.graph, book_id)
        if not body.ocr and not body.embed:
            raise HTTPException(status_code=400, detail="select OCR or embedding enrichment")
        from ansa_books.enrichers import run_embed, run_ocr

        client = Client.in_process(request.app.state.graph)
        try:
            results = {}
            if body.ocr:
                results["ocr"] = asdict(run_ocr(client, book_id, force=body.force))
            if body.embed:
                results["embed"] = asdict(
                    run_embed(client, book_id, model=body.model, force=body.force)
                )
            if len(results) == 1:
                return next(iter(results.values()))
            return results
        finally:
            client.close()

    @app.get("/api/books/{book_id}/text")
    def books_text(book_id: str, request: Request, pages: str | None = None):
        _require_book(request.app.state.graph, book_id)
        from ansa_books.enrichers import read_text

        client = Client.in_process(request.app.state.graph)
        try:
            return {"book_id": book_id, "pages": pages, "text": read_text(client, book_id, pages=pages)}
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error))
        finally:
            client.close()

    @app.get("/api/books/{book_id}/text/search")
    def books_text_search(book_id: str, request: Request, q: str):
        _require_book(request.app.state.graph, book_id)
        from ansa_books.enrichers import search_text

        client = Client.in_process(request.app.state.graph)
        try:
            return search_text(client, book_id, q)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error))
        finally:
            client.close()

    @app.post("/api/books/{book_id}/citations", status_code=201)
    def books_create_citation(
        book_id: str, body: CitationBody, request: Request
    ):
        graph = request.app.state.graph
        book = _require_book(graph, book_id)
        try:
            target = graph.get_node(UUID(body.target_id))
        except ValueError:
            target = None
        if target is None:
            raise HTTPException(
                status_code=404, detail=f"citation target {body.target_id} not found"
            )
        if target.type not in ("paper", "book"):
            raise HTTPException(
                status_code=400, detail="citation target must be a paper or book"
            )
        properties = {"context": body.context} if body.context else {}
        edge = graph.add_edge(
            book.id,
            target.id,
            "cites",
            properties,
            provenance="manual",
        )
        return edge.model_dump(mode="json")

    @app.post("/api/books/{book_id}/attachments", status_code=201)
    def books_upload_attachment(
        book_id: str,
        request: Request,
        file: UploadFile = File(...),
        kind: str = Form(...),
        title: str | None = Form(None),
        description: str | None = Form(None),
        provenance: str | None = Form(None),
    ):
        graph = request.app.state.graph
        book = _require_book(graph, book_id)
        data = file.file.read()
        if not data:
            raise HTTPException(status_code=400, detail="empty attachment upload")
        filename = _safe_filename(file.filename or "upload.bin")
        mime_type = file.content_type or mimetypes.guess_type(filename)[0]
        relative_path = f"{book_id}/{filename}"
        graph.storage.put("books", "attachments", relative_path, data)
        attachment = graph.add_node(
            "attachment",
            {
                "filename": filename,
                "kind": kind,
                "mime_type": mime_type,
                "title": title,
                "description": description,
                "size_bytes": len(data),
                "file": {
                    "kind": "file_ref",
                    "path": f"books/attachments/{relative_path}",
                    "content_hash": hashlib.sha256(data).hexdigest(),
                    "managed_by_plugin": "books",
                },
            },
            provenance=provenance or "manual",
        )
        graph.add_edge(
            attachment.id,
            book.id,
            "attached_to",
            provenance=provenance or "manual",
        )
        return _serialize_attachment(attachment, book_id=str(book.id))

    @app.get("/api/books/{book_id}/attachments")
    def books_list_attachments(book_id: str, request: Request):
        graph = request.app.state.graph
        book = _require_book(graph, book_id)
        attachments = []
        for _edge, neighbor in graph.neighbors(
            book.id, edge_type="attached_to", direction="in"
        ):
            if neighbor.type == "attachment":
                attachments.append(
                    _serialize_attachment(neighbor, book_id=str(book.id))
                )
        return attachments
