"""Exercise the public Click tree and API together, without a live daemon."""

import json
from contextlib import nullcontext
from types import ModuleType

import httpx
import pytest
from ansa_cli import client as cli_client
from ansa_cli import dynamic, main, remotes
from ansa_plugin_sdk import CommandSpec, Route, hookimpl
from ansa_plugin_sdk.testing import make_client
from click.testing import CliRunner


@pytest.fixture(params=["local", "remote"])
def invoke(request, graph, monkeypatch):
    graph.plugins.discover()
    graph.plugins.call_register_schemas(graph.types)
    with make_client(graph) as client:
        requests = []
        if request.param == "remote":

            def send(req):
                requests.append((req.method, req.url.path))
                response = client._backend.request(
                    req.method,
                    req.url.raw_path.decode(),
                    headers=req.headers,
                    content=req.read(),
                )
                return httpx.Response(
                    response.status_code,
                    headers=response.headers,
                    content=response.content,
                )

            mock_transport = httpx.MockTransport(send)
            backend = cli_client._HttpBackend
            monkeypatch.setattr(
                cli_client,
                "_HttpBackend",
                lambda url, *, transport=None, **kw: backend(
                    url,
                    transport=transport or mock_transport,
                    **kw,
                ),
            )
            remotes.add_remote("test", "http://test", use=True)
        else:
            monkeypatch.setattr(main, "resolve_client", lambda **_: nullcontext(client))

        def run(*args, stdin=None, status=0):
            result = CliRunner().invoke(
                main.cli, args, input=stdin, catch_exceptions=False
            )
            assert result.exit_code == status, result.output
            return result

        yield run, client, requests


def _paper(client, key):
    return client.add_node(type="paper", properties={"title": key, "citekey": key})


def test_version_token_can_be_leaf_input(invoke):
    run, client, _ = invoke
    note = json.loads(run("node", "add", "--type", "--version").stdout)
    assert client.get_node(note["id"])["type"] == "--version"


def test_paper_get_and_collection_preview(invoke):
    run, client, _ = invoke
    paper = client.add_node(type="paper", properties={"title": "Title", "citekey": "key", "_raw": {"a": 1}})
    uid = paper["id"]
    expected = {"id": uid, "type": "paper", "title": "Title"}
    batch = run("paper", "get", uid, "key", "--fields", "title", "--brief")
    assert json.loads(batch.stdout) == [expected, expected]
    coll = client.add_node(type="collection", properties={"name": "Test"})["id"]
    edge = client.add_edge(source=uid, target=coll, type="in_collection")
    normal = json.loads(run("collection", "show", coll).stdout)
    assert "_raw" not in normal["member_preview"][0]["properties"]
    assert json.loads(run("collection", "show", coll, "--full").stdout)["member_preview"][0]["properties"]["_raw"]
    for command in ("show", "members"):
        out = json.loads(run("collection", command, coll, "--fields", "title", "--brief").stdout)
        members = out["member_preview"] if command == "show" else out
        assert members == [dict(expected, edge_id=edge["id"], edge_properties={})]
    pair, = json.loads(run("neighbors", coll, "--fields", "title", "--brief").stdout)
    assert pair["node"] == expected and pair["edge"]["id"] == edge["id"]


def test_note_body_stdin(invoke):
    run, client, _ = invoke
    note = json.loads(
        run("note", "add", "--title", "T", "--body", "-", stdin="new body\n").stdout
    )
    assert client.get_note(note["id"])["body"] == "new body\n"
    run("note", "set-body", note["id"], "--body-file", "-", stdin="replacement")
    assert client.get_note(note["id"])["body"] == "replacement"


def test_note_ls_with_or_without_target(invoke):
    run, client, _ = invoke
    target = _paper(client, "anchor")["id"]
    note = client.create_note(title="attached", attach_to=target)
    client.create_note(title="unattached")
    assert len(json.loads(run("note", "ls").stdout)) == 2
    assert len(json.loads(run("note", "ls", "--limit", "1").stdout)) == 1
    attached = json.loads(run("note", "ls", "--target", target, "--limit", "1").stdout)
    assert [row["id"] for row in attached] == [note["id"]]


@pytest.mark.parametrize(
    "args, message",
    [
        (
            ("note", "add", "--title", "T", "--body", "text", "--body-file", "-"),
            "--body-file",
        ),
        (("note", "set-body", "id"), "--body"),
        (("note", "set-body", "id", "--body-file", "missing-input.md"), "cannot read"),
        (
            ("paper", "set-scratchpad", "id", "--body", "x", "--body-file", "-"),
            "--body-file",
        ),
    ],
)
def test_body_validation_does_not_send_mutations(invoke, args, message):
    run, _, requests = invoke
    assert message in run(*args, status=2).stderr
    assert all(path == "/api/commands" for _, path in requests)


