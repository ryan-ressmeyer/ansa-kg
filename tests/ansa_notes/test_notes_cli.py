"""CLI tests for non-interactive note body input (#9)."""

from __future__ import annotations

import json

import pytest
from click.testing import CliRunner

from ansa_cli.main import cli


@pytest.fixture
def db_url(tmp_path):
    return f"sqlite:///{tmp_path / 'graph.db'}"


@pytest.fixture
def runner():
    return CliRunner()


def _run(runner, *args, **kwargs):
    r = runner.invoke(cli, list(args), catch_exceptions=False, **kwargs)
    assert r.exit_code == 0, f"exit={r.exit_code} output={r.output}"
    return r


def _add_note(runner, db_url, *extra, **kwargs):
    r = _run(runner, "note", "add", "--db", db_url, "--title", "T", *extra, **kwargs)
    return json.loads(r.output)


def _body(runner, db_url, note_id):
    r = _run(runner, "note", "show", "--db", db_url, note_id)
    return json.loads(r.output)["body"]


def test_note_add_body_literal(runner, db_url):
    note = _add_note(runner, db_url, "--body", "inline body")
    assert _body(runner, db_url, note["id"]) == "inline body"


def test_note_add_body_stdin(runner, db_url):
    note = _add_note(runner, db_url, "--body", "-", input="from stdin\n")
    assert _body(runner, db_url, note["id"]) == "from stdin\n"


def test_note_add_body_file(runner, db_url, tmp_path):
    f = tmp_path / "body.md"
    f.write_text("# from file\n")
    note = _add_note(runner, db_url, "--body-file", str(f))
    assert _body(runner, db_url, note["id"]) == "# from file\n"


def test_note_add_body_file_dash_is_stdin(runner, db_url):
    note = _add_note(runner, db_url, "--body-file", "-", input="dash stdin")
    assert _body(runner, db_url, note["id"]) == "dash stdin"


def test_note_set_body_overwrites(runner, db_url, tmp_path):
    note = _add_note(runner, db_url, "--body", "original")
    nid = note["id"]
    f = tmp_path / "new.md"
    f.write_text("replaced body\n")
    _run(runner, "note", "set-body", "--db", db_url, nid, "--body-file", str(f))
    assert _body(runner, db_url, nid) == "replaced body\n"


def test_note_set_body_from_stdin(runner, db_url):
    note = _add_note(runner, db_url, "--body", "original")
    nid = note["id"]
    _run(runner, "note", "set-body", "--db", db_url, nid, "--body", "-", input="piped")
    assert _body(runner, db_url, nid) == "piped"


def test_note_add_rejects_both_body_and_file(runner, db_url, tmp_path):
    f = tmp_path / "b.md"
    f.write_text("x")
    r = runner.invoke(
        cli, ["note", "add", "--db", db_url, "--title", "T", "--body", "a", "--body-file", str(f)],
        catch_exceptions=False,
    )
    assert r.exit_code != 0
