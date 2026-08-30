import pytest

from ansa_core import Graph
from ansa_core.repository import SQLiteRepository


@pytest.fixture
def graph_with_books(tmp_path) -> Graph:
    from ansa_books import plugin as books_plugin
    from ansa_papers import plugin as papers_plugin

    graph = Graph(
        SQLiteRepository("sqlite:///:memory:", use_migrations=False),
        storage_root=tmp_path / "storage",
    )
    graph.plugins.register_module(papers_plugin, name="papers")
    graph.plugins.register_module(books_plugin, name="books")
    graph.plugins.call_register_schemas(graph.types)
    return graph
