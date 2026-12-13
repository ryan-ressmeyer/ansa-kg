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
    r = await client.get("/api/healthz")
    assert r.status_code == 200
    assert r.json() == {"ok": True}


async def test_node_crud_roundtrip(client):
    r = await client.post("/api/nodes", json={"type": "note", "properties": {"title": "hi"}})
    assert r.status_code == 201
    node = r.json()
    nid = node["id"]
    assert node["type"] == "note"
    assert node["properties"]["title"] == "hi"

    r = await client.get(f"/api/nodes/{nid}")
    assert r.status_code == 200
    assert r.json()["id"] == nid

    r = await client.patch(
        f"/api/nodes/{nid}", json={"properties": {"title": "hi2"}, "provenance": "edited"},
    )
    assert r.status_code == 200
    assert r.json()["properties"]["title"] == "hi2"
    assert r.json()["provenance"] == "edited"

    r = await client.get("/api/nodes", params={"type": "note"})
    assert r.status_code == 200
    assert len(r.json()) == 1

    r = await client.delete(f"/api/nodes/{nid}")
    assert r.status_code == 200
    assert r.json() == {"deleted": True}

    r = await client.get(f"/api/nodes/{nid}")
    assert r.status_code == 404


async def test_put_node_is_an_alias_for_patch(client):
    """PUT used to 405 while PATCH worked. Both now hit the same handler."""
    r = await client.post(
        "/api/nodes", json={"type": "note", "properties": {"title": "hi"}},
    )
    nid = r.json()["id"]

    r = await client.put(
        f"/api/nodes/{nid}",
        json={"properties": {"title": "via put"}, "provenance": "edited"},
    )
    assert r.status_code == 200
    assert r.json()["properties"]["title"] == "via put"
    assert r.json()["provenance"] == "edited"


async def test_node_update_replaces_properties_wholesale(client):
    """Both verbs replace rather than merge — omitted keys are dropped.

    `clear_paper_doi` unsets fields by omitting them from a full property
    dict, so replace semantics are load-bearing, not incidental.
    """
    r = await client.post(
        "/api/nodes",
        json={"type": "note", "properties": {"title": "hi", "tags": ["a"]}},
    )
    nid = r.json()["id"]

    r = await client.patch(f"/api/nodes/{nid}", json={"properties": {"title": "only"}})
    assert r.status_code == 200
    assert r.json()["properties"] == {"title": "only"}


async def test_list_nodes_summary_strips_heavy_props(client):
    heavy = {
        "title": "Lean Me",
        "citekey": "doe2020lean",
        "year": 2020,
        "_raw": {"crossref": {"reference": [{"DOI": "10.1/x"}] * 50}},
        "embedding": [0.1] * 768,
        "text": "full plain text body",
    }
    nid = (await client.post(
        "/api/nodes", json={"type": "paper", "properties": heavy},
    )).json()["id"]

    # Default (no summary): full properties round-trip.
    full = (await client.get("/api/nodes", params={"type": "paper"})).json()
    assert len(full) == 1
    assert "_raw" in full[0]["properties"]
    assert "embedding" in full[0]["properties"]

    # summary=true: heavy props dropped, display props retained.
    lean = (await client.get(
        "/api/nodes", params={"type": "paper", "summary": "true"},
    )).json()
    assert len(lean) == 1
    props = lean[0]["properties"]
    assert props["title"] == "Lean Me"
    assert props["citekey"] == "doe2020lean"
    assert props["year"] == 2020
    assert "_raw" not in props
    assert "embedding" not in props
    assert "text" not in props
    assert lean[0]["id"] == nid



async def test_get_node_offers_summary_and_fields(client):
    """One paper's `_raw` + embedding is ~47 KB of a ~52 KB `node get`."""
    props = {"title": "Lean Me", "_raw": {"big": "x"}, "embedding": [0.1] * 8}
    nid = (await client.post(
        "/api/nodes", json={"type": "paper", "properties": props},
    )).json()["id"]

    full = (await client.get(f"/api/nodes/{nid}")).json()["properties"]
    assert "_raw" in full and "embedding" in full

    lean = (await client.get(f"/api/nodes/{nid}", params={"summary": "true"})).json()
    assert lean["properties"] == {"title": "Lean Me"}

    picked = (await client.get(f"/api/nodes/{nid}", params={"fields": "embedding"})).json()
    assert picked["properties"] == {"embedding": [0.1] * 8}

async def test_edge_crud_and_neighbors(client):
    a = (await client.post("/api/nodes", json={"type": "note"})).json()
    b = (await client.post("/api/nodes", json={"type": "note"})).json()

    r = await client.post(
        "/api/edges",
        json={"source": a["id"], "target": b["id"], "type": "links_to"},
    )
    assert r.status_code == 201
    eid = r.json()["id"]

    r = await client.get(f"/api/nodes/{a['id']}/neighbors", params={"direction": "out"})
    assert r.status_code == 200
    items = r.json()
    assert len(items) == 1
    assert items[0]["node"]["id"] == b["id"]
    assert items[0]["edge"]["type"] == "links_to"

    r = await client.delete(f"/api/edges/{eid}")
    assert r.status_code == 200
    assert r.json() == {"deleted": True}


async def test_neighbors_404(client):
    r = await client.get("/api/nodes/00000000-0000-0000-0000-000000000000/neighbors")
    assert r.status_code == 404


