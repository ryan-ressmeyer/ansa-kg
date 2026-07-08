"""`ansa connect` CLI flow + remotes.yaml shape.

XDG_CONFIG_HOME is overridden per-test so we never touch the user's real config.
"""

from __future__ import annotations

import json

import pytest
import yaml
from click.testing import CliRunner

from ansa_cli.main import cli


@pytest.fixture(autouse=True)
def _xdg(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("ANSA_REMOTE", raising=False)
    monkeypatch.delenv("ANSA_SOCKET", raising=False)
    yield tmp_path


@pytest.fixture
def runner():
    return CliRunner()


def _ok(r):
    assert r.exit_code == 0, r.output
    return r


def test_add_lists_remotes(runner, _xdg):
    _ok(runner.invoke(cli, ["connect", "add", "myserver", "http://myserver:7327"]))
    r = _ok(runner.invoke(cli, ["connect", "--list"]))
    data = json.loads(r.output)
    assert data["default"] == "myserver"  # first add auto-defaults
    assert data["remotes"]["myserver"] == {"url": "http://myserver:7327"}


def test_add_use_sets_default(runner, _xdg):
    _ok(runner.invoke(cli, ["connect", "add", "a", "http://a"]))
    _ok(runner.invoke(cli, ["connect", "add", "b", "http://b"]))
    # a is still default (b did not pass --use)
    data = json.loads(_ok(runner.invoke(cli, ["connect", "--list"])).output)
    assert data["default"] == "a"
    _ok(runner.invoke(cli, ["connect", "add", "b", "http://b", "--use"]))
    data = json.loads(_ok(runner.invoke(cli, ["connect", "--list"])).output)
    assert data["default"] == "b"


def test_use_flag_alone(runner, _xdg):
    _ok(runner.invoke(cli, ["connect", "add", "a", "http://a"]))
    _ok(runner.invoke(cli, ["connect", "add", "b", "http://b"]))
    _ok(runner.invoke(cli, ["connect", "--use", "b"]))
    data = json.loads(_ok(runner.invoke(cli, ["connect", "--list"])).output)
    assert data["default"] == "b"


def test_remove(runner, _xdg):
    _ok(runner.invoke(cli, ["connect", "add", "a", "http://a"]))
    _ok(runner.invoke(cli, ["connect", "add", "b", "http://b"]))
    _ok(runner.invoke(cli, ["connect", "remove", "a"]))
    data = json.loads(_ok(runner.invoke(cli, ["connect", "--list"])).output)
    assert "a" not in data["remotes"]
    assert data["default"] == "b"


def test_clear(runner, _xdg):
    _ok(runner.invoke(cli, ["connect", "add", "a", "http://a"]))
    _ok(runner.invoke(cli, ["connect", "--clear"]))
    data = json.loads(_ok(runner.invoke(cli, ["connect", "--list"])).output)
    assert data == {"default": None, "remotes": {}}


def test_remotes_file_shape(runner, _xdg, tmp_path):
    _ok(runner.invoke(cli, ["connect", "add", "myserver", "http://myserver:7327", "--use"]))
    path = tmp_path / "ansa" / "remotes.yaml"
    assert path.exists()
    data = yaml.safe_load(path.read_text())
    assert data == {"default": "myserver", "remotes": {"myserver": {"url": "http://myserver:7327"}}}


def test_unknown_remote_is_friendly_error(runner, _xdg):
    r = runner.invoke(cli, ["--remote", "ghost", "node", "list"])
    # `fail()` exits 1, prints JSON error
    assert r.exit_code == 1
    assert "ghost" in r.output
