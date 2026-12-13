"""Test fixtures.

Re-exports the SDK testing fixtures so existing tests keep working, and adds
`graph_with_papers` for the papers-plugin tests.
"""

import click
import pytest

from ansa_core import Graph
from ansa_core.repository import SQLiteRepository
from ansa_plugin_sdk.testing import client, graph, graph_with_plugin  # noqa: F401


@pytest.fixture(autouse=True)
def _restore_cli_command_tree():
    """Undo any mutation of the module-global `ansa` CLI command tree.

    `_AnsaGroup._install_commands` installs a remote's command tree onto
    the *shared* `cli` group (and reuses existing static groups), so a test
    that reaches a live remote — e.g. `connect` flows when a real daemon is
    on the tailnet — overwrites static subcommands like `note add` for the
    rest of the process. Snapshot the tree before each test and restore it
    after so this can't leak between tests.
    """
    from ansa_cli.main import _install_plugin_commands, cli

    # Plugins install lazily on first parse; do it now so every test starts
    # from (and is restored to) the full static tree.
    _install_plugin_commands()

    def snapshot(group: click.Group) -> dict:
        snap: dict = {}
        for name, cmd in group.commands.items():
            child = snapshot(cmd) if isinstance(cmd, click.Group) else None
            snap[name] = (cmd, child)
        return snap

    def restore(group: click.Group, snap: dict) -> None:
        group.commands = {name: cmd for name, (cmd, _child) in snap.items()}
        for _name, (cmd, child) in snap.items():
            if child is not None:
                restore(cmd, child)

    saved_tree = snapshot(cli)
    try:
        yield
    finally:
        restore(cli, saved_tree)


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
