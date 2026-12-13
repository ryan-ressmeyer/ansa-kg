"""CLI tests using Click's CliRunner against an in-memory DB.

The CLI's in-process fallback opens its own Graph from `--db`, so we point
it at a shared file-backed SQLite DB per test.
"""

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
    assert r.exit_code == 0, f"exit={r.exit_code} stderr={r.stderr if hasattr(r, 'stderr') else ''} stdout={r.output}"
    return r


def test_node_lifecycle(runner, db_url):
    r = _run(runner, "node", "add", "--db", db_url, "--type", "note", "--props", '{"title":"x"}')
    n = json.loads(r.output)
    nid = n["id"]
    assert n["properties"]["title"] == "x"

    r = _run(runner, "node", "get", "--db", db_url, nid)
    assert json.loads(r.output)["id"] == nid

    r = _run(runner, "node", "list", "--db", db_url, "--type", "note")
    assert len(json.loads(r.output)) == 1

    r = _run(runner, "node", "rm", "--db", db_url, nid)
    assert json.loads(r.output) == {"deleted": True}


def test_node_list_is_lean_by_default(runner, db_url):
    props = '{"title":"P","_raw":{"crossref":{"big":"x"}},"embedding":[1,2,3],"text":{"kind":"file_ref"}}'
    _run(runner, "node", "add", "--db", db_url, "--type", "paper", "--props", props)

    # Default: heavy fields stripped.
    r = _run(runner, "node", "list", "--db", db_url, "--type", "paper")
    lean = json.loads(r.output)[0]["properties"]
    assert lean["title"] == "P"
    assert "_raw" not in lean and "embedding" not in lean and "text" not in lean

    # --full restores them.
    r = _run(runner, "node", "list", "--db", db_url, "--type", "paper", "--full")
    full = json.loads(r.output)[0]["properties"]
    assert "_raw" in full and "embedding" in full and "text" in full

    # --fields projects to the named property keys only.
    r = _run(runner, "node", "list", "--db", db_url, "--type", "paper", "--fields", "title,embedding")
    proj = json.loads(r.output)[0]["properties"]
    assert set(proj) == {"title", "embedding"}


HEAVY_PROPS_JSON = (
    '{"title":"P","_raw":{"crossref":{"big":"x"}},'
    '"embedding":[1,2,3],"text":{"kind":"file_ref"}}'
)


def test_query_run_is_lean_by_default(runner, db_url):
    _run(runner, "node", "add", "--db", db_url, "--type", "paper",
         "--props", HEAVY_PROPS_JSON)

    r = _run(runner, "query", "run", "--db", db_url, "--inline", "type: paper")
    lean = json.loads(r.output)[0]["properties"]
    assert lean["title"] == "P"
    assert "_raw" not in lean and "embedding" not in lean and "text" not in lean

    r = _run(runner, "query", "run", "--db", db_url, "--inline", "type: paper",
             "--full")
    full = json.loads(r.output)[0]["properties"]
    assert "_raw" in full and "embedding" in full and "text" in full

    r = _run(runner, "query", "run", "--db", db_url, "--inline", "type: paper",
             "--fields", "title,embedding")
    assert set(json.loads(r.output)[0]["properties"]) == {"title", "embedding"}


def test_neighbors_is_lean_by_default(runner, db_url):
    a = json.loads(_run(
        runner, "node", "add", "--db", db_url, "--type", "note",
        "--props", '{"title":"anchor"}',
    ).output)
    b = json.loads(_run(
        runner, "node", "add", "--db", db_url, "--type", "paper",
        "--props", HEAVY_PROPS_JSON,
    ).output)
    _run(runner, "edge", "add", "--db", db_url,
         "--source", a["id"], "--target", b["id"], "--type", "rel")

    r = _run(runner, "neighbors", a["id"], "--db", db_url)
    lean = json.loads(r.output)[0]["node"]["properties"]
    assert lean["title"] == "P"
    assert "_raw" not in lean and "embedding" not in lean and "text" not in lean

    r = _run(runner, "neighbors", a["id"], "--db", db_url, "--full")
    assert "embedding" in json.loads(r.output)[0]["node"]["properties"]


