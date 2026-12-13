"""Dynamic remote CLI: spec → Click → HTTP dispatch."""

from __future__ import annotations

import io
import json
from pathlib import Path

import click
import httpx
import pytest
from click.testing import CliRunner

from ansa_cli import dynamic
from ansa_cli.client import Client, ClientError
from ansa_plugin_sdk import Arg, ArgBind, CommandSpec, Render, Route


# ---- _pack_request -----------------------------------------------------


def test_pack_request_path_param_and_query():
    spec = CommandSpec(
        name="get-node",
        args=[
            Arg(name="node_id", is_argument=True, required=True,
                bind=ArgBind(target="path_param", name="node_id")),
            Arg(name="limit", type="int",
                bind=ArgBind(target="query", name="limit")),
        ],
        route=Route(method="GET", path="/nodes/{node_id}"),
    )
    req = dynamic._pack_request(spec, {"node_id": "abc", "limit": 5})
    assert req["method"] == "GET"
    assert req["path"] == "/nodes/abc"
    assert req["params"] == {"limit": 5}
    assert "json" not in req


def test_pack_request_singleton_list_transform():
    spec = CommandSpec(
        name="verify",
        args=[
            Arg(name="paper_id", cli_name="--id",
                bind=ArgBind(target="body", name="ids",
                             transform="singleton_list")),
        ],
        route=Route(method="POST", path="/papers/verify", body_style="json"),
    )
    req = dynamic._pack_request(spec, {"paper_id": "xyz"})
    assert req["json"] == {"ids": ["xyz"]}


def test_pack_request_body_defaults_merge():
    spec = CommandSpec(
        name="similar",
        args=[
            Arg(name="node_id", is_argument=True, required=True,
                bind=ArgBind(target="body", name="node_id")),
        ],
        route=Route(method="POST", path="/similar", body_style="json",
                    body_defaults={"type": "paper"}),
    )
    req = dynamic._pack_request(spec, {"node_id": "n1"})
    assert req["json"] == {"type": "paper", "node_id": "n1"}


def test_pack_request_multipart_file_bytes(tmp_path):
    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(b"%PDF-1.4\nfake")
    spec = CommandSpec(
        name="extract",
        args=[
            Arg(name="pdf_path", is_argument=True, required=True,
                type="path",
                bind=ArgBind(target="multipart_file_bytes", name="pdf")),
        ],
        route=Route(method="POST", path="/papers/extract",
                    body_style="multipart"),
    )
    req = dynamic._pack_request(spec, {"pdf_path": str(pdf)})
    assert "files" in req
    name, data, ctype = req["files"]["pdf"]
    assert name == "x.pdf"
    assert data == b"%PDF-1.4\nfake"


def test_pack_request_body_yaml_inline():
    spec = CommandSpec(
        name="run",
        args=[
            Arg(name="inline_yaml", cli_name="--inline",
                bind=ArgBind(target="body_yaml_inline")),
            Arg(name="file_path", cli_name="--file", type="path",
                bind=ArgBind(target="body_yaml_file")),
        ],
        route=Route(method="POST", path="/query", body_style="json"),
    )
    req = dynamic._pack_request(spec, {
        "inline_yaml": "type: paper\nwhere:\n  year: {ge: 2024}\n",
        "file_path": None,
    })
    assert req["json"] == {"type": "paper", "where": {"year": {"ge": 2024}}}


def test_pack_request_body_yaml_file(tmp_path):
    p = tmp_path / "q.yaml"
    p.write_text("type: paper\nlimit: 3\n")
    spec = CommandSpec(
        name="run",
        args=[
            Arg(name="inline_yaml", cli_name="--inline",
                bind=ArgBind(target="body_yaml_inline")),
            Arg(name="file_path", cli_name="--file", type="path",
                bind=ArgBind(target="body_yaml_file")),
        ],
        route=Route(method="POST", path="/query", body_style="json"),
    )
    req = dynamic._pack_request(spec, {
        "inline_yaml": None,
        "file_path": str(p),
    })
    assert req["json"] == {"type": "paper", "limit": 3}