@pytest.mark.parametrize(
    "args, message",
    [
        ((), "--inline or --file required"),
        (("--inline", "[paper]"), "must be a YAML mapping"),
        (("--inline", "type: ["), "invalid YAML"),
        (("--inline", "where: {date: 2020-01-02}"), "JSON-compatible"),
    ],
)
def test_query_rejects_bad_input_before_resolving_client(
    invoke, monkeypatch, args, message
):
    run, _, requests = invoke

    def no_backend(**_):
        pytest.fail("invalid input tried to resolve a backend")

    monkeypatch.setattr(main, "resolve_client", no_backend)
    result = run("query", "run", *args, status=1)
    assert message in json.loads(result.stderr)["error"]
    assert all(path == "/api/commands" for _, path in requests)


def test_scratchpad_output_set_file_and_editor(invoke, monkeypatch):
    run, client, _ = invoke
    paper_id = _paper(client, "working")["id"]
    assert (
        run("paper", "scratchpad", paper_id, "--set-file", "-", stdin="one\n").stdout
        == ""
    )
    assert run("paper", "scratchpad", paper_id).stdout == "one\n"
    monkeypatch.setattr("click.edit", lambda *, text, require_save: text + "two\n")
    run("paper", "scratchpad", paper_id, "--edit")
    assert client.get_scratchpad(paper_id)["body"] == "one\ntwo\n"
    run("paper", "set-scratchpad", paper_id, "--body", "")
    assert client.get_scratchpad(paper_id)["body"] == ""


def test_paper_cite_keeps_edge_type_and_context(invoke):
    run, client, _ = invoke
    source, target = [_paper(client, key)["id"] for key in ("source", "target")]
    edge = json.loads(
        run("paper", "cite", source, target, "--context", "Figure 2").stdout
    )
    assert edge["type"] == "cites"
    assert edge["properties"] == {"context": "Figure 2"}
    assert client.list_edges(source=source, target=target, type="cites") == [edge]


def test_paper_bibtex_import_reports_ids_and_uses_api(invoke, tmp_path):
    run, client, requests = invoke
    bib = tmp_path / "references.bib"
    bib.write_text(
        "@article{demo, title={A test paper}, author={A. Researcher}, year={2024}}"
    )
    out = json.loads(
        run("paper", "import", "--bib", str(bib), "--provenance", "cli-test").stdout
    )
    assert out["papers_added"] == 1
    assert out["paper_ids"] == [out["paper_id"]]
    assert out["warnings"] == []
    assert "pdf_fetch" in out
    imported = client.get_node(out["paper_id"])
    assert imported["properties"]["citekey"] == "demo"
    assert imported["provenance"] == "cli-test"
    if requests:
        assert requests == [("GET", "/api/commands"), ("POST", "/api/papers/import")]


@pytest.mark.parametrize("invoke", ["remote"], indirect=True)
def test_paper_bibtex_with_legacy_remote_without_discovery(
    invoke, tmp_path, monkeypatch
):
    run, client, requests = invoke

    def unavailable(*args, **kwargs):
        raise dynamic.CommandsUnavailable("daemon does not expose /api/commands")

    endpoint = client._backend.request

    def old_api(method, path, **kwargs):
        if path == "/api/papers/import":
            return httpx.Response(
                400,
                json={
                    "detail": "provide exactly one of: pdf upload, doi, arxiv",
                },
            )
        return endpoint(method, path, **kwargs)

    monkeypatch.setattr(dynamic, "fetch_commands", unavailable)
    monkeypatch.setattr(client._backend, "request", old_api)
    bib = tmp_path / "legacy.bib"
    bib.write_text("@article{demo, title={A test paper}}")
    out = json.loads(run("paper", "import", "--bib", str(bib)).stdout)
    assert out["papers_added"] == 1
    assert client.get_node(out["paper_id"])["properties"]["citekey"] == "demo"
    assert requests[0] == ("POST", "/api/papers/import")


def test_paper_import_passes_through_api_metadata(invoke, monkeypatch):
    from ansa_papers.importers import ImportSummary

    run, _, _ = invoke
    summary = ImportSummary(
        paper_ids=["result-id"],
        papers_added=1,
        warnings=["warning from importer"],
        pdf_fetch={"status": "no_candidates"},
    )
    monkeypatch.setattr("ansa_papers.importers.import_doi", lambda *args, **kw: summary)
    out = json.loads(run("paper", "import", "--doi", "10.1234/test").stdout)
    assert out["paper_id"] == "result-id"
    assert out["paper_ids"] == ["result-id"]
    assert out["warnings"] == ["warning from importer"]
    assert out["pdf_fetch"] == {"status": "no_candidates"}


