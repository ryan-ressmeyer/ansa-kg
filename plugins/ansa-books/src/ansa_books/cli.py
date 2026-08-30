"""Static ``ansa book`` CLI commands."""

from __future__ import annotations

import json
from pathlib import Path

import click

from ansa_cli.main import _client_ctx, _handle, db_option, pretty_option, socket_option


def _emit(value, pretty: bool) -> None:
    click.echo(json.dumps(value, indent=2 if pretty else None, default=str))


@click.group()
def book():
    """Import and work with edition-level books."""


@book.command("import")
@socket_option
@db_option
@pretty_option
@click.option("--isbn")
@click.option("--pdf", "pdf_path", type=click.Path(exists=True, dir_okay=False))
@click.option("--bib", "bib_path", type=click.Path(exists=True, dir_okay=False))
@click.option("--fetch-cover/--no-fetch-cover", default=True, show_default=True)
@click.option("--provenance")
@click.pass_context
def book_import(ctx, socket_path, db_url, pretty, isbn, pdf_path, bib_path, fetch_cover, provenance):
    """Import one edition from an ISBN or PDF."""
    if sum(bool(value) for value in (isbn, pdf_path, bib_path)) != 1:
        raise click.UsageError("provide exactly one of --isbn / --pdf / --bib")
    client = _client_ctx(ctx, socket_path, db_url)
    data = {}
    files = None
    if isbn:
        data["isbn"] = isbn
    data["fetch_cover"] = str(fetch_cover).lower()
    if provenance:
        data["provenance"] = provenance
    if pdf_path:
        path = Path(pdf_path)
        files = {"pdf": (path.name, path.read_bytes(), "application/pdf")}
    if bib_path:
        path = Path(bib_path)
        files = {"bib": (path.name, path.read_bytes(), "application/x-bibtex")}
    out = _handle(lambda: client._request("POST", "/books/import", data=data, files=files))
    _emit(out, pretty)


@book.command("extract")
@socket_option
@db_option
@pretty_option
@click.argument("pdf_path", type=click.Path(exists=True, dir_okay=False))
@click.pass_context
def book_extract(ctx, socket_path, db_url, pretty, pdf_path):
    """Inspect bounded front-matter metadata without writing."""
    path = Path(pdf_path)
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client._request(
        "POST", "/books/extract",
        files={"pdf": (path.name, path.read_bytes(), "application/pdf")},
    ))
    _emit(out, pretty)


@book.command("edit")
@socket_option
@db_option
@pretty_option
@click.argument("book_id")
@click.option("--title")
@click.option("--subtitle")
@click.option("--year", type=int)
@click.option("--edition")
@click.option("--publisher")
@click.option("--description")
@click.option("--author", "authors", multiple=True)
@click.option("--clear", "clear_fields", multiple=True)
@click.pass_context
def book_edit(ctx, socket_path, db_url, pretty, book_id, title, subtitle, year, edition, publisher, description, authors, clear_fields):
    """Edit edition metadata and authors."""
    payload = {
        key: value for key, value in {
            "title": title, "subtitle": subtitle, "year": year,
            "edition": edition, "publisher": publisher,
            "description": description,
        }.items() if value is not None
    }
    if authors:
        payload["authors"] = list(authors)
    if clear_fields:
        payload["clear"] = list(clear_fields)
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client._request(
        "POST", f"/books/{book_id}/metadata", json=payload,
    ))
    _emit(out, pretty)


@book.command("set-pdf")
@socket_option
@db_option
@pretty_option
@click.argument("book_id")
@click.argument("pdf_path", type=click.Path(exists=True, dir_okay=False))
@click.pass_context
def book_set_pdf(ctx, socket_path, db_url, pretty, book_id, pdf_path):
    """Upload or replace the original edition PDF."""
    path = Path(pdf_path)
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client._request(
        "POST", f"/books/{book_id}/pdf",
        files={"file": (path.name, path.read_bytes(), "application/pdf")},
    ))
    _emit(out, pretty)


@book.command("set-cover")
@socket_option
@db_option
@pretty_option
@click.argument("book_id")
@click.argument("image_path", type=click.Path(exists=True, dir_okay=False))
@click.pass_context
def book_set_cover(ctx, socket_path, db_url, pretty, book_id, image_path):
    """Upload or replace the edition cover."""
    path = Path(image_path)
    extension = path.suffix.lower()
    mime = "image/png" if extension == ".png" else "image/jpeg"
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client._request(
        "POST", f"/books/{book_id}/cover",
        files={"file": (path.name, path.read_bytes(), mime)},
    ))
    _emit(out, pretty)