def test_storage_gc_dry_run_smoke(runner, db_url):
    r = _run(runner, "storage", "gc", "--db", db_url)
    out = json.loads(r.output)
    assert out["dry_run"] is True
    assert out["orphans"] == []
    assert out["pruned"] == 0


def test_edge_and_neighbors(runner, db_url):
    r = _run(runner, "node", "add", "--db", db_url, "--type", "widget")
    a = json.loads(r.output)["id"]
    r = _run(runner, "node", "add", "--db", db_url, "--type", "widget")
    b = json.loads(r.output)["id"]

    r = _run(runner, "edge", "add", "--db", db_url,
             "--source", a, "--target", b, "--type", "links_to")
    eid = json.loads(r.output)["id"]

    r = _run(runner, "neighbors", "--db", db_url, "--direction", "out", a)
    nb = json.loads(r.output)
    assert len(nb) == 1
    assert nb[0]["node"]["id"] == b

    r = _run(runner, "edge", "rm", "--db", db_url, eid)
    assert json.loads(r.output) == {"deleted": True}


def test_query(runner, db_url):
    _run(runner, "node", "add", "--db", db_url, "--type", "thing", "--props", '{"year":2021}')
    _run(runner, "node", "add", "--db", db_url, "--type", "thing", "--props", '{"year":2019}')

    r = _run(runner, "query", "run", "--db", db_url,
             "--inline", "type: thing\nwhere:\n  year: {ge: 2020}\n")
    rows = json.loads(r.output)
    assert len(rows) == 1
    assert rows[0]["properties"]["year"] == 2021


def test_get_404_exit_code(runner, db_url):
    r = runner.invoke(cli, ["node", "get", "--db", db_url,
                            "00000000-0000-0000-0000-000000000000"],
                      catch_exceptions=False)
    assert r.exit_code == 2


def test_serve_help(runner):
    r = runner.invoke(cli, ["serve", "--help"], catch_exceptions=False)
    assert r.exit_code == 0
    assert "--socket" in r.output
    assert "--host" in r.output


def test_paper_set_doi_cli_updates_without_fetch(runner, db_url):
    r = _run(
        runner,
        "node", "add", "--db", db_url,
        "--type", "paper",
        "--props", '{"title":"Saccadic Suppression","doi":"10.2307/j.ctvwh8dr6.50"}',
    )
    paper_id = json.loads(r.output)["id"]

    r = _run(
        runner,
        "paper", "set-doi", "--db", db_url,
        "--no-fetch",
        paper_id,
        "https://doi.org/10.1037/H0037368",
    )

    body = json.loads(r.output)
    assert body["status"] == "updated"
    assert body["old_doi"] == "10.2307/j.ctvwh8dr6.50"
    assert body["new_doi"] == "10.1037/h0037368"

    r = _run(runner, "node", "get", "--db", db_url, paper_id)
    updated = json.loads(r.output)
    assert updated["properties"]["doi"] == "10.1037/h0037368"
    assert updated["properties"]["metadata_source"] == "doi-override"


def test_paper_edit_cli_updates_scalars_and_authors(runner, db_url):
    r = _run(
        runner,
        "node", "add", "--db", db_url,
        "--type", "paper",
        "--props", '{"title":"Old","year":2010,"journal":"J Old"}',
    )
    paper_id = json.loads(r.output)["id"]

    r = _run(
        runner,
        "paper", "edit", "--db", db_url,
        "--title", "New Title",
        "--year", "2022",
        "--author", "Ada Lovelace",
        "--author", "Alan Turing",
        paper_id,
    )
    body = json.loads(r.output)
    assert body["properties"]["title"] == "New Title"
    assert body["properties"]["year"] == 2022
    assert body["properties"]["journal"] == "J Old"

    # authored_by edges were built in order.
    r = _run(runner, "neighbors", "--db", db_url, "--direction", "out", paper_id)
    nb = json.loads(r.output)
    authors = [
        n["node"]["properties"]["name"]
        for n in nb
        if n["edge"]["type"] == "authored_by"
    ]
    assert set(authors) == {"Ada Lovelace", "Alan Turing"}


