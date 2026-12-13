"""HTTP /search and /similar."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from ansa_api import create_app
from ansa_core import Graph
from ansa_core.repository import SQLiteRepository


@pytest.fixture
def http(tmp_path):
    g = Graph(SQLiteRepository("sqlite:///:memory:", use_migrations=False), storage_root=tmp_path / "s")
    from ansa_papers import plugin as papers_plugin

    g.plugins.register_module(papers_plugin, name="papers")
    g.plugins.call_register_schemas(g.types)
    app = create_app(graph=g)
    app.state.graph = g
    return TestClient(app), g


def test_search_route_returns_hits(http):
    client, g = http
    g.add_node("paper", {"title": "Spike sorting in V1", "abstract": "kilosort approach"})
    r = client.post("/api/search", json={"q": "spike"})
    assert r.status_code == 200
    hits = r.json()
    assert len(hits) == 1
    assert hits[0]["type"] == "paper"



def test_search_hits_identify_the_paper(http):
    """A bare snippet forced a ~52 KB `node get` per hit just to learn which
    paper matched."""
    client, g = http
    g.add_node("paper", {"title": "Spike sorting in V1", "abstract": "kilosort",
                         "citekey": "doe2020spike", "year": 2020})
    hit = client.post("/api/search", json={"q": "kilosort"}).json()[0]
    assert (hit["title"], hit["citekey"], hit["year"]) == (
        "Spike sorting in V1", "doe2020spike", 2020,
    )

def test_search_type_filter(http):
    client, g = http
    g.add_node("paper", {"title": "shared word", "abstract": "x"})
    r = client.post("/api/search", json={"q": "shared", "type": "author"})
    assert r.status_code == 200
    assert r.json() == []


def test_search_invalid_limit(http):
    client, _ = http
    r = client.post("/api/search", json={"q": "x", "limit": 0})
    assert r.status_code == 400


def test_fts_rebuild_route(http):
    client, g = http
    g.add_node("paper", {"title": "Foo", "abstract": "bar"})
    r = client.post("/api/fts/rebuild")
    assert r.status_code == 200
    assert r.json() == {"rebuilt": 1}


def test_similar_requires_embedding(http):
    client, g = http
    p = g.add_node("paper", {"title": "no embedding", "abstract": "x"})
    r = client.post("/api/similar", json={"node_id": str(p.id)})
    assert r.status_code == 400


def test_similar_ranks_by_cosine(http):
    client, g = http
    anchor = g.add_node("paper", {"title": "a", "abstract": "x", "embedding": [1.0, 0.0]})
    near = g.add_node("paper", {"title": "near", "abstract": "x", "embedding": [0.99, 0.01]})
    far = g.add_node("paper", {"title": "far", "abstract": "x", "embedding": [0.0, 1.0]})
    r = client.post("/api/similar", json={"node_id": str(anchor.id), "limit": 5})
    assert r.status_code == 200
    hits = r.json()
    assert hits[0]["node_id"] == str(near.id)
    assert hits[-1]["node_id"] == str(far.id)
    assert hits[0]["score"] > hits[-1]["score"]


def test_similar_404(http):
    client, _ = http
    r = client.post("/api/similar", json={"node_id": "00000000-0000-0000-0000-000000000000"})
    assert r.status_code == 404


def test_search_hits_carry_both_id_and_node_id(http):
    """`search` returns `node_id` while every other endpoint returns `id`.

    Emitting both keeps existing callers working while letting a script use
    one identifier key across all three shapes.
    """
    client, g = http
    g.add_node("paper", {"title": "Binocular rivalry in V1"})
    r = client.post("/api/search", json={"q": "binocular"})
    assert r.status_code == 200
    hits = r.json()
    assert hits, "expected a hit"
    assert hits[0]["id"] == hits[0]["node_id"]


def test_similar_hits_carry_both_id_and_node_id(http):
    client, g = http
    anchor = g.add_node("paper", {"title": "A", "embedding": [1.0, 0.0]})
    g.add_node("paper", {"title": "B", "embedding": [0.9, 0.1]})
    r = client.post("/api/similar", json={"node_id": str(anchor.id), "limit": 5})
    assert r.status_code == 200
    hits = r.json()
    assert hits, "expected a hit"
    assert hits[0]["id"] == hits[0]["node_id"]
