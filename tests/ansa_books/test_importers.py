from __future__ import annotations

import hashlib

import httpx
import pymupdf
import pytest

import ansa_books.importers as book_importers
from ansa_books.importers import import_isbn
from ansa_books.isbn import normalize_isbn
from ansa_plugin_sdk.testing import make_client


GOODMAN_EDITION = {
    "key": "/books/OL825209M",
    "title": "Introduction to Fourier Optics",
    "publish_date": "1996",
    "publishers": ["McGraw-Hill"],
    "edition_name": "2nd ed",
    "number_of_pages": 441,
    "isbn_10": ["0070242542"],
    "isbn_13": ["9780070242548"],
    "languages": [{"key": "/languages/eng"}],
    "authors": [{"key": "/authors/OL123A"}],
    "works": [{"key": "/works/OL3008985W"}],
    "subjects": ["Fourier optics", "Diffraction"],
    "covers": [12345],
    "description": {"type": "/type/text", "value": "A standard optics text."},
}


def _openlibrary_http() -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/isbn/9780070242548.json":
            return httpx.Response(200, json=GOODMAN_EDITION)
        if request.url.path == "/authors/OL123A.json":
            return httpx.Response(200, json={"name": "Joseph W. Goodman"})
        if request.url.path == "/b/id/12345-L.jpg":
            return httpx.Response(200, content=b"cover-image", headers={"content-type": "image/jpeg"})
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_normalize_isbn_validates_and_derives_both_forms():
    normalized = normalize_isbn("0-07-024254-2")

    assert normalized.isbn_10 == "0070242542"
    assert normalized.isbn_13 == "9780070242548"


@pytest.mark.parametrize("value", ["0070242543", "9780070242549", "not-an-isbn"])
def test_normalize_isbn_rejects_invalid_values(value):
    with pytest.raises(ValueError, match="ISBN"):
        normalize_isbn(value)


def test_import_isbn_creates_edition_and_reuses_author(graph_with_books):
    client = make_client(graph_with_books)
    existing_author = client.add_node(
        type="author",
        properties={"name": "Joseph W. Goodman"},
        provenance="manual",
    )

    with _openlibrary_http() as http:
        summary = import_isbn(client, "0-07-024254-2", http=http)

    assert summary.books_added == 1
    assert summary.authors_added == 0
    assert summary.edges_added == 1
    book = client.get_node(summary.book_ids[0])
    props = book["properties"]
    assert props["title"] == "Introduction to Fourier Optics"
    assert props["edition"] == "2nd ed"
    assert props["year"] == 1996
    assert props["publisher"] == "McGraw-Hill"
    assert props["page_count"] == 441
    assert props["isbn_10"] == "0070242542"
    assert props["isbn_13"] == "9780070242548"
    assert props["citekey"] == "goodman1996introduction"
    assert props["openlibrary_edition"] == "/books/OL825209M"
    assert props["openlibrary_work"] == "/works/OL3008985W"
    assert props["_raw"]["openlibrary"] == GOODMAN_EDITION
    assert props["cover"]["path"] == "books/covers/goodman1996introduction.jpg"
    assert client.get_file(
        "books", "covers", "goodman1996introduction.jpg"
    ) == b"cover-image"
    edges = client.list_edges(
        source=book["id"], target=existing_author["id"], type="contributed_by"
    )
    assert edges[0]["properties"] == {"position": 0, "role": "author"}


def test_import_isbn_skips_an_existing_edition(graph_with_books):
    client = make_client(graph_with_books)
    with _openlibrary_http() as http:
        first = import_isbn(client, "9780070242548", http=http)
    with _openlibrary_http() as http:
        second = import_isbn(client, "9780070242548", http=http)

    assert first.books_added == 1
    assert second.books_added == 0
    assert second.skipped == ["9780070242548: already present"]


def _book_pdf() -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text(
        (72, 72),
        "Introduction to Fourier Optics\nJoseph W. Goodman\n"
        "Second Edition\nMcGraw-Hill, 1996\nISBN 0-07-024254-2",
        fontsize=14,
    )
    document.new_page().insert_text((72, 72), "Chapter 1")
    data = document.tobytes()
    document.close()
    return data