def test_pack_request_node_list_lean_by_default():
    """Over a remote, `node list` defaults to summary=true; --full disables it."""
    from ansa_api.command_specs import core_command_specs
    spec = next(
        s for s in core_command_specs()
        if s.group_path == ["node"] and s.name == "list"
    )
    lean = dynamic._pack_request(spec, {"ntype": "paper", "limit": None, "full": False})
    assert lean["params"]["summary"] is True
    full = dynamic._pack_request(spec, {"ntype": "paper", "limit": None, "full": True})
    assert full["params"]["summary"] is False



def test_pack_request_node_get_lean_by_default():
    from ansa_api.command_specs import core_command_specs
    spec = next(
        s for s in core_command_specs()
        if s.group_path == ["node"] and s.name == "get"
    )
    lean = dynamic._pack_request(spec, {"node_id": "n1", "full": False})
    assert lean["params"]["summary"] is True
    full = dynamic._pack_request(spec, {"node_id": "n1", "full": True})
    assert full["params"]["summary"] is False

def test_pack_request_body_text_file(tmp_path):
    p = tmp_path / "body.md"
    p.write_text("# hello\nbody text\n")
    spec = CommandSpec(
        name="set-body",
        args=[
            Arg(name="body_file", cli_name="--body-file",
                bind=ArgBind(target="body_text_file", name="body")),
        ],
        route=Route(method="PUT", path="/notes/{note_id}", body_style="json"),
    )
    req = dynamic._pack_request(spec, {"body_file": str(p)})
    assert req["json"] == {"body": "# hello\nbody text\n"}


def test_pack_request_body_text_file_stdin(monkeypatch):
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO("from stdin"))
    spec = CommandSpec(
        name="set-body",
        args=[
            Arg(name="body_file", cli_name="--body-file",
                bind=ArgBind(target="body_text_file", name="body")),
        ],
        route=Route(method="PUT", path="/notes/{note_id}", body_style="json"),
    )
    req = dynamic._pack_request(spec, {"body_file": "-"})
    assert req["json"] == {"body": "from stdin"}


# ---- body_structured (--props) -----------------------------------------


def _props_spec() -> CommandSpec:
    """`node update` shape: a structured properties field on a JSON body."""
    return CommandSpec(
        name="update",
        group_path=["node"],
        args=[
            Arg(name="node_id", is_argument=True, required=True,
                bind=ArgBind(target="path_param", name="node_id")),
            Arg(name="props", required=True,
                bind=ArgBind(target="body_structured", name="properties")),
        ],
        route=Route(method="PATCH", path="/nodes/{node_id}", body_style="json"),
    )


def test_pack_request_parses_json_props():
    """--props must reach the server as an object, not the string of one."""
    req = dynamic._pack_request(
        _props_spec(), {"node_id": "n1", "props": '{"title": "Some Paper", "year": 2024}'},
    )
    assert req["json"] == {"properties": {"title": "Some Paper", "year": 2024}}


def test_pack_request_parses_yaml_props():
    req = dynamic._pack_request(
        _props_spec(), {"node_id": "n1", "props": "title: Some Paper\nyear: 2024"},
    )
    assert req["json"] == {"properties": {"title": "Some Paper", "year": 2024}}


def test_pack_request_props_from_file(tmp_path):
    """Real property blobs are big enough to hit argv limits — support @file."""
    blob = tmp_path / "props.json"
    blob.write_text('{"title": "From File", "abstract": "long..."}')
    req = dynamic._pack_request(
        _props_spec(), {"node_id": "n1", "props": f"@{blob}"},
    )
    assert req["json"]["properties"]["title"] == "From File"


