"""Tests for the papers plugin's HTTP routes (POST /papers/import)."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from ansa_api.app import create_app
from ansa_cli.client import Client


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


def test_set_doi_route_updates_paper_without_fetch(http, graph_with_papers):
    paper = graph_with_papers.add_node(
        "paper",
        {"title": "Saccadic Suppression", "doi": "10.2307/j.ctvwh8dr6.50"},
    )

    r = http.post(
        f"/api/papers/{paper.id}/doi",
        json={"doi": "https://doi.org/10.1037/H0037368", "fetch": False},
    )

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "updated"
    assert body["old_doi"] == "10.2307/j.ctvwh8dr6.50"
    assert body["new_doi"] == "10.1037/h0037368"
    updated = graph_with_papers.get_node(paper.id)
    assert updated.properties["doi"] == "10.1037/h0037368"
    assert updated.properties["metadata_source"] == "doi-override"


def test_set_doi_route_reports_duplicate_conflict(http, graph_with_papers):
    graph_with_papers.add_node("paper", {"title": "Existing", "doi": "10.1037/h0037368"})
    target = graph_with_papers.add_node("paper", {"title": "Target"})

    r = http.post(
        f"/api/papers/{target.id}/doi",
        json={"doi": "10.1037/h0037368", "fetch": False},
    )

    assert r.status_code == 409
    assert "already used" in r.json()["detail"]


def test_set_doi_route_clear_unsets_doi_and_metadata_signals(http, graph_with_papers):
    paper = graph_with_papers.add_node(
        "paper",
        {
            "title": "Spike sorting",
            "doi": "10.5040/bogus",
            "metadata_source": "s2-match",
            "metadata_score": 100,
        },
    )

    r = http.post(f"/api/papers/{paper.id}/doi", json={"clear": True})

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "cleared"
    assert body["old_doi"] == "10.5040/bogus"
    assert body["new_doi"] is None
    props = graph_with_papers.get_node(paper.id).properties
    assert "doi" not in props
    assert "metadata_source" not in props
    assert "metadata_score" not in props


def test_set_doi_route_rejects_missing_doi_and_clear(http, graph_with_papers):
    paper = graph_with_papers.add_node("paper", {"title": "T"})
    r = http.post(f"/api/papers/{paper.id}/doi", json={"fetch": False})
    assert r.status_code in (400, 422)


def test_set_doi_route_rejects_clear_with_doi(http, graph_with_papers):
    paper = graph_with_papers.add_node("paper", {"title": "T"})
    r = http.post(
        f"/api/papers/{paper.id}/doi",
        json={"clear": True, "doi": "10.1037/h0037368"},
    )
    assert r.status_code in (400, 422)


def test_client_set_paper_doi_clear(graph_with_papers):
    paper = graph_with_papers.add_node(
        "paper", {"title": "T", "doi": "10.5040/bogus", "metadata_source": "s2-match"},
    )
    client = Client.in_process(graph_with_papers)
    try:
        result = client.set_paper_doi(paper.id, clear=True)
    finally:
        client.close()

    assert result["status"] == "cleared"
    assert result["new_doi"] is None
    props = graph_with_papers.get_node(paper.id).properties
    assert "doi" not in props


def test_client_set_paper_doi_method(graph_with_papers):
    paper = graph_with_papers.add_node("paper", {"title": "Saccadic Suppression"})
    client = Client.in_process(graph_with_papers)
    try:
        result = client.set_paper_doi(paper.id, doi="https://doi.org/10.1037/H0037368", fetch=False)
    finally:
        client.close()

    assert result["status"] == "updated"
    assert result["new_doi"] == "10.1037/h0037368"
    updated = graph_with_papers.get_node(paper.id)
    assert updated.properties["doi"] == "10.1037/h0037368"
