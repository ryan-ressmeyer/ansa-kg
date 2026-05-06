"""Tests for the papers plugin's HTTP routes (POST /papers/import)."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from ansa_api.app import create_app


@pytest.fixture
def http(graph_with_papers):
    """Sync wrapper over httpx.AsyncClient against an in-process app.

    Mirrors `_AsgiBackend` but exposes raw multipart capability so the
    plugin route can be exercised end-to-end. `graph_with_papers` already
    has the papers plugin registered, so `create_app` will mount
    `/papers/import` via the `ansa_register_routes` hook.
    """
    app = create_app(graph=graph_with_papers)
    app.state.graph = graph_with_papers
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


def test_import_pdf_via_route(http, graph_with_papers):
    files = {"pdf": ("in.pdf", b"%PDF-1.4\nfake", "application/pdf")}
    data = {"title": "Web Drop", "authors": "Smith, Jane and Doe, John", "year": "2024"}
    r = http.post("/api/papers/import", files=files, data=data)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["papers_added"] == 1
    assert body["authors_added"] == 2
    assert body["paper_id"] is not None
    assert body["paper_ids"] == [body["paper_id"]]

    p = graph_with_papers.get_node(body["paper_id"])
    assert p.properties["title"] == "Web Drop"
    assert p.properties["citekey"] == "smith2024web"


def test_import_route_rejects_no_source(http):
    r = http.post("/api/papers/import", data={})
    assert r.status_code == 400
    assert "exactly one" in r.json()["detail"]


def test_import_route_rejects_multiple_sources(http):
    files = {"pdf": ("in.pdf", b"%PDF-1.4\nfake", "application/pdf")}
    r = http.post("/api/papers/import", files=files, data={"doi": "10.1234/x"})
    assert r.status_code == 400


def test_import_route_rejects_invalid_doi(http):
    r = http.post("/api/papers/import", data={"doi": "not-a-doi"})
    assert r.status_code == 400
    assert "invalid DOI" in r.json()["detail"]


def test_import_route_rejects_empty_pdf(http):
    files = {"pdf": ("empty.pdf", b"", "application/pdf")}
    r = http.post("/api/papers/import", files=files)
    assert r.status_code == 400
    assert "empty" in r.json()["detail"]
