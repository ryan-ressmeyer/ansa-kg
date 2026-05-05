"""Pytest fixtures and helpers for plugin authors.

Use these in your plugin's `conftest.py` or test modules:

    from ansa_plugin_sdk.testing import graph, client, graph_with_plugin

The fixtures build an in-memory `Graph` (no entry-point discovery), let you
register your plugin module against it, and hand you a sync `Client` that
exercises the same HTTP surface the daemon serves.
"""

from __future__ import annotations

from types import ModuleType
from typing import Callable

import pytest

from ansa_core import Graph
from ansa_core.repository import SQLiteRepository


@pytest.fixture
def graph(tmp_path) -> Graph:
    """Fresh in-memory graph with no plugin discovery; tmp storage root."""
    return Graph(
        SQLiteRepository("sqlite:///:memory:", use_migrations=False),
        storage_root=tmp_path / "storage",
    )


@pytest.fixture
def graph_with_plugin(tmp_path) -> Callable[[ModuleType], Graph]:
    """Factory: register a plugin module against a fresh graph.

    Usage:

        def test_my_plugin(graph_with_plugin):
            from my_plugin import plugin as mod
            g = graph_with_plugin(mod)
            ...
    """

    def _factory(module: ModuleType, *, name: str | None = None) -> Graph:
        g = Graph(
            SQLiteRepository("sqlite:///:memory:", use_migrations=False),
            storage_root=tmp_path / "storage",
        )
        g.plugins.register_module(module, name=name)
        g.plugins.call_register_schemas(g.types)
        return g

    return _factory


@pytest.fixture
def client(graph):
    """In-process Client wired to the `graph` fixture."""
    from ansa_cli.client import Client

    c = Client.in_process(graph)
    try:
        yield c
    finally:
        c.close()


def make_client(graph: Graph):
    """Non-fixture helper for tests that build their own graph."""
    from ansa_cli.client import Client

    return Client.in_process(graph)
