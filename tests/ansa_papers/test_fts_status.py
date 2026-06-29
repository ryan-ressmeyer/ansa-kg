"""FTS stays current on write, and `fts status` reports drift (#6)."""

from __future__ import annotations

from ansa_plugin_sdk.testing import make_client


def test_search_hits_immediately_after_add(graph_with_papers):
    """A freshly added paper is searchable without a manual rebuild."""
    g = graph_with_papers
    c = make_client(g)
    try:
        c.add_node(
            type="paper",
            properties={"title": "The site of saccadic suppression", "citekey": "thilo2003site"},
            provenance="test",
        )
        hits = c.search("saccadic suppression")
        assert len(hits) == 1
        assert hits[0]["type"] == "paper"
    finally:
        c.close()


def test_fts_status_reports_healthy_and_stale(graph_with_papers):
    g = graph_with_papers
    c = make_client(g)
    try:
        c.add_node(type="paper", properties={"title": "A", "citekey": "a"}, provenance="test")
        c.add_node(type="paper", properties={"title": "B", "citekey": "b"}, provenance="test")

        status = c.fts_status()
        assert status["enabled"] is True
        assert status["indexed"] == 2
        assert status["indexable"] == 2
        assert status["stale"] is False

        # Simulate drift: clear the index out from under the nodes.
        g.repo.fts_clear()
        stale = c.fts_status()
        assert stale["indexed"] == 0
        assert stale["indexable"] == 2
        assert stale["stale"] is True

        # Rebuild repairs it.
        c.rebuild_fts()
        assert c.fts_status()["stale"] is False
    finally:
        c.close()
