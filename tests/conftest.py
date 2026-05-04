import pytest

from ansa_core import Graph
from ansa_core.repository import SQLiteRepository


@pytest.fixture
def graph() -> Graph:
    """Fresh in-memory graph, no plugin discovery."""
    return Graph(SQLiteRepository("sqlite:///:memory:"))


@pytest.fixture
def graph_with_papers() -> Graph:
    """Graph with the papers plugin's schemas registered (no entry-point discovery)."""
    from ansa_papers import plugin as papers_plugin

    g = Graph(SQLiteRepository("sqlite:///:memory:"))
    g.plugins.register_module(papers_plugin, name="papers")
    g.plugins.call_register_schemas(g.types)
    return g