def test_pack_request_props_from_stdin(monkeypatch):
    monkeypatch.setattr(
        "sys.stdin", io.StringIO('{"title": "From Stdin"}'),
    )
    req = dynamic._pack_request(_props_spec(), {"node_id": "n1", "props": "-"})
    assert req["json"]["properties"] == {"title": "From Stdin"}


def test_pack_request_props_rejects_invalid_yaml():
    with pytest.raises(click.UsageError) as exc:
        dynamic._pack_request(
            _props_spec(), {"node_id": "n1", "props": "{unclosed: ["},
        )
    assert "--props" in str(exc.value)


def test_pack_request_props_rejects_non_mapping():
    with pytest.raises(click.UsageError) as exc:
        dynamic._pack_request(
            _props_spec(), {"node_id": "n1", "props": "just a string"},
        )
    assert "mapping" in str(exc.value)


def test_pack_request_empty_props_becomes_empty_dict():
    """`node add` defaults --props to '{}'; an empty value must not send null."""
    req = dynamic._pack_request(_props_spec(), {"node_id": "n1", "props": ""})
    assert req["json"] == {"properties": {}}


def test_core_specs_bind_props_structurally():
    """Regression: node add/update and edge add all forwarded --props raw."""
    from ansa_api.command_specs import core_command_specs

    targets = {
        (".".join(s.group_path + [s.name]), a.name): a.bind.target
        for s in core_command_specs() for a in s.args
    }
    assert targets[("node.add", "props")] == "body_structured"
    assert targets[("node.update", "props")] == "body_structured"
    assert targets[("edge.add", "props")] == "body_structured"


def test_pack_request_body_yaml_mutually_exclusive(tmp_path):
    p = tmp_path / "q.yaml"
    p.write_text("type: paper\n")
    spec = CommandSpec(
        name="run",
        args=[
            Arg(name="inline_yaml", cli_name="--inline",
                bind=ArgBind(target="body_yaml_inline")),
            Arg(name="file_path", cli_name="--file", type="path",
                bind=ArgBind(target="body_yaml_file")),
        ],
        route=Route(method="POST", path="/query", body_style="json"),
    )
    with pytest.raises(click.UsageError):
        dynamic._pack_request(spec, {
            "inline_yaml": "type: note",
            "file_path": str(p),
        })


# ---- end-to-end dispatch with MockTransport ---------------------------


def _mock_app(handler):
    """Build a Client.over_http wired to handler(httpx.Request) -> Response."""
    transport = httpx.MockTransport(handler)
    return Client.over_http("http://test", transport=transport)


def _build_cli(spec: CommandSpec, client: Client):
    """Make a Click group with the spec installed, sharing `client`."""
    cli = click.Group(name="ansa")

    @click.pass_context
    def root(ctx):
        ctx.ensure_object(dict)
        ctx.obj["client"] = client

    cli.callback = root
    dynamic.install_dynamic_commands(cli, [spec])
    return cli


def test_note_set_body_file_dispatch_over_remote(monkeypatch, tmp_path):
    """The dynamic (remote) `note set-body` reads --body-file into the PUT body."""
    from ansa_notes.command_specs import note_command_specs

    set_body = next(s for s in note_command_specs() if s.name == "set-body")

    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["path"] = request.url.path
        captured["body"] = json.loads(request.content) if request.content else None
        return httpx.Response(200, json={"ok": True})

    client = _mock_app(handler)
    from ansa_cli import main as ansa_main
    monkeypatch.setattr(ansa_main, "_client_ctx", lambda ctx, sock, db: client)

    f = tmp_path / "body.md"
    f.write_text("rendered synthesis\n")
    cli = _build_cli(set_body, client)

    runner = CliRunner()
    result = runner.invoke(
        cli, ["note", "set-body", "abc-123", "--body-file", str(f)],
        catch_exceptions=False,
    )
    assert result.exit_code == 0, result.output
    assert captured["method"] == "PUT"
    assert captured["path"] == "/api/notes/abc-123"
    assert captured["body"] == {"body": "rendered synthesis\n"}


