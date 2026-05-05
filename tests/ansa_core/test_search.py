"""FTS5 search behavior."""

from __future__ import annotations

from ansa_core import Graph
from ansa_core.repository import SQLiteRepository


def _g(tmp_path) -> Graph:
    g = Graph(SQLiteRepository("sqlite:///:memory:", use_migrations=False), storage_root=tmp_path / "s")
    # Register a minimal paper schema directly so we don't depend on the
    # papers plugin being importable from this test.
    from ansa_papers import plugin as papers_plugin

    g.plugins.register_module(papers_plugin, name="papers")
    g.plugins.call_register_schemas(g.types)
    return g


def test_paper_indexed_on_create(tmp_path):
    g = _g(tmp_path)
    g.add_node("paper", {"title": "Cortical microcircuits in V1", "abstract": "We study LGN inputs."})
    hits = g.search("microcircuits")
    assert len(hits) == 1
    assert "<mark>" in hits[0]["snippet"]


def test_search_matches_abstract(tmp_path):
    g = _g(tmp_path)
    g.add_node("paper", {"title": "X", "abstract": "transformer attention is all you need"})
    g.add_node("paper", {"title": "Y", "abstract": "convolutional networks for vision"})
    hits = g.search("transformer")
    assert len(hits) == 1


def test_update_replaces_index(tmp_path):
    g = _g(tmp_path)
    p = g.add_node("paper", {"title": "Original title", "abstract": "anteater abstract"})
    p.properties = {"title": "Renamed", "abstract": "zebra abstract"}
    g.update_node(p)
    assert g.search("anteater") == []
    hits = g.search("zebra")
    assert len(hits) == 1


def test_delete_removes_from_index(tmp_path):
    g = _g(tmp_path)
    p = g.add_node("paper", {"title": "Ephemeral note", "abstract": "vanishing point"})
    g.delete_node(p.id)
    assert g.search("ephemeral") == []
    assert g.search("vanishing") == []


def test_authors_indexed_via_authored_by(tmp_path):
    g = _g(tmp_path)
    paper = g.add_node("paper", {"title": "Some paper", "abstract": "..."})
    author = g.add_node("author", {"name": "Hubel"})
    g.add_edge(paper.id, author.id, "authored_by", {"position": 0})
    hits = g.search("hubel")
    assert len(hits) == 1
    assert hits[0]["node_id"] == str(paper.id)


def test_author_rename_resyncs_papers(tmp_path):
    g = _g(tmp_path)
    paper = g.add_node("paper", {"title": "X", "abstract": "..."})
    author = g.add_node("author", {"name": "Smith"})
    g.add_edge(paper.id, author.id, "authored_by", {"position": 0})
    assert g.search("smith")
    author.properties = {"name": "Jones"}
    g.update_node(author)
    assert g.search("smith") == []
    assert g.search("jones")


def test_authored_by_delete_resyncs(tmp_path):
    g = _g(tmp_path)
    paper = g.add_node("paper", {"title": "X", "abstract": "..."})
    author = g.add_node("author", {"name": "Wiesel"})
    edge = g.add_edge(paper.id, author.id, "authored_by", {"position": 0})
    assert g.search("wiesel")
    g.delete_edge(edge.id)
    assert g.search("wiesel") == []


def test_type_filter(tmp_path):
    g = _g(tmp_path)
    g.add_node("paper", {"title": "Common keyword", "abstract": "..."})
    hits = g.search("common", type="paper")
    assert len(hits) == 1
    assert g.search("common", type="author") == []


def test_rebuild_fts_recovers_index(tmp_path):
    g = _g(tmp_path)
    p = g.add_node("paper", {"title": "Recoverable", "abstract": "after wipe"})
    g.repo.fts_clear()
    assert g.search("recoverable") == []
    n = g.rebuild_fts()
    assert n == 1
    assert g.search("recoverable")


def test_empty_query_returns_empty(tmp_path):
    g = _g(tmp_path)
    g.add_node("paper", {"title": "X", "abstract": "y"})
    assert g.search("") == []
    assert g.search("   ") == []
