"""resolve_client precedence: remote > socket > XDG socket > in-process.

We assert against the chosen backend's class — that's the cheapest, most
explicit signal of which branch fired.
"""

from __future__ import annotations

import pytest
import yaml

from ansa_cli.client import _AsgiBackend, _HttpBackend, _UdsBackend, resolve_client


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, tmp_path):
    monkeypatch.delenv("ANSA_REMOTE", raising=False)
    monkeypatch.delenv("ANSA_SOCKET", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "runtime"))
    (tmp_path / "runtime").mkdir()
    yield


@pytest.fixture
def db_url(tmp_path):
    return f"sqlite:///{tmp_path / 'graph.db'}"


def _write_remotes(tmp_path, data):
    cfg = tmp_path / "config" / "ansa"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "remotes.yaml").write_text(yaml.safe_dump(data))


def test_remote_arg_wins(monkeypatch, tmp_path, db_url):
    monkeypatch.setenv("ANSA_REMOTE", "ignored")
    monkeypatch.setenv("ANSA_SOCKET", "/should/not/be/used")
    _write_remotes(tmp_path, {
        "default": "ignored",
        "remotes": {
            "explicit": {"url": "http://explicit"},
            "ignored": {"url": "http://ignored"},
        },
    })
    with resolve_client(db_url=db_url, remote="explicit") as c:
        assert isinstance(c._backend, _HttpBackend)


def test_ansa_remote_env(monkeypatch, tmp_path, db_url):
    monkeypatch.setenv("ANSA_REMOTE", "myserver")
    _write_remotes(tmp_path, {
        "default": None,
        "remotes": {"myserver": {"url": "http://myserver:7327"}},
    })
    with resolve_client(db_url=db_url) as c:
        assert isinstance(c._backend, _HttpBackend)


def test_config_default_remote(tmp_path, db_url):
    _write_remotes(tmp_path, {
        "default": "myserver",
        "remotes": {"myserver": {"url": "http://myserver:7327"}},
    })
    with resolve_client(db_url=db_url) as c:
        assert isinstance(c._backend, _HttpBackend)


def test_socket_arg_when_no_remote(tmp_path, db_url):
    sock = tmp_path / "fake.sock"
    sock.write_text("")
    with resolve_client(socket=str(sock), db_url=db_url) as c:
        assert isinstance(c._backend, _UdsBackend)


def test_ansa_socket_env(monkeypatch, tmp_path, db_url):
    sock = tmp_path / "fake.sock"
    sock.write_text("")
    monkeypatch.setenv("ANSA_SOCKET", str(sock))
    with resolve_client(db_url=db_url) as c:
        assert isinstance(c._backend, _UdsBackend)


def test_xdg_runtime_socket(monkeypatch, tmp_path, db_url):
    runtime = tmp_path / "runtime" / "ansa"
    runtime.mkdir()
    (runtime / "ansa.sock").write_text("")
    with resolve_client(db_url=db_url) as c:
        assert isinstance(c._backend, _UdsBackend)


def test_in_process_fallback(db_url):
    with resolve_client(db_url=db_url) as c:
        assert isinstance(c._backend, _AsgiBackend)


def test_unknown_remote_raises(db_url):
    from ansa_cli.remotes import UnknownRemoteError
    with pytest.raises(UnknownRemoteError):
        with resolve_client(db_url=db_url, remote="nope"):
            pass


def test_in_process_uses_an_existing_graph_db_in_cwd(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "graph.db").touch()
    with resolve_client(db_url=None) as c:
        assert isinstance(c._backend, _AsgiBackend)