def test_node_update_props_round_trip_over_remote(monkeypatch, graph):
    """get node → mutate properties → update → get again, over the remote CLI.

    The regression this pins: `node update --props` forwarded its argument as
    a raw string, so the API rejected every call with a `dict_type` error.
    """
    from ansa_api.command_specs import core_command_specs
    from ansa_plugin_sdk.testing import make_client

    update = next(
        s for s in core_command_specs()
        if s.name == "update" and s.group_path == ["node"]
    )
    client = make_client(graph)
    node = client.add_node(type="note_ish", properties={"title": "Before"})

    from ansa_cli import main as ansa_main
    monkeypatch.setattr(ansa_main, "_client_ctx", lambda ctx, sock, db: client)

    fetched = client.get_node(node["id"])
    props = dict(fetched["properties"])
    props["title"] = "After"

    cli = _build_cli(update, client)
    result = CliRunner().invoke(
        cli, ["node", "update", node["id"], "--props", json.dumps(props)],
        catch_exceptions=False,
    )
    assert result.exit_code == 0, result.output
    assert client.get_node(node["id"])["properties"]["title"] == "After"
    client.close()


def test_json_dispatch_hits_route_and_renders(monkeypatch):
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["path"] = request.url.path
        captured["params"] = dict(request.url.params)
        captured["body"] = json.loads(request.content) if request.content else None
        return httpx.Response(200, json={"hello": "world"})

    client = _mock_app(handler)
    # The dynamic command pulls a Client via _client_ctx; monkeypatch that.
    from ansa_cli import main as ansa_main

    monkeypatch.setattr(
        ansa_main, "_client_ctx",
        lambda ctx, sock, db: client,
    )

    spec = CommandSpec(
        name="search",
        args=[
            Arg(name="query", is_argument=True, required=True,
                bind=ArgBind(target="body", name="q")),
            Arg(name="limit", type="int", default=50, show_default=True,
                bind=ArgBind(target="body", name="limit")),
        ],
        route=Route(method="POST", path="/search", body_style="json"),
    )
    cli = _build_cli(spec, client)

    runner = CliRunner()
    result = runner.invoke(cli, ["search", "saccadic"], catch_exceptions=False)
    assert result.exit_code == 0, result.output
    assert captured["method"] == "POST"
    assert captured["path"] == "/api/search"
    assert captured["body"] == {"q": "saccadic", "limit": 50}
    assert json.loads(result.output) == {"hello": "world"}


