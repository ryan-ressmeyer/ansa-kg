"""Notes-plugin test fixtures."""

import pytest

from ansa_core import Graph
from ansa_core.repository import SQLiteRepository


@pytest.fixture
def graph_with_notes(tmp_path) -> Graph:
    """Graph with the notes plugin's schemas registered."""
    from ansa_notes import plugin as notes_plugin

    g = Graph(
        SQLiteRepository("sqlite:///:memory:", use_migrations=False),
        storage_root=tmp_path / "storage",
    )
    g.plugins.register_module(notes_plugin, name="notes")
    g.plugins.call_register_schemas(g.types)
    return g


@pytest.fixture
def graph_with_notes_and_papers(tmp_path) -> Graph:
    """Graph with both notes and papers plugins (papers used as attach targets)."""
    from ansa_notes import plugin as notes_plugin
    from ansa_papers import plugin as papers_plugin

    g = Graph(
        SQLiteRepository("sqlite:///:memory:", use_migrations=False),
        storage_root=tmp_path / "storage",
    )
    g.plugins.register_module(notes_plugin, name="notes")
    g.plugins.register_module(papers_plugin, name="papers")
    g.plugins.call_register_schemas(g.types)
    return g
