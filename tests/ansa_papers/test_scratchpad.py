"""Stage A2: per-paper scratchpad — lazy create, PUT roundtrip, CLI."""

from __future__ import annotations

import click
from click.testing import CliRunner

from ansa_plugin_sdk.testing import make_client


def _seed_paper(c, *, citekey: str, title: str) -> dict:
    return c.add_node(
        type="paper",
        properties={"title": title, "citekey": citekey},
        provenance="test",
    )


def test_scratchpad_lazy_create_on_first_get(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(c, citekey="smith2020on", title="On Vision")

    # Before GET: file doesn't exist, no scratchpad_path on node.
    assert c.head_file("papers", "scratchpads", "smith2020on.md") is None
    assert "scratchpad_path" not in (c.get_node(p["id"])["properties"] or {})

    result = c.get_scratchpad(p["id"])
    assert result["path"] == "papers/scratchpads/smith2020on.md"
    assert result["body"] == "# smith2020on — On Vision\n\n"
    assert isinstance(result["mtime"], float)

    # File exists and node tracks it.
    raw = c.get_file("papers", "scratchpads", "smith2020on.md")
    assert raw == b"# smith2020on \xe2\x80\x94 On Vision\n\n"
    refreshed = c.get_node(p["id"])
    assert refreshed["properties"]["scratchpad_path"] == "papers/scratchpads/smith2020on.md"


def test_scratchpad_second_get_does_not_recreate(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(c, citekey="smith2020on", title="On Vision")
    c.get_scratchpad(p["id"])
    # User edit.
    c.put_scratchpad(p["id"], "# my notes\n")
    result = c.get_scratchpad(p["id"])
    assert result["body"] == "# my notes\n"


def test_scratchpad_put_overwrites(graph_with_papers):
    c = make_client(graph_with_papers)
    p = _seed_paper(c, citekey="smith2020on", title="On Vision")
    out = c.put_scratchpad(p["id"], "first\n")
    assert out["path"] == "papers/scratchpads/smith2020on.md"
    assert c.get_scratchpad(p["id"])["body"] == "first\n"

    c.put_scratchpad(p["id"], "second\n")
    assert c.get_scratchpad(p["id"])["body"] == "second\n"

    # scratchpad_path stamped.
    refreshed = c.get_node(p["id"])
    assert refreshed["properties"]["scratchpad_path"] == "papers/scratchpads/smith2020on.md"


def test_scratchpad_get_404_for_unknown_paper(graph_with_papers):
    c = make_client(graph_with_papers)
    from uuid import uuid4
    from ansa_cli.client import ClientError

    try:
        c.get_scratchpad(str(uuid4()))
    except ClientError as e:
        assert e.status == 404
    else:
        raise AssertionError("expected 404")


# ---- CLI ---------------------------------------------------------------


def test_cli_scratchpad_print(graph_with_papers, monkeypatch):
    """`ansa paper scratchpad <id>` prints the body via in-process client."""
    # Force the CLI's resolve_client into in-process mode on our graph.
    from ansa_cli import client as client_mod

    def _fake_resolve(*, socket, db_url, remote):
        from contextlib import contextmanager

        @contextmanager
        def _cm():
            cl = client_mod.Client.in_process(graph_with_papers)
            try:
                yield cl
            finally:
                cl.close()

        return _cm()

    monkeypatch.setattr(
        "ansa_cli.main.resolve_client", _fake_resolve,
    )
    monkeypatch.setenv("ANSA_REMOTE", "")
    monkeypatch.delenv("ANSA_REMOTE", raising=False)

    c = make_client(graph_with_papers)
    p = _seed_paper(c, citekey="smith2020on", title="On Vision")
    # Pre-create with known body.
    c.put_scratchpad(p["id"], "hello body\n")

    from ansa_papers.cli import paper as paper_group

    runner = CliRunner()
    result = runner.invoke(paper_group, ["scratchpad", p["id"]], obj={"remote": None})
    assert result.exit_code == 0, result.output
    assert result.output == "hello body\n"


def test_cli_scratchpad_edit_puts_new_body(graph_with_papers, monkeypatch):
    from ansa_cli import client as client_mod

    def _fake_resolve(*, socket, db_url, remote):
        from contextlib import contextmanager

        @contextmanager
        def _cm():
            cl = client_mod.Client.in_process(graph_with_papers)
            try:
                yield cl
            finally:
                cl.close()

        return _cm()

    monkeypatch.setattr("ansa_cli.main.resolve_client", _fake_resolve)

    c = make_client(graph_with_papers)
    p = _seed_paper(c, citekey="smith2020on", title="On Vision")
    c.put_scratchpad(p["id"], "before\n")

    monkeypatch.setattr(
        "ansa_papers.cli.click.edit",
        lambda text, require_save: "after\n",
    )

    from ansa_papers.cli import paper as paper_group

    runner = CliRunner()
    result = runner.invoke(paper_group, ["scratchpad", p["id"], "--edit"], obj={"remote": None})
    assert result.exit_code == 0, result.output

    assert c.get_scratchpad(p["id"])["body"] == "after\n"


def test_cli_scratchpad_edit_unchanged_no_put(graph_with_papers, monkeypatch):
    from ansa_cli import client as client_mod

    def _fake_resolve(*, socket, db_url, remote):
        from contextlib import contextmanager

        @contextmanager
        def _cm():
            cl = client_mod.Client.in_process(graph_with_papers)
            try:
                yield cl
            finally:
                cl.close()

        return _cm()

    monkeypatch.setattr("ansa_cli.main.resolve_client", _fake_resolve)

    c = make_client(graph_with_papers)
    p = _seed_paper(c, citekey="smith2020on", title="On Vision")
    c.put_scratchpad(p["id"], "original\n")

    monkeypatch.setattr(
        "ansa_papers.cli.click.edit",
        lambda text, require_save: None,
    )

    from ansa_papers.cli import paper as paper_group

    runner = CliRunner()
    result = runner.invoke(paper_group, ["scratchpad", p["id"], "--edit"], obj={"remote": None})
    assert result.exit_code == 0
    assert c.get_scratchpad(p["id"])["body"] == "original\n"


def _patch_resolve(graph, monkeypatch):
    from contextlib import contextmanager

    from ansa_cli import client as client_mod

    def _fake_resolve(*, socket, db_url, remote):
        @contextmanager
        def _cm():
            cl = client_mod.Client.in_process(graph)
            try:
                yield cl
            finally:
                cl.close()

        return _cm()

    monkeypatch.setattr("ansa_cli.main.resolve_client", _fake_resolve)


def test_cli_scratchpad_set_file_puts_file_contents(graph_with_papers, monkeypatch, tmp_path):
    _patch_resolve(graph_with_papers, monkeypatch)

    c = make_client(graph_with_papers)
    p = _seed_paper(c, citekey="smith2020on", title="On Vision")
    c.put_scratchpad(p["id"], "before\n")

    body_file = tmp_path / "body.md"
    body_file.write_text("# from file\n\nnew body\n")

    from ansa_papers.cli import paper as paper_group

    runner = CliRunner()
    result = runner.invoke(
        paper_group,
        ["scratchpad", p["id"], "--set-file", str(body_file)],
        obj={"remote": None},
    )
    assert result.exit_code == 0, result.output
    assert c.get_scratchpad(p["id"])["body"] == "# from file\n\nnew body\n"


def test_cli_scratchpad_set_file_dash_reads_stdin(graph_with_papers, monkeypatch):
    _patch_resolve(graph_with_papers, monkeypatch)

    c = make_client(graph_with_papers)
    p = _seed_paper(c, citekey="smith2020on", title="On Vision")
    c.put_scratchpad(p["id"], "before\n")

    from ansa_papers.cli import paper as paper_group

    runner = CliRunner()
    result = runner.invoke(
        paper_group,
        ["scratchpad", p["id"], "--set-file", "-"],
        obj={"remote": None},
        input="# from stdin\n",
    )
    assert result.exit_code == 0, result.output
    assert c.get_scratchpad(p["id"])["body"] == "# from stdin\n"


def test_cli_scratchpad_set_file_and_edit_mutually_exclusive(graph_with_papers, monkeypatch, tmp_path):
    _patch_resolve(graph_with_papers, monkeypatch)

    c = make_client(graph_with_papers)
    p = _seed_paper(c, citekey="smith2020on", title="On Vision")
    c.put_scratchpad(p["id"], "original\n")

    body_file = tmp_path / "body.md"
    body_file.write_text("should not be written\n")

    from ansa_papers.cli import paper as paper_group

    runner = CliRunner()
    result = runner.invoke(
        paper_group,
        ["scratchpad", p["id"], "--edit", "--set-file", str(body_file)],
        obj={"remote": None},
    )
    assert result.exit_code != 0
    assert c.get_scratchpad(p["id"])["body"] == "original\n"


def test_set_scratchpad_route_accepts_put(graph_with_papers):
    """The remote `paper set-scratchpad` spec dispatches PUT to this route."""
    from ansa_plugin_sdk.testing import make_client

    c = make_client(graph_with_papers)
    p = c.add_node(type="paper", properties={
        "title": "X", "citekey": "x2024set",
    }, provenance="test")
    c.put_scratchpad(p["id"], "# QLMRI\n\nbody\n")
    assert c.get_scratchpad(p["id"])["body"] == "# QLMRI\n\nbody\n"
    c.close()