def test_streaming_dispatch_emits_info_to_stderr_and_result_to_stdout(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        body = (
            json.dumps({"type": "info", "index": 1, "total": 2,
                        "id": "abc", "citekey": "x2024foo",
                        "status": "matched"}) + "\n"
            + json.dumps({"type": "info", "index": 2, "total": 2,
                          "id": "def", "citekey": "y2024bar",
                          "status": "skipped"}) + "\n"
            + json.dumps({"type": "result", "total": 2,
                          "matched": 1, "skipped": 1, "failed": 0,
                          "dry_run": True, "results": []}) + "\n"
        )
        return httpx.Response(
            200, content=body.encode("utf-8"),
            headers={"content-type": "application/x-ndjson"},
        )

    client = _mock_app(handler)
    from ansa_cli import main as ansa_main
    monkeypatch.setattr(
        ansa_main, "_client_ctx",
        lambda ctx, sock, db: client,
    )

    spec = CommandSpec(
        name="verify",
        args=[
            Arg(name="do_all", cli_name="--all", is_flag=True,
                bind=ArgBind(target="body", name="all")),
            Arg(name="dry_run", cli_name="--dry-run", is_flag=True,
                bind=ArgBind(target="body", name="dry_run")),
        ],
        route=Route(method="POST", path="/papers/verify",
                    body_style="json", response="stream"),
        render=Render(info_template="  [{index}/{total}] {citekey}: {status}"),
    )
    cli = _build_cli(spec, client)
    runner = CliRunner()
    result = runner.invoke(cli, ["verify", "--all", "--dry-run"], catch_exceptions=False)
    assert result.exit_code == 0, result.output
    # In CliRunner default mode, stdout + stderr stream into result.output.
    assert "[1/2] x2024foo: matched" in result.output
    assert "[2/2] y2024bar: skipped" in result.output
    # The result JSON is on the last line; pull it back out.
    last_json_line = [
        ln for ln in result.output.splitlines()
        if ln.strip().startswith("{")
    ][-1]
    out = json.loads(last_json_line)
    assert out["total"] == 2
    assert out["dry_run"] is True


# ---- cache behavior ----------------------------------------------------


def test_fetch_commands_writes_and_reuses_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))

    call_count = {"n": 0}
    payload = {
        "etag": "abc123",
        "commands": [
            CommandSpec(
                name="ping", route=Route(method="GET", path="/ping"),
            ).model_dump(mode="json"),
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        call_count["n"] += 1
        if request.headers.get("if-none-match") == '"abc123"':
            return httpx.Response(304, headers={"ETag": '"abc123"'})
        return httpx.Response(
            200, json=payload, headers={"ETag": '"abc123"'},
        )

    transport = httpx.MockTransport(handler)

    # First fetch: no cache, full payload returned, gets cached.
    specs1 = dynamic.fetch_commands(
        "http://test", remote_name="r1", transport=transport,
    )
    assert call_count["n"] == 1
    assert len(specs1) == 1

    # Second fetch: cache exists, server returns 304, specs come from cache.
    specs2 = dynamic.fetch_commands(
        "http://test", remote_name="r1", transport=transport,
    )
    assert call_count["n"] == 2
    assert [s.name for s in specs2] == [s.name for s in specs1]


def test_root_group_installs_dynamic_commands_on_configured_remote(
    tmp_path, monkeypatch,
):
    """`_AnsaGroup.parse_args` should fetch & install on a configured remote."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    # Mock daemon serving /api/commands with one custom command.
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/commands":
            return httpx.Response(
                200,
                json={
                    "etag": "v1",
                    "commands": [
                        CommandSpec(
                            name="ping",
                            group_path=["x"],
                            help="Ping the daemon.",
                            route=Route(method="GET", path="/healthz"),
                        ).model_dump(mode="json"),
                    ],
                },
                headers={"ETag": '"v1"'},
            )
        if request.url.path == "/api/healthz":
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)

    # Patch fetch_commands to use our mock transport (so the CLI's spec
    # fetch hits the mock), and _HttpBackend's httpx.Client so the
    # dynamic command's dispatch also hits the mock.
    from ansa_cli import dynamic as dyn
    from ansa_cli import client as cli_client

    orig_fetch = dyn.fetch_commands

    def patched_fetch(base_url, *, remote_name=None, transport=None):
        return orig_fetch(base_url, remote_name=remote_name, transport=transport)

    monkeypatch.setattr(dyn, "fetch_commands", lambda base_url, *, remote_name=None: orig_fetch(
        base_url, remote_name=remote_name, transport=transport,
    ))

    orig_http_backend = cli_client._HttpBackend

    def patched_backend(base_url, *, timeout=30.0, transport=None):
        return orig_http_backend(base_url, timeout=timeout, transport=transport)

    monkeypatch.setattr(
        cli_client, "_HttpBackend",
        lambda base_url, **kw: orig_http_backend(
            base_url, transport=transport, **{k: v for k, v in kw.items() if k != "transport"},
        ),
    )

    # Configure a default remote pointing somewhere — anywhere; the mock
    # transport intercepts the request body regardless of URL.
    from ansa_cli import remotes as r
    r.add_remote("mock", "http://mock-host", use=True)

    # Now invoke the CLI with no explicit --remote (config default kicks in).
    from ansa_cli.main import cli

    runner = CliRunner()
    result = runner.invoke(cli, ["x", "ping"], catch_exceptions=False)
    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == {"ok": True}


def test_fetch_commands_404_raises_unavailable(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="not found")

    transport = httpx.MockTransport(handler)
    with pytest.raises(dynamic.CommandsUnavailable):
        dynamic.fetch_commands(
            "http://test", remote_name=None, transport=transport,
        )


# ---- CLI argument conventions -------------------------------------------


def test_fetch_pdf_accepts_a_positional_id():
    """Every other per-paper command takes a positional id; fetch-pdf was the
    odd one out, requiring --id."""
    from ansa_papers.command_specs import paper_command_specs

    spec = next(s for s in paper_command_specs() if s.name == "fetch-pdf")
    arg = next(a for a in spec.args if a.name == "paper_id")
    assert arg.is_argument, "paper_id should be positional"
    assert not arg.required, "--all-missing must still work with no id"

    # The built Click command takes it positionally, not as --id.
    cmd = dynamic.build_command(spec)
    positional = [
        p.name for p in cmd.params if isinstance(p, click.Argument)
    ]
    assert "paper_id" in positional

    req = dynamic._pack_request(spec, {"paper_id": "abc-123"})
    assert req["json"]["ids"] == ["abc-123"]



def test_fetch_pdf_offers_tiers_over_a_remote():
    from ansa_papers.command_specs import paper_command_specs

    spec = next(s for s in paper_command_specs() if s.name == "fetch-pdf")
    req = dynamic._pack_request(spec, {"paper_id": "p1", "tiers": ("A", "B")})
    assert list(req["json"]["tiers"]) == ["A", "B"]

def test_fetch_pdf_still_supports_all_missing():
    from ansa_papers.command_specs import paper_command_specs

    spec = next(s for s in paper_command_specs() if s.name == "fetch-pdf")
    req = dynamic._pack_request(spec, {"paper_id": None, "all_missing": True})
    assert req["json"]["all_missing"] is True
    assert "ids" not in req["json"]


def test_paper_scratchpad_is_exposed_to_remote_installs():
    """`paper scratchpad` had no CommandSpec, so a remote-only install — one
    without the papers plugin installed locally — could not reach it."""
    from ansa_papers.command_specs import paper_command_specs

    names = {".".join(s.group_path + [s.name]) for s in paper_command_specs()}
    assert "paper.scratchpad" in names
    assert "paper.set-scratchpad" in names


def test_lean_listings_offer_fields_over_a_remote():
    """`--fields` was static-CLI-only, so it silently vanished over a remote.

    Any command offering `--full` must also offer `--fields`; they're the two
    halves of the same "shrink this payload" control.
    """
    from ansa_api.command_specs import core_command_specs
    from ansa_collections.command_specs import collection_command_specs

    specs = core_command_specs() + collection_command_specs()
    offenders = []
    for spec in specs:
        names = {a.name for a in spec.args}
        if "full" in names and "fields" not in names:
            offenders.append(".".join(spec.group_path + [spec.name]))
    assert not offenders, f"offer --full but not --fields: {offenders}"


def test_fields_binds_to_a_server_side_query_param():
    """Projection happens server-side so it shrinks the wire payload too."""
    from ansa_api.command_specs import core_command_specs

    spec = next(
        s for s in core_command_specs()
        if s.group_path == ["node"] and s.name == "list"
    )
    req = dynamic._pack_request(
        spec, {"ntype": "paper", "limit": None, "full": False,
               "fields": "citekey,title"},
    )
    assert req["params"]["fields"] == "citekey,title"


# ---- remote-mode startup ------------------------------------------------


def test_remote_command_does_not_import_the_server_stack(tmp_path):
    """FastAPI, SQLAlchemy and alembic cost ~0.7 s per call and a remote
    command never uses them; they belong to the in-process fallback only."""
    import os
    import subprocess
    import sys
    import textwrap

    cfg = tmp_path / "config" / "ansa"
    cfg.mkdir(parents=True)
    (cfg / "remotes.yaml").write_text(
        "default: r\nremotes:\n  r: {url: 'http://127.0.0.1:9'}\n",
    )
    script = textwrap.dedent("""
        import sys
        from ansa_cli import dynamic
        from ansa_plugin_sdk import CommandSpec, Route
        dynamic.fetch_commands = lambda url, *, remote_name=None: [CommandSpec(
            name="ping", group_path=["x"], route=Route(method="GET", path="/healthz"),
        )]
        from ansa_cli.main import cli
        try:
            cli(["x", "ping", "--help"])
        except SystemExit:
            pass
        print(sorted(m for m in ("alembic", "fastapi", "sqlalchemy") if m in sys.modules))
    """)
    env = {
        **os.environ,
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
    }
    env.pop("ANSA_REMOTE", None)
    out = subprocess.run(
        [sys.executable, "-c", script], env=env,
        capture_output=True, text=True, check=True,
    )
    assert out.stdout.strip().splitlines()[-1] == "[]", out.stdout


def test_remote_mode_still_reaches_static_only_plugin_commands(monkeypatch):
    """`note edit` has no spec (it needs a local $EDITOR), so remote mode
    must still load the static plugin commands when argv names one."""
    from ansa_cli import main, remotes

    monkeypatch.setattr(main, "_static_plugins_installed", False, raising=False)
    main.cli.commands.pop("note", None)
    monkeypatch.setattr(dynamic, "fetch_commands", lambda url, *, remote_name=None: [
        CommandSpec(name="show", group_path=["note"],
                    route=Route(method="GET", path="/notes/x")),
    ])
    remotes.add_remote("specs-only", "http://mock-host", use=True)

    result = CliRunner().invoke(main.cli, ["note", "edit", "--help"])
    assert result.exit_code == 0, result.output


# ---- unreachable remote ---------------------------------------------------


def _refuse(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("[Errno 111] Connection refused", request=request)


def test_fetch_commands_uses_cache_when_remote_is_unreachable(tmp_path, monkeypatch):
    """Falling back to the local tree turns every spec-only command into a
    misleading `No such command`; the cached tree keeps them resolvable."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    spec = CommandSpec(name="ping", route=Route(method="GET", path="/ping"))
    dynamic._write_cached("r1", "abc123", [spec.model_dump(mode="json")])

    specs = dynamic.fetch_commands(
        "http://test", remote_name="r1", transport=httpx.MockTransport(_refuse),
    )
    assert [s.name for s in specs] == ["ping"]


def test_unreachable_daemon_reports_a_json_error_not_a_traceback(monkeypatch):
    from ansa_cli import main

    client = Client.over_http(
        "http://unreachable:7327", transport=httpx.MockTransport(_refuse),
    )
    monkeypatch.setattr(main, "_client_ctx", lambda ctx, sock, db: client)

    result = CliRunner().invoke(main.cli, ["node", "get", "abc"])
    assert result.exit_code == 1
    err = json.loads(result.stderr)["error"]
    assert "http://unreachable:7327" in err and "Connection refused" in err


def test_streaming_error_reports_the_detail_not_the_raw_body(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "paper x not found"})

    client = _mock_app(handler)
    from ansa_cli import main as ansa_main
    monkeypatch.setattr(ansa_main, "_client_ctx", lambda ctx, sock, db: client)
    spec = CommandSpec(
        name="verify",
        route=Route(method="POST", path="/papers/verify",
                    body_style="json", response="stream"),
    )
    result = CliRunner().invoke(_build_cli(spec, client), ["verify"])
    assert result.exit_code == 2
    assert json.loads(result.stderr) == {"error": "paper x not found", "status": 404}
