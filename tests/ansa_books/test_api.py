from __future__ import annotations

import asyncio

import httpx
import pytest

from ansa_api.app import create_app

from .test_importers import GOODMAN_EDITION, _book_pdf
from .test_enrichers import _seed_book


@pytest.fixture
def http(graph_with_books):
    app = create_app(graph=graph_with_books)
    app.state.graph = graph_with_books
    loop = asyncio.new_event_loop()
    transport = httpx.ASGITransport(app=app)
    client = httpx.AsyncClient(transport=transport, base_url="http://ansa")

    class Sync:
        def post(self, path, **kwargs):
            return loop.run_until_complete(client.post(path, **kwargs))

        def get(self, path, **kwargs):
            return loop.run_until_complete(client.get(path, **kwargs))

    yield Sync()
    loop.run_until_complete(client.aclose())
    loop.close()


@pytest.fixture
def openlibrary(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/isbn/9780070242548.json":
            return httpx.Response(200, json=GOODMAN_EDITION)
        if request.url.path == "/authors/OL123A.json":
            return httpx.Response(200, json={"name": "Joseph W. Goodman"})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    original = httpx.Client
    monkeypatch.setattr(
        "ansa_books.importers.httpx.Client",
        lambda *args, **kwargs: original(transport=transport),
    )


def test_import_isbn_via_route(http, openlibrary):
    response = http.post("/api/books/import", data={"isbn": "0-07-024254-2"})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["books_added"] == 1
    assert len(body["book_ids"]) == 1


def test_extract_pdf_route_is_read_only(http, graph_with_books, openlibrary):
    response = http.post(
        "/api/books/extract",
        files={"pdf": ("goodman.pdf", _book_pdf(), "application/pdf")},
    )

    assert response.status_code == 200, response.text
    assert response.json()["isbn_13"] == "9780070242548"
    assert response.json()["pdf_page_count"] == 2
    assert response.json()["title"] == "Introduction to Fourier Optics"
    assert response.json()["edition"] == "2nd ed"
    assert response.json()["year"] == 1996
    assert graph_with_books.list_nodes(type="book") == []


def test_enrich_and_read_page_text_via_routes(http, graph_with_books):
    from ansa_plugin_sdk.testing import make_client

    graph_client = make_client(graph_with_books)
    book = _seed_book(graph_client, _book_pdf())

    enriched = http.post(f"/api/books/{book['id']}/enrich", json={"ocr": True})

    assert enriched.status_code == 200, enriched.text
    assert enriched.json()["status"] == "extracted-text"
    page = http.get(
        f"/api/books/{book['id']}/text", params={"pages": "2"}
    )
    assert page.status_code == 200
    assert page.json()["text"].strip() == "Chapter 1"
    searched = http.get(
        f"/api/books/{book['id']}/text/search", params={"q": "Chapter"}
    )
    assert searched.status_code == 200
    assert searched.json()[0]["pdf_page"] == 2


def test_set_pdf_and_cover_store_book_owned_files(http, graph_with_books):
    source = _book_pdf()
    book = graph_with_books.add_node(
        "book", {"title": "Fourier Optics", "citekey": "goodman1996introduction"}
    )

    pdf_response = http.post(
        f"/api/books/{book.id}/pdf",
        files={"file": ("scan.pdf", source, "application/pdf")},
    )
    cover_response = http.post(
        f"/api/books/{book.id}/cover",
        files={"file": ("cover.jpg", b"jpeg-bytes", "image/jpeg")},
    )

    assert pdf_response.status_code == 200, pdf_response.text
    assert cover_response.status_code == 200, cover_response.text
    props = graph_with_books.get_node(book.id).properties
    assert props["pdf"]["path"] == "books/pdfs/goodman1996introduction.pdf"
    assert props["text_status"] == "pending"
    assert props["cover"]["path"] == "books/covers/goodman1996introduction.jpg"
    assert graph_with_books.storage.get(
        "books", "pdfs", "goodman1996introduction.pdf"
    ).read_bytes() == source


def test_edit_book_metadata_and_contributors(http, graph_with_books):
    book = graph_with_books.add_node(
        "book", {"title": "Old", "publisher": "Old Press"}
    )

    response = http.post(
        f"/api/books/{book.id}/metadata",
        json={
            "title": "Introduction to Fourier Optics",
            "publisher": "McGraw-Hill",
            "edition": "2nd ed",
            "authors": ["Joseph W. Goodman"],
        },
    )

    assert response.status_code == 200, response.text
    props = response.json()["properties"]
    assert props["title"] == "Introduction to Fourier Optics"
    assert props["publisher"] == "McGraw-Hill"
    neighbors = graph_with_books.neighbors(
        book.id, edge_type="contributed_by", direction="out"
    )
    assert neighbors[0][1].properties["name"] == "Joseph W. Goodman"


def test_create_manual_book_citation_via_route(http, graph_with_books):
    book = graph_with_books.add_node("book", {"title": "Book"})
    paper = graph_with_books.add_node("paper", {"title": "Paper"})

    response = http.post(
        f"/api/books/{book.id}/citations",
        json={"target_id": str(paper.id), "context": "Chapter 4"},
    )

    assert response.status_code == 201, response.text
    assert response.json()["type"] == "cites"
    assert response.json()["properties"]["context"] == "Chapter 4"


def test_upload_and_list_book_attachment(http, graph_with_books):
    book = graph_with_books.add_node("book", {"title": "Color Science"})

    uploaded = http.post(
        f"/api/books/{book.id}/attachments",
        files={"file": ("data.csv", b"x,y\n1,2\n", "text/csv")},
        data={"kind": "dataset", "title": "Luminous efficiency"},
    )

    assert uploaded.status_code == 201, uploaded.text
    attachment = uploaded.json()
    assert attachment["book_id"] == str(book.id)
    assert attachment["kind"] == "dataset"
    assert graph_with_books.storage.get(
        "books", "attachments", f"{book.id}/data.csv"
    ).read_bytes() == b"x,y\n1,2\n"
    listed = http.get(f"/api/books/{book.id}/attachments")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [attachment["id"]]
    downloaded = http.get(f"/api/attachments/{attachment['id']}/content")
    assert downloaded.status_code == 200, downloaded.text
    assert downloaded.content == b"x,y\n1,2\n"


def test_import_route_requires_one_source(http):
    response = http.post("/api/books/import", data={})

    assert response.status_code == 400
    assert "exactly one" in response.json()["detail"]
