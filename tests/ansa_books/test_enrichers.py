from __future__ import annotations

import hashlib
import importlib

import httpx

from ansa_plugin_sdk.testing import make_client

from .test_importers import _book_pdf


def _seed_book(client, pdf_bytes: bytes):
    client.put_file(
        "books", "pdfs", "goodman1996introduction.pdf", pdf_bytes,
        content_type="application/pdf",
    )
    return client.add_node(
        type="book",
        properties={
            "title": "Introduction to Fourier Optics",
            "citekey": "goodman1996introduction",
            "pdf": {
                "kind": "file_ref",
                "path": "books/pdfs/goodman1996introduction.pdf",
                "content_hash": hashlib.sha256(pdf_bytes).hexdigest(),
                "managed_by_plugin": "books",
            },
            "text_status": "pending",
        },
        provenance="test",
    )


def test_extract_text_preserves_pages_and_original_pdf(graph_with_books):
    enrichers = importlib.import_module("ansa_books.enrichers")
    client = make_client(graph_with_books)
    source = _book_pdf()
    book = _seed_book(client, source)

    result = enrichers.run_ocr(client, book["id"])

    assert result.status == "extracted-text"
    updated = client.get_node(book["id"])["properties"]
    assert updated["text"]["path"] == "books/text/goodman1996introduction.txt"
    assert updated["page_map"]["path"] == "books/page-maps/goodman1996introduction.json"
    assert client.get_file("books", "pdfs", "goodman1996introduction.pdf") == source
    text = client.get_file(
        "books", "text", "goodman1996introduction.txt"
    ).decode()
    assert "Introduction to Fourier Optics" in text
    assert "\f" in text


def test_metadata_embedding_excludes_whole_book_text(graph_with_books):
    enrichers = importlib.import_module("ansa_books.enrichers")
    client = make_client(graph_with_books)
    prompts = []

    def handler(request: httpx.Request) -> httpx.Response:
        prompts.append(__import__("json").loads(request.content)["prompt"])
        return httpx.Response(200, json={"embedding": [0.25, 0.75]})

    book = client.add_node(
        type="book",
        properties={
            "title": "Introduction to Fourier Optics",
            "description": "Diffraction and imaging",
            "subjects": ["Physical optics"],
        },
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        result = enrichers.run_embed(client, book["id"], http=http)

    assert result.status == "done"
    assert prompts == [
        "Introduction to Fourier Optics\n\nDiffraction and imaging\n\nPhysical optics"
    ]
    props = client.get_node(book["id"])["properties"]
    assert props["embedding"] == [0.25, 0.75]


def test_page_range_and_search_return_pdf_page_numbers(graph_with_books):
    enrichers = importlib.import_module("ansa_books.enrichers")
    client = make_client(graph_with_books)
    book = _seed_book(client, _book_pdf())
    enrichers.run_ocr(client, book["id"])

    page_two = enrichers.read_text(client, book["id"], pages="2")
    hits = enrichers.search_text(client, book["id"], "Chapter")

    assert page_two.strip() == "Chapter 1"
    assert hits[0]["pdf_page"] == 2
    assert "Chapter 1" in hits[0]["snippet"]
