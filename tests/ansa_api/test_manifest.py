"""GET /api/manifest — agent-facing catalog of types, routes, and plugins."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from ansa_api import create_app

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def papers_client(graph_with_papers):
    app = create_app(graph_with_papers)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        async with app.router.lifespan_context(app):
            yield c


async def test_manifest_shape(papers_client):
    r = await papers_client.get("/api/manifest")
    assert r.status_code == 200
    data = r.json()

    assert set(data) == {"version", "node_types", "edge_types", "routes", "plugins"}
    assert isinstance(data["version"], str)
    assert isinstance(data["node_types"], list)
    assert isinstance(data["edge_types"], list)
    assert isinstance(data["routes"], list)
    assert isinstance(data["plugins"], list)


async def test_manifest_node_types_include_paper(papers_client):
    data = (await papers_client.get("/api/manifest")).json()
    names = {nt["name"] for nt in data["node_types"]}
    assert "paper" in names
    paper = next(nt for nt in data["node_types"] if nt["name"] == "paper")
    assert "required" in paper and isinstance(paper["required"], list)
    assert "optional" in paper and isinstance(paper["optional"], list)


async def test_manifest_edge_types_include_authored_by(papers_client):
    data = (await papers_client.get("/api/manifest")).json()
    names = {et["name"] for et in data["edge_types"]}
    assert "authored_by" in names
    edge = next(et for et in data["edge_types"] if et["name"] == "authored_by")
    assert "paper" in (edge["valid_source_types"] or [])


async def test_manifest_routes_filtered_to_api(papers_client):
    data = (await papers_client.get("/api/manifest")).json()
    paths = {(r["method"], r["path"]) for r in data["routes"]}
    assert ("GET", "/api/nodes") in paths
    assert ("POST", "/api/papers/import") in paths
    assert ("GET", "/api/manifest") in paths
    # Nothing outside /api/* leaks in.
    assert all(r["path"].startswith("/api/") for r in data["routes"])
    # HEAD/OPTIONS suppressed.
    assert all(r["method"] not in ("HEAD", "OPTIONS") for r in data["routes"])


async def test_manifest_plugins_include_papers(papers_client):
    data = (await papers_client.get("/api/manifest")).json()
    names = {p["name"] for p in data["plugins"]}
    assert "papers" in names