@book.command("similar")
@socket_option
@db_option
@pretty_option
@click.argument("book_id")
@click.option("--limit", type=int, default=10, show_default=True)
@click.pass_context
def book_similar(ctx, socket_path, db_url, pretty, book_id, limit):
    """Find books with similar bibliographic embeddings."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.similar(book_id, limit=limit, type="book"))
    _emit(out, pretty)


@book.command("enrich")
@socket_option
@db_option
@pretty_option
@click.argument("book_id")
@click.option("--ocr", is_flag=True)
@click.option("--embed", is_flag=True)
@click.option("--model")
@click.option("--force", is_flag=True)
@click.pass_context
def book_enrich(ctx, socket_path, db_url, pretty, book_id, ocr, embed, model, force):
    """Run explicit OCR/text enrichment."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client._request(
        "POST", f"/books/{book_id}/enrich",
        json={"ocr": ocr, "embed": embed, "model": model, "force": force},
    ))
    _emit(out, pretty)


@book.command("text")
@socket_option
@db_option
@click.argument("book_id")
@click.option("--pages")
@click.pass_context
def book_text(ctx, socket_path, db_url, book_id, pages):
    """Print extracted text, optionally by PDF page range."""
    client = _client_ctx(ctx, socket_path, db_url)
    params = {"pages": pages} if pages else None
    out = _handle(lambda: client._request(
        "GET", f"/books/{book_id}/text", params=params,
    ))
    click.echo(out["text"])


@book.command("search-text")
@socket_option
@db_option
@pretty_option
@click.argument("book_id")
@click.argument("query")
@click.pass_context
def book_search_text(ctx, socket_path, db_url, pretty, book_id, query):
    """Search page-preserving text within one book."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client._request(
        "GET", f"/books/{book_id}/text/search", params={"q": query},
    ))
    _emit(out, pretty)


@book.command("cite")
@socket_option
@db_option
@pretty_option
@click.argument("book_id")
@click.argument("target_id")
@click.option("--context")
@click.pass_context
def book_cite(ctx, socket_path, db_url, pretty, book_id, target_id, context):
    """Create a manual cites edge from a book."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client._request(
        "POST", f"/books/{book_id}/citations",
        json={"target_id": target_id, "context": context},
    ))
    _emit(out, pretty)


@book.group("attach")
def book_attach():
    """Manage supplementary book files."""


@book_attach.command("add")
@socket_option
@db_option
@pretty_option
@click.option("--book", "book_id", required=True)
@click.option("--file", "file_path", required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--kind", required=True)
@click.option("--title")
@click.option("--description")
@click.pass_context
def attachment_add(ctx, socket_path, db_url, pretty, book_id, file_path, kind, title, description):
    """Upload a supplementary file."""
    path = Path(file_path)
    client = _client_ctx(ctx, socket_path, db_url)
    data = {"kind": kind}
    if title:
        data["title"] = title
    if description:
        data["description"] = description
    out = _handle(lambda: client._request(
        "POST", f"/books/{book_id}/attachments", data=data,
        files={"file": (path.name, path.read_bytes(), "application/octet-stream")},
    ))
    _emit(out, pretty)


@book_attach.command("ls")
@socket_option
@db_option
@pretty_option
@click.option("--book", "book_id", required=True)
@click.pass_context
def attachment_list(ctx, socket_path, db_url, pretty, book_id):
    """List a book's supplementary files."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client._request("GET", f"/books/{book_id}/attachments"))
    _emit(out, pretty)


@book_attach.command("show")
@socket_option
@db_option
@pretty_option
@click.argument("attachment_id")
@click.pass_context
def attachment_show(ctx, socket_path, db_url, pretty, attachment_id):
    """Show attachment metadata."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client._request("GET", f"/attachments/{attachment_id}"))
    _emit(out, pretty)


@book_attach.command("rm")
@socket_option
@db_option
@pretty_option
@click.argument("attachment_id")
@click.pass_context
def attachment_remove(ctx, socket_path, db_url, pretty, attachment_id):
    """Delete an attachment and its file."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client._request("DELETE", f"/attachments/{attachment_id}"))
    _emit(out, pretty)
