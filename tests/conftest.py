"""Test fixtures.

Re-exports the SDK testing fixtures so existing tests keep working, and adds
`graph_with_papers` for the papers-plugin tests.
"""

import pytest

from ansa_core import Graph
from ansa_core.repository import SQLiteRepository
from ansa_plugin_sdk.testing import client, graph, graph_with_plugin  # noqa: F401


@pytest.fixture(autouse=True)
def _isolate_user_config(monkeypatch, tmp_path_factory):
    """Tests must not pick up the developer's `~/.config/ansa/remotes.yaml`
    or any `ANSA_*` env vars from the shell — otherwise CLI tests route to
    whatever remote is set as default, leaking state between runs.
    """
    fake_home = tmp_path_factory.mktemp("home")
    monkeypatch.delenv("ANSA_REMOTE", raising=False)
    monkeypatch.delenv("ANSA_SOCKET", raising=False)
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(fake_home / ".config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(fake_home / ".cache"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(fake_home / "runtime"))
    (fake_home / "runtime").mkdir()


@pytest.fixture(autouse=True)
def _disable_auto_enrich(monkeypatch):
    """Tests should opt in to auto-OCR / auto-embed explicitly.

    Without this, every importer test would attempt an Ollama call (slow
    when the daemon is absent) and an ocrmypdf subprocess (noise when the
    binary isn't installed).
    """
    monkeypatch.setenv("ANSA_AUTO_OCR", "0")
    monkeypatch.setenv("ANSA_AUTO_EMBED", "0")
    monkeypatch.setenv("ANSA_AUTO_OCR_FOR_METADATA", "0")
    monkeypatch.setenv("ANSA_AUTO_CITES", "0")
    monkeypatch.setenv("ANSA_PDF_FETCH", "0")


@pytest.fixture
def graph_with_papers(tmp_path) -> Graph:
    """Graph with the papers plugin's schemas registered (no entry-point discovery)."""
    from ansa_papers import plugin as papers_plugin

    g = Graph(
        SQLiteRepository("sqlite:///:memory:", use_migrations=False),
        storage_root=tmp_path / "storage",
    )
    g.plugins.register_module(papers_plugin, name="papers")
    g.plugins.call_register_schemas(g.types)
    return g
