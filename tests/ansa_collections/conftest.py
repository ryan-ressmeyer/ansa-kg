"""Collections-plugin test fixtures."""

import pytest

from ansa_core import Graph
from ansa_core.repository import SQLiteRepository


@pytest.fixture
def graph_with_collections(tmp_path) -> Graph:
    """Graph with the collections plugin's schemas registered."""
    from ansa_collections import plugin as coll_plugin

    g = Graph(
        SQLiteRepository("sqlite:///:memory:", use_migrations=False),
        storage_root=tmp_path / "storage",
    )
    g.plugins.register_module(coll_plugin, name="collections")
    g.plugins.call_register_schemas(g.types)
    return g


@pytest.fixture
def graph_with_collections_and_papers(tmp_path) -> Graph:
    """Graph with both collections and papers (papers used as member targets)."""
    from ansa_collections import plugin as coll_plugin
    from ansa_papers import plugin as papers_plugin

    g = Graph(
        SQLiteRepository("sqlite:///:memory:", use_migrations=False),
        storage_root=tmp_path / "storage",
    )
    g.plugins.register_module(coll_plugin, name="collections")
    g.plugins.register_module(papers_plugin, name="papers")
    g.plugins.call_register_schemas(g.types)
    return g


@pytest.fixture
def graph_with_collections_and_notes(tmp_path) -> Graph:
    """Graph with collections + notes (for the Phase-E theme-synthesis shape)."""
    from ansa_collections import plugin as coll_plugin
    from ansa_notes import plugin as notes_plugin

    g = Graph(
        SQLiteRepository("sqlite:///:memory:", use_migrations=False),
        storage_root=tmp_path / "storage",
    )
    g.plugins.register_module(coll_plugin, name="collections")
    g.plugins.register_module(notes_plugin, name="notes")
    g.plugins.call_register_schemas(g.types)
    return g
