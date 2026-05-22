"""Author-scoped FTS search via the `authors` parameter."""

from __future__ import annotations

from ansa_core import Graph
from ansa_core.repository import SQLiteRepository


def _g(tmp_path) -> Graph:
    g = Graph(
        SQLiteRepository("sqlite:///:memory:", use_migrations=False),
        storage_root=tmp_path / "s",
    )
    from ansa_papers import plugin as papers_plugin

    g.plugins.register_module(papers_plugin, name="papers")
    g.plugins.call_register_schemas(g.types)
    return g


def _seed(g: Graph):
    """Two papers, two authors. Returns (paper1_id, paper2_id) as strs."""
    paper1 = g.add_node(
        "paper",
        {
            "title": (
                "Activity in primate visual cortex is minimally driven by "
                "spontaneous movements"
            ),
            "abstract": "We measured cortical activity during movements.",
        },
    )
    paper2 = g.add_node(
        "paper",
        {
            "title": "An unrelated paper about widgets",
            "abstract": "Widgets are interesting.",
        },
    )
    talluri = g.add_node("author", {"name": "Bharath Talluri"})
    nienborg = g.add_node("author", {"name": "Hendrikje Nienborg"})
    # Edge direction: paper -> author (verified against Graph._authors_text /
    # _fts_resync_paper using direction="out" on authored_by).
    g.add_edge(paper1.id, talluri.id, "authored_by", {"position": 0})
    g.add_edge(paper1.id, nienborg.id, "authored_by", {"position": 1})
    g.add_edge(paper2.id, talluri.id, "authored_by", {"position": 0})
    return str(paper1.id), str(paper2.id)


def test_authors_both_required_filters_to_intersection(tmp_path):
    g = _g(tmp_path)
    p1, _p2 = _seed(g)
    hits = g.search("", authors=["talluri", "hendrikje"])
    ids = [h["node_id"] for h in hits]
    assert ids == [p1]


def test_authors_single_matches_all_their_papers(tmp_path):
    g = _g(tmp_path)
    p1, p2 = _seed(g)
    hits = g.search("", authors=["talluri"])
    ids = sorted(h["node_id"] for h in hits)
    assert ids == sorted([p1, p2])


def test_authors_case_and_whitespace_insensitive(tmp_path):
    g = _g(tmp_path)
    p1, _p2 = _seed(g)
    hits = g.search("", authors=[" Talluri ", "HENDRIKJE"])
    ids = [h["node_id"] for h in hits]
    assert ids == [p1]


def test_authors_empty_or_none_preserves_existing_short_circuit(tmp_path):
    g = _g(tmp_path)
    _seed(g)
    assert g.search("", authors=None) == []
    assert g.search("", authors=[]) == []
    # Whitespace-only tokens reduce to zero usable -> same short-circuit.
    assert g.search("", authors=["   ", ""]) == []


def test_combined_title_and_author_match(tmp_path):
    g = _g(tmp_path)
    p1, _p2 = _seed(g)
    hits = g.search("movements", authors=["talluri"])
    ids = [h["node_id"] for h in hits]
    assert ids == [p1]


def test_author_column_scope_does_not_match_title_text(tmp_path):
    """A title containing 'talluri' but with no Talluri author must not match."""
    g = _g(tmp_path)
    # Paper with "talluri" in title but no Talluri authored_by edge.
    g.add_node(
        "paper",
        {"title": "A note on talluri-style analyses", "abstract": "..."},
    )
    other_author = g.add_node("author", {"name": "Someone Else"})
    # Attach a different author so the paper is indexed with non-empty authors.
    paper = g.list_nodes(type="paper")[0]
    g.add_edge(paper.id, other_author.id, "authored_by", {"position": 0})

    hits = g.search("", authors=["talluri"])
    assert hits == []
    # Sanity: free-text path *does* find it.
    free = g.search("talluri")
    assert len(free) == 1