async def test_query_endpoint(client):
    await client.post("/api/nodes", json={"type": "paper", "properties": {"year": 2021}})
    await client.post("/api/nodes", json={"type": "paper", "properties": {"year": 2019}})

    r = await client.post(
        "/api/query",
        json={"type": "paper", "where": {"year": {"ge": 2020}}},
    )
    assert r.status_code == 200
    rows = r.json()
    assert len(rows) == 1
    assert rows[0]["properties"]["year"] == 2021


async def test_query_bad_spec(client):
    r = await client.post("/api/query", json={"where": {"x": {"weird_op": 1}}})
    assert r.status_code == 400


async def test_validation_error_returns_422(papers_client):
    r = await papers_client.post(
        "/api/nodes",
        json={"type": "paper", "properties": {}},  # missing required title/authors
    )
    assert r.status_code == 422
    assert "errors" in r.json()["detail"]


async def test_types_listing(papers_client):
    r = await papers_client.get("/api/types")
    assert r.status_code == 200
    body = r.json()
    assert "paper" in body["nodes"]
    assert "cites" in body["edges"]
    # cite_candidate is registered but flagged transient.
    assert "cite_candidate" in body["nodes"]
    assert "cite_candidate" in body["transient_nodes"]
    assert "paper" not in body["transient_nodes"]

    r = await papers_client.get("/api/types/paper", params={"kind": "node"})
    assert r.status_code == 200
    assert r.json()["name"] == "paper"
    assert "title" in r.json()["fields"]
    assert r.json()["transient"] is False

    r = await papers_client.get(
        "/api/types/cite_candidate", params={"kind": "node"}
    )
    assert r.status_code == 200
    assert r.json()["transient"] is True

    r = await papers_client.get("/api/types/missing")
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
    r = await papers_client.get("/api/plugins")
    assert r.status_code == 200
    names = [p["name"] for p in r.json()]
    assert "papers" in names


HEAVY_PROPS = {
    "title": "Heavy",
    "embedding": [0.1] * 768,
    "text": {"kind": "file_ref", "path": "papers/ocr/x.txt"},
    "_raw": {"crossref": {"reference": [{"key": "r"} for _ in range(200)]}},
}


async def test_neighbors_summary_strips_heavy_props(client):
    a = (await client.post("/api/nodes", json={
        "type": "note", "properties": {"title": "anchor"}})).json()
    b = (await client.post("/api/nodes", json={
        "type": "note", "properties": HEAVY_PROPS})).json()
    await client.post("/api/edges", json={
        "source": a["id"], "target": b["id"], "type": "rel"})

    r = await client.get(
        f"/api/nodes/{a['id']}/neighbors", params={"summary": "true"},
    )
    assert r.status_code == 200
    props = r.json()[0]["node"]["properties"]
    assert props["title"] == "Heavy"
    for dropped in ("embedding", "text", "_raw"):
        assert dropped not in props


async def test_neighbors_full_by_default(client):
    a = (await client.post("/api/nodes", json={
        "type": "note", "properties": {"title": "anchor"}})).json()
    b = (await client.post("/api/nodes", json={
        "type": "note", "properties": HEAVY_PROPS})).json()
    await client.post("/api/edges", json={
        "source": a["id"], "target": b["id"], "type": "rel"})

    r = await client.get(f"/api/nodes/{a['id']}/neighbors")
    assert "embedding" in r.json()[0]["node"]["properties"]


async def test_query_summary_strips_heavy_props(client):
    await client.post("/api/nodes", json={"type": "note", "properties": HEAVY_PROPS})

    r = await client.post(
        "/api/query", json={"type": "note"}, params={"summary": "true"},
    )
    assert r.status_code == 200
    props = r.json()[0]["properties"]
    assert props["title"] == "Heavy"
    for dropped in ("embedding", "text", "_raw"):
        assert dropped not in props


async def test_query_full_by_default(client):
    await client.post("/api/nodes", json={"type": "note", "properties": HEAVY_PROPS})
    r = await client.post("/api/query", json={"type": "note"})
    assert "embedding" in r.json()[0]["properties"]


async def test_list_nodes_fields_projects_properties(client):
    await client.post("/api/nodes", json={"type": "note", "properties": HEAVY_PROPS})
    r = await client.get(
        "/api/nodes", params={"type": "note", "fields": "title,embedding"},
    )
    assert r.status_code == 200
    assert set(r.json()[0]["properties"]) == {"title", "embedding"}


async def test_query_fields_projects_properties(client):
    await client.post("/api/nodes", json={"type": "note", "properties": HEAVY_PROPS})
    r = await client.post(
        "/api/query", json={"type": "note"}, params={"fields": "title"},
    )
    assert r.status_code == 200
    assert set(r.json()[0]["properties"]) == {"title"}


async def test_neighbors_fields_projects_properties(client):
    a = (await client.post("/api/nodes", json={
        "type": "note", "properties": {"title": "anchor"}})).json()
    b = (await client.post("/api/nodes", json={
        "type": "note", "properties": HEAVY_PROPS})).json()
    await client.post("/api/edges", json={
        "source": a["id"], "target": b["id"], "type": "rel"})
    r = await client.get(
        f"/api/nodes/{a['id']}/neighbors", params={"fields": "title"},
    )
    assert r.status_code == 200
    assert set(r.json()[0]["node"]["properties"]) == {"title"}


async def test_fields_ignores_keys_the_node_lacks(client):
    await client.post("/api/nodes", json={"type": "note", "properties": HEAVY_PROPS})
    r = await client.get(
        "/api/nodes", params={"type": "note", "fields": "title,nonexistent"},
    )
    assert set(r.json()[0]["properties"]) == {"title"}
