"""Read one paper or a batch through the same command specs as the daemon."""

import json

import click
import httpx
import pytest
from ansa_cli import dynamic, main, remotes
from ansa_cli.client import Client
from ansa_plugin_sdk import CommandSpec
from click.testing import CliRunner


@pytest.fixture
def papers_cli(graph_with_papers, monkeypatch):
    graph = graph_with_papers
    node = graph.add_node("paper", {
        "title": "Example", "year": 2001, "citekey": "Key2001", "doi": "10.1234/title",
        "_raw": {"source": "test"},
    })
    with Client.in_process(graph) as client:
        specs = [CommandSpec.model_validate(c) for c in client._request("GET", "/commands")["commands"]]
        group = click.Group()
        monkeypatch.setattr(main, "_client_ctx", lambda *_: client)
        dynamic.install_dynamic_commands(group, specs)
        yield str(node.id), lambda *args: CliRunner().invoke(group, args, catch_exceptions=False)


def test_http_client_reads_mixed_papers_and_lean_previews(graph):
    graph.plugins.discover()
    graph.plugins.call_register_schemas(graph.types)
    with Client.in_process(graph) as client:
        paper = client.add_node(type="paper", properties={"title": "Demo", "citekey": "K", "_raw": {"x": 2}})
        rows = client.get_papers(["K", paper["id"]], fields="title")
        assert [n["properties"] for n in rows] == [{"title": "Demo"}] * 2
        assert client.get_papers(["K"]) == paper
        coll = client.create_collection(name="C")["id"]
        client.add_collection_member(coll, paper["id"])
        preview = client.get_collection(coll, summary=True)["member_preview"]
        assert preview[0]["properties"] == {"title": "Demo", "citekey": "K"}


def test_get_single_and_batch(papers_cli):
    uid, invoke = papers_cli
    single = invoke("paper", "get", "Key2001")
    assert single.exit_code == 0, single.output
    node = json.loads(single.stdout)
    assert node["id"] == uid and "_raw" not in node["properties"]
    batch = invoke("paper", "get", "10.1234/Title", "missing", uid, "--fields", "title,_raw")
    assert batch.exit_code == 0, batch.output
    first, missing, last = json.loads(batch.stdout)
    assert first == last and first["properties"] == {"title": "Example", "_raw": {"source": "test"}}
    assert missing["status"] == 404 and missing["identifier"] == "missing"
    failed = invoke("paper", "get", "missing")
    assert failed.exit_code == 2 and json.loads(failed.stderr)["status"] == 404
    assert invoke("paper", "get").exit_code == 2


def test_brief_is_opt_in_and_keeps_batch_errors(papers_cli):
    uid, invoke = papers_cli
    args = ("node", "list", "--fields", "title,year")
    default = invoke(*args)
    assert default.exit_code == 0, default.output
    assert json.loads(default.stdout)[0]["properties"]["title"] == "Example"
    result = invoke(*args, "--brief")
    assert result.exit_code == 0, result.output
    expected = {"id": uid, "type": "paper", "title": "Example", "year": 2001}
    assert json.loads(result.stdout) == [expected]
    batch = invoke("paper", "get", uid, "missing", "--brief", "--fields", "title,year")
    row, error = json.loads(batch.stdout)
    assert row == expected and error["status"] == 404


def test_collection_show_defaults_to_lean_preview():
    from ansa_collections.command_specs import collection_command_specs

    spec = next(s for s in collection_command_specs() if s.name == "show")
    cmd = dynamic.build_command(spec)
    for options, expected in [([], True), (["--full"], False)]:
        ctx = cmd.make_context("show", ["collection-id", *options])
        assert dynamic._pack_request(spec, ctx.params).get("params", {}).get("summary") is expected


def test_brief_rejects_property_shadowing(papers_cli, graph_with_papers):
    _, invoke = papers_cli
    node = graph_with_papers.add_node("other", {"id": "not the UUID"})
    result = invoke("node", "get", str(node.id), "--fields", "id", "--brief")
    assert result.exit_code != 0 and not result.stdout
    assert "collision" in result.stderr and "id" in result.stderr


def test_remote_invocation_shares_one_connection_pool(monkeypatch):
    remotes.add_remote("test", "http://test", use=True)
    request = httpx.Client.request
    calls = []

    def record(client, method, url, **kwargs):
        calls.append((client, str(url)))
        return request(client, method, url, **kwargs)

    def handler(req):
        if req.url.path == "/api/commands":
            from ansa_api.command_specs import core_command_specs

            return httpx.Response(200, json={"commands": [s.model_dump() for s in core_command_specs()]})
        return httpx.Response(200, json=[])

    monkeypatch.setattr(httpx.Client, "request", record)
    monkeypatch.setattr(httpx.Client, "_transport_for_url", lambda *args: httpx.MockTransport(handler))
    result = CliRunner().invoke(main.cli, ["node", "list", "--limit", "1"], catch_exceptions=False)
    assert result.exit_code == 0 and json.loads(result.stdout) == []
    assert [path for _, path in calls] == ["/api/commands", "/api/nodes"]
    assert calls[0][0] is calls[1][0] and calls[0][0].is_closed