def test_paper_pdf_fetch_single_and_bulk(invoke, monkeypatch):
    from ansa_papers.pdf_fetch import PdfFetchResult

    run, client, _ = invoke
    paper_id = _paper(client, "fetched")["id"]
    seen = []

    def fetch(client, pid, *, tiers=None, force=False):
        seen.append((pid, tiers, force))
        return PdfFetchResult(paper_id=pid, citekey="fetched", status="no_candidates")

    monkeypatch.setattr("ansa_papers.pdf_fetch.fetch_pdf", fetch)
    single = run("paper", "fetch-pdf", "--id", paper_id, "--tiers", " a, b ", "--force")
    assert json.loads(single.stdout)["status"] == "no_candidates"
    assert single.stderr == ""
    assert (
        json.loads(run("paper", "fetch-pdf", paper_id).stdout)["paper_id"] == paper_id
    )
    bulk = run("paper", "fetch-pdf", "--all-missing", "--tiers", "a,b", "--tiers", "c")
    assert json.loads(bulk.stdout)["total"] == 1
    assert "fetched: no_candidates (-)" in bulk.stderr
    assert seen == [
        (paper_id, ["A", "B"], True),
        (paper_id, None, False),
        (paper_id, ["A", "B", "C"], False),
    ]


def test_paper_edit_leaves_omitted_authors_unchanged(invoke):
    run, client, _ = invoke
    paper_id = _paper(client, "original")["id"]
    run("paper", "edit", paper_id, "--author", "Ada Lovelace")
    run("paper", "edit", paper_id, "--title", "Revised")
    authors = client.neighbors(paper_id, edge_type="authored_by", direction="out")
    assert [row["node"]["properties"]["name"] for row in authors] == ["Ada Lovelace"]


def test_paper_rekey_uses_single_result_for_id(invoke):
    run, client, _ = invoke
    paper_id = _paper(client, "key")["id"]
    result = run("paper", "rekey", "--id", paper_id, "--dry-run")
    assert json.loads(result.stdout) == client.rekey_paper(paper_id, dry_run=True)
    assert result.stderr == ""


def test_book_cover_upload_preserves_image_type(invoke, tmp_path):
    run, client, _ = invoke
    book = client.add_node(type="book", properties={"title": "Test"})
    cover = tmp_path / "cover.png"
    cover.write_bytes(b"\x89PNG\r\n\x1a\n")
    run("book", "set-cover", book["id"], str(cover))
    updated = client.get_node(book["id"])
    assert updated["properties"]["cover"]["path"].endswith(".png")


def test_book_text_keeps_plain_stdout(invoke):
    run, client, _ = invoke
    client.put_file(
        "books", "text", "readme.txt", b"Read me", content_type="text/plain"
    )
    book = client.add_node(
        type="book",
        properties={
            "title": "Test",
            "text": {"kind": "file_ref", "path": "books/text/readme.txt"},
        },
    )
    assert run("book", "text", book["id"]).stdout == "Read me\n"


def test_remote_tree_does_not_leak_into_other_invocations(monkeypatch):
    remotes.add_remote("first", "http://first")
    remotes.add_remote("second", "http://second")
    first = CommandSpec(
        name="only-first",
        group_path=["node"],
        route=Route(method="GET", path="/healthz"),
    )
    monkeypatch.setattr(
        dynamic,
        "fetch_commands",
        lambda url, **kw: [first] if url.endswith("first") else [],
    )
    runner = CliRunner()
    assert (
        runner.invoke(
            main.cli, ["--remote", "first", "node", "only-first", "--help"]
        ).exit_code
        == 0
    )
    second = runner.invoke(
        main.cli, ["--remote", "second", "node", "only-first", "--help"]
    )
    remotes.clear_remotes()
    local = runner.invoke(main.cli, ["node", "only-first", "--help"])
    for result in (second, local):
        assert result.exit_code == 2
        assert "No such command" in result.stderr


@pytest.mark.parametrize("broken_spec", [False, True])
def test_local_plugin_spec_discovery_keeps_legacy_hook(
    monkeypatch, client, broken_spec
):
    from ansa_core.plugins import PluginHost

    mod = ModuleType("cli_plugin")

    @hookimpl
    def ansa_register_cli_commands(cli):
        @cli.command()
        def legacy():
            """Legacy CLI extension."""

    def ansa_describe_commands():
        if broken_spec:
            raise ValueError("broken plugin spec")
        return [
            CommandSpec(name="known-types", route=Route(method="GET", path="/types"))
        ]

    mod.ansa_describe_commands = ansa_describe_commands
    mod.ansa_register_cli_commands = ansa_register_cli_commands
    monkeypatch.setattr(
        PluginHost, "discover", lambda host: [host.register_module(mod)]
    )
    monkeypatch.setattr(main, "resolve_client", lambda **_: nullcontext(client))
    runner = CliRunner()
    assert runner.invoke(main.cli, ["legacy"]).exit_code == 0
    if not broken_spec:
        result = runner.invoke(main.cli, ["known-types"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout) == client.list_types()