def test_paper_edit_cli_requires_a_field(runner, db_url):
    r = _run(
        runner,
        "node", "add", "--db", db_url, "--type", "paper",
        "--props", '{"title":"Old"}',
    )
    paper_id = json.loads(r.output)["id"]

    r = runner.invoke(
        cli, ["paper", "edit", "--db", db_url, paper_id],
        catch_exceptions=False,
    )
    assert r.exit_code != 0


def test_node_props_accepts_file_and_stdin(runner, db_url, tmp_path, monkeypatch):
    """--props takes JSON/YAML text, '@FILE', or '-' — real property blobs are
    big enough to hit argv limits."""
    blob = tmp_path / "props.json"
    blob.write_text('{"title":"From File"}')
    r = _run(runner, "node", "add", "--db", db_url, "--type", "paper",
             "--props", f"@{blob}")
    node = json.loads(r.output)
    assert node["properties"]["title"] == "From File"

    r = _run(runner, "node", "update", node["id"], "--db", db_url,
             "--props", f"@{blob}")
    assert json.loads(r.output)["properties"]["title"] == "From File"


def test_node_props_rejects_non_mapping(runner, db_url):
    r = runner.invoke(
        cli, ["node", "add", "--db", db_url, "--type", "paper",
              "--props", "just a string"],
    )
    assert r.exit_code != 0


def test_no_backend_is_an_error_not_a_fresh_empty_db(runner, tmp_path, monkeypatch):
    """Silently creating ./graph.db made `search` print [] and exit 0, which
    an agent reads as "no matching papers"."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ANSA_DB_URL", raising=False)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "runtime"))

    r = runner.invoke(cli, ["search", "visual cortex"])
    assert r.exit_code == 1
    assert "ansa connect add" in json.loads(r.stderr)["error"]
    assert not (tmp_path / "graph.db").exists()



def test_node_get_is_lean_by_default(runner, db_url):
    props = '{"title":"P","_raw":{"big":"x"},"embedding":[1,2,3]}'
    nid = json.loads(_run(runner, "node", "add", "--db", db_url, "--type", "paper",
                          "--props", props).output)["id"]

    lean = json.loads(_run(runner, "node", "get", "--db", db_url, nid).output)
    assert lean["properties"] == {"title": "P"}

    full = json.loads(_run(runner, "node", "get", "--db", db_url, "--full", nid).output)
    assert full["properties"]["embedding"] == [1, 2, 3]


def test_errors_are_structured_json_with_status(runner, db_url):
    """Validation details used to arrive as a Python repr inside a string."""
    r = runner.invoke(cli, ["node", "get", "--db", db_url, "not-a-uuid"])
    assert r.exit_code == 1
    err = json.loads(r.stderr)
    assert err["status"] == 422
    assert err["error"][0]["type"] == "uuid_parsing"


def test_output_keeps_non_ascii_readable(runner, db_url):
    """`\\u2014`-style escapes cost tokens and make scratchpads unreadable."""
    r = _run(runner, "node", "add", "--db", db_url, "--type", "note",
             "--props", '{"title": "Talluri — V1"}')
    assert "Talluri — V1" in r.output


def test_output_is_pretty_on_a_terminal(monkeypatch):
    import io
    import sys

    from ansa_cli.main import emit

    class Tty(io.StringIO):
        def isatty(self):
            return True

    out = Tty()
    monkeypatch.setattr(sys, "stdout", out)
    emit({"a": 1})
    assert out.getvalue() == '{\n  "a": 1\n}\n'