def test_google_books_fills_missing_openlibrary_fields(graph_with_books, monkeypatch):
    client = make_client(graph_with_books)
    edition = dict(GOODMAN_EDITION)
    edition.pop("description")
    monkeypatch.setenv("ANSA_GOOGLE_BOOKS_API_KEY", "test-key")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/isbn/9780070242548.json":
            return httpx.Response(200, json=edition)
        if request.url.path == "/authors/OL123A.json":
            return httpx.Response(200, json={"name": "Joseph W. Goodman"})
        if request.url.path == "/b/id/12345-L.jpg":
            return httpx.Response(200, content=b"cover-image")
        if request.url.path == "/books/v1/volumes":
            return httpx.Response(200, json={
                "items": [{
                    "id": "google-volume",
                    "volumeInfo": {
                        "title": "Introduction to Fourier Optics",
                        "description": "Description supplied by Google Books.",
                    },
                }]
            })
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        summary = import_isbn(client, "9780070242548", http=http)

    props = client.get_node(summary.book_ids[0])["properties"]
    assert props["description"] == "Description supplied by Google Books."
    assert props["google_books_id"] == "google-volume"
    assert props["_raw"]["google_books"]["items"][0]["id"] == "google-volume"


def test_import_book_bibtex_preserves_edition_fields_and_roles(graph_with_books, tmp_path):
    client = make_client(graph_with_books)
    bibliography = tmp_path / "book.bib"
    bibliography.write_text(
        """@book{wyszecki1982color,
          title = {Color Science},
          author = {Wyszecki, Guenter and Stiles, W. S.},
          editor = {Example, Editor},
          year = {1982},
          publisher = {Wiley},
          edition = {2nd},
          isbn = {9780471021063}
        }"""
    )

    summary = book_importers.import_bibtex(client, bibliography)

    assert summary.books_added == 1
    book = client.get_node(summary.book_ids[0])
    assert book["properties"]["publisher"] == "Wiley"
    assert book["properties"]["edition"] == "2nd"
    roles = sorted(
        edge.properties["role"]
        for edge, _author in graph_with_books.neighbors(
            __import__("uuid").UUID(book["id"]),
            edge_type="contributed_by",
            direction="out",
        )
    )
    assert roles == ["author", "author", "editor"]


def test_import_pdf_preserves_source_and_defers_full_ocr(graph_with_books, tmp_path):
    client = make_client(graph_with_books)
    source = _book_pdf()
    path = tmp_path / "goodman.pdf"
    path.write_bytes(source)

    with _openlibrary_http() as http:
        summary = book_importers.import_pdf(client, path, http=http)

    assert summary.books_added == 1
    book = client.get_node(summary.book_ids[0])
    props = book["properties"]
    assert props["pdf_page_count"] == 2
    assert props["text_status"] == "pending"
    assert props["pdf"]["content_hash"] == hashlib.sha256(source).hexdigest()
    assert props["pdf"]["managed_by_plugin"] == "books"
    assert client.get_file("books", "pdfs", "goodman1996introduction.pdf") == source


def test_import_pdf_uses_bounded_ocr_only_for_metadata(graph_with_books, tmp_path):
    client = make_client(graph_with_books)
    image_scan = pymupdf.open()
    image_scan.new_page()
    source = image_scan.tobytes()
    image_scan.close()
    path = tmp_path / "scan.pdf"
    path.write_bytes(source)

    with _openlibrary_http() as http:
        summary = book_importers.import_pdf(
            client,
            path,
            http=http,
            metadata_ocr_runner=lambda _source: _book_pdf(),
        )

    book = client.get_node(summary.book_ids[0])
    assert book["properties"]["text_status"] == "pending"
    assert client.get_file(
        "books", "pdfs", "goodman1996introduction.pdf"
    ) == source


def test_generated_citekey_avoids_paper_collisions(graph_with_books):
    client = make_client(graph_with_books)
    client.add_node(
        type="paper",
        properties={
            "title": "Another work",
            "citekey": "goodman1996introduction",
        },
        provenance="test",
    )

    with _openlibrary_http() as http:
        summary = import_isbn(client, "9780070242548", http=http)

    book = client.get_node(summary.book_ids[0])
    assert book["properties"]["citekey"].startswith("goodman1996introduction")
    assert book["properties"]["citekey"] != "goodman1996introduction"
