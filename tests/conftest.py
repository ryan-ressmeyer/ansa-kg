"""Test fixtures.

Re-exports the SDK testing fixtures so existing tests keep working, and adds
`graph_with_papers` for the papers-plugin tests.
"""

import pytest

from ansa_core import Graph
from ansa_core.repository import SQLiteRepository
from ansa_plugin_sdk.testing import client, graph, graph_with_plugin  # noqa: F401


@pytest.fixture
def graph_with_papers(tmp_path) -> Graph:
    """Graph with the papers plugin's schemas registered (no entry-point discovery)."""
    from ansa_papers import plugin as papers_plugin

    g = Graph(
        SQLiteRepository("sqlite:///:memory:"),
        storage_root=tmp_path / "storage",
    )
    g.plugins.register_module(papers_plugin, name="papers")
    g.plugins.call_register_schemas(g.types)
    return g
