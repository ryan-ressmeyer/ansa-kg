"""HTTP API tests using httpx.ASGITransport against an in-memory Graph."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from ansa_api import create_app

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def client(graph):
    app = create_app(graph)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        async with app.router.lifespan_context(app):
            yield c


@pytest.fixture
async def papers_client(graph_with_papers):
    app = create_app(graph_with_papers)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        async with app.router.lifespan_context(app):
            yield c


async def test_healthz(client):
    r = await client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"ok": True}


async def test_node_crud_roundtrip(client):
    r = await client.post("/nodes", json={"type": "note", "properties": {"title": "hi"}})
    assert r.status_code == 201
    node = r.json()
    nid = node["id"]
    assert node["type"] == "note"
    assert node["properties"]["title"] == "hi"

    r = await client.get(f"/nodes/{nid}")
    assert r.status_code == 200
    assert r.json()["id"] == nid

    r = await client.patch(
        f"/nodes/{nid}", json={"properties": {"title": "hi2"}, "provenance": "edited"},
    )
    assert r.status_code == 200
    assert r.json()["properties"]["title"] == "hi2"
    assert r.json()["provenance"] == "edited"

    r = await client.get("/nodes", params={"type": "note"})
    assert r.status_code == 200
    assert len(r.json()) == 1

    r = await client.delete(f"/nodes/{nid}")
    assert r.status_code == 200
    assert r.json() == {"deleted": True}

    r = await client.get(f"/nodes/{nid}")
    assert r.status_code == 404


async def test_edge_crud_and_neighbors(client):
    a = (await client.post("/nodes", json={"type": "note"})).json()
    b = (await client.post("/nodes", json={"type": "note"})).json()

    r = await client.post(
        "/edges",
        json={"source": a["id"], "target": b["id"], "type": "links_to"},
    )
    assert r.status_code == 201
    eid = r.json()["id"]

    r = await client.get(f"/nodes/{a['id']}/neighbors", params={"direction": "out"})
    assert r.status_code == 200
    items = r.json()
    assert len(items) == 1
    assert items[0]["node"]["id"] == b["id"]
    assert items[0]["edge"]["type"] == "links_to"

    r = await client.delete(f"/edges/{eid}")
    assert r.status_code == 200
    assert r.json() == {"deleted": True}


async def test_neighbors_404(client):
    r = await client.get("/nodes/00000000-0000-0000-0000-000000000000/neighbors")
    assert r.status_code == 404


async def test_query_endpoint(client):
    await client.post("/nodes", json={"type": "paper", "properties": {"year": 2021}})
    await client.post("/nodes", json={"type": "paper", "properties": {"year": 2019}})

    r = await client.post(
        "/query",
        json={"type": "paper", "where": {"year": {"ge": 2020}}},
    )
    assert r.status_code == 200
    rows = r.json()
    assert len(rows) == 1
    assert rows[0]["properties"]["year"] == 2021


async def test_query_bad_spec(client):
    r = await client.post("/query", json={"where": {"x": {"weird_op": 1}}})
    assert r.status_code == 400


async def test_validation_error_returns_422(papers_client):
    r = await papers_client.post(
        "/nodes",
        json={"type": "paper", "properties": {}},  # missing required title/authors
    )
    assert r.status_code == 422
    assert "errors" in r.json()["detail"]


async def test_types_listing(papers_client):
    r = await papers_client.get("/types")
    assert r.status_code == 200
    body = r.json()
    assert "paper" in body["nodes"]
    assert "cites" in body["edges"]

    r = await papers_client.get("/types/paper", params={"kind": "node"})
    assert r.status_code == 200
    assert r.json()["name"] == "paper"
    assert "title" in r.json()["fields"]

    r = await papers_client.get("/types/missing")
    assert r.status_code == 404


async def test_spa_index_served_when_build_exists(client, tmp_path, monkeypatch):
    # Synthesize a minimal build dir and create a fresh app pointed at it.
    build = tmp_path / "build"
    (build / "_app").mkdir(parents=True)
    (build / "index.html").write_text("<html>hi</html>")
    monkeypatch.setenv("ANSA_WEB_BUILD", str(build))

    from ansa_api import create_app
    from httpx import ASGITransport, AsyncClient
    from ansa_core import Graph
    from ansa_core.repository import SQLiteRepository

    app = create_app(graph=Graph(SQLiteRepository("sqlite:///:memory:", use_migrations=False)))
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        async with app.router.lifespan_context(app):
            r = await c.get("/")
            assert r.status_code == 200
            assert "hi" in r.text


async def test_plugins_listing(papers_client):
    r = await papers_client.get("/plugins")
    assert r.status_code == 200
    names = [p["name"] for p in r.json()]
    assert "papers" in names
