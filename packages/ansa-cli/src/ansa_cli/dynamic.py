"""Shared spec-based CLI builder and remote command discovery.

When `--remote NAME` (or `ANSA_REMOTE` / `remotes.yaml` default) is in
effect, the CLI fetches `GET /api/commands` from the daemon and rebuilds
its command tree from the returned CommandSpecs. Each dynamic command,
when invoked, packs its args back into the declared HTTP route and
renders the response per the spec.

Cache key: `${XDG_CACHE_HOME:-~/.cache}/ansa/commands/<remote>-<etag>.json`.
The client passes `If-None-Match` on subsequent requests; a 304 reuses
the cached payload.

Fallback policy: if the daemon doesn't expose `/api/commands` (404), or
the request fails for any other reason, the dynamic CLI silently falls
through to whatever commands the local install registered. This keeps
a post-A3b client working against a pre-A3b server as long as the plugin is
locally installed; a remote-only install hits an empty tree with a
clear "no commands" message.
"""

from __future__ import annotations

import json
import os
import sys
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import click
import httpx
import yaml

from ansa_cli.client import Client
from ansa_plugin_sdk import Arg, ArgBind, CommandSpec


# ---- cache --------------------------------------------------------------

def _cache_root() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "ansa" / "commands"


def _cache_path(remote_name: str, etag: str) -> Path:
    safe_remote = remote_name.replace(os.sep, "_")
    safe_etag = etag.replace(os.sep, "_")
    return _cache_root() / f"{safe_remote}-{safe_etag}.json"


def _read_cached(remote_name: str) -> tuple[str, list[dict]] | None:
    root = _cache_root()
    if not root.is_dir():
        return None
    # We don't know the etag yet — pick the most recently used cache file
    # for this remote and trust the daemon's 304 / 200 to confirm.
    candidates = sorted(
        root.glob(f"{remote_name.replace(os.sep, '_')}-*.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for p in candidates:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            etag = data.get("etag")
            commands = data.get("commands")
            if isinstance(etag, str) and isinstance(commands, list):
                return etag, commands
        except (OSError, json.JSONDecodeError):
            continue
    return None


def _write_cached(remote_name: str, etag: str, commands: list[dict]) -> None:
    path = _cache_path(remote_name, etag)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"etag": etag, "commands": commands}),
        encoding="utf-8",
    )


# ---- fetch --------------------------------------------------------------

class CommandsUnavailable(RuntimeError):
    """Raised when the daemon does not expose /api/commands."""


def fetch_commands(
    base_url: str,
    *,
    remote_name: str | None = None,
    transport: httpx.BaseTransport | None = None,
    client: Client | None = None,
) -> list[CommandSpec]:
    """Fetch the daemon's command tree, honoring the etag cache.

    Returns a list of `CommandSpec`. Raises `CommandsUnavailable` if
    the endpoint 404s (older daemon).
    """
    cached_etag: str | None = None
    cached_commands: list[dict] | None = None
    if remote_name:
        hit = _read_cached(remote_name)
        if hit is not None:
            cached_etag, cached_commands = hit

    headers = {}
    if cached_etag:
        headers["If-None-Match"] = f'"{cached_etag}"'

    # During a CLI invocation discovery borrows the root context's HTTP pool.
    pool = nullcontext(client) if client else Client.over_http(base_url, transport=transport)
    with pool as active:
        try:
            r = active._backend.request("GET", "/api/commands", headers=headers, timeout=10.0)
        except httpx.HTTPError as e:
            if cached_commands is not None:
                # Unreachable: the cached tree keeps spec-only commands
                # resolvable, so they fail with a connection error rather
                # than a misleading "No such command".
                return [CommandSpec.model_validate(c) for c in cached_commands]
            raise CommandsUnavailable(str(e)) from e

    if r.status_code == 404:
        raise CommandsUnavailable("daemon does not expose /api/commands")
    if r.status_code == 304:
        if cached_commands is None:
            raise CommandsUnavailable("304 with no cached command tree")
        return [CommandSpec.model_validate(c) for c in cached_commands]
    if r.status_code >= 400:
        raise CommandsUnavailable(f"GET /api/commands → {r.status_code}")

    payload = r.json()
    etag = payload.get("etag") or r.headers.get("ETag", "").strip('"')
    commands = payload.get("commands", [])
    if remote_name and etag:
        try:
            _write_cached(remote_name, etag, commands)
        except OSError:
            pass
    return [CommandSpec.model_validate(c) for c in commands]


# ---- spec → Click ------------------------------------------------------

_TYPE_MAP: dict[str, Any] = {
    "str": click.STRING,
    "int": click.INT,
    "float": click.FLOAT,
    "bool": click.BOOL,
    "path": click.Path(exists=True, dir_okay=False),
}


def _click_param_type(arg: Arg):
    if arg.type == "choice" and arg.choices:
        return click.Choice(arg.choices)
    return _TYPE_MAP.get(arg.type, click.STRING)


def _arg_to_click(arg: Arg):
    """Translate a CommandSpec Arg into a Click param decorator."""
    if arg.is_argument:
        return click.argument(
            arg.name,
            type=_click_param_type(arg),
            required=arg.required,
            nargs=-1 if arg.multiple else 1,
        )
    # option
    decls = []
    if arg.cli_name:
        decls.append(arg.cli_name)
    else:
        decls.append("--" + arg.name.replace("_", "-"))
    if arg.flag_pair:
        # Build --x/--no-x
        base = decls[0].lstrip("-")
        decls = [f"--{base}/--no-{base}"]
    decls.append(arg.name)  # destination

    kwargs: dict[str, Any] = {
        "help": arg.help,
        "required": arg.required,
        "show_default": arg.show_default,
    }
    if arg.is_flag and not arg.flag_pair:
        kwargs["is_flag"] = True
        kwargs["default"] = bool(arg.default) if arg.default is not None else False
    elif arg.flag_pair:
        kwargs["default"] = arg.default
    else:
        kwargs["type"] = _click_param_type(arg)
        kwargs["default"] = arg.default
        if arg.multiple:
            kwargs["multiple"] = True
        if arg.envvar:
            kwargs["envvar"] = arg.envvar
    return click.option(*decls, **kwargs)


def _pack_request(spec: CommandSpec, values: dict[str, Any]) -> dict[str, Any]:
    """Build httpx-style kwargs from arg values + the route binding."""
    path = spec.route.path
    params: dict[str, Any] = {}
    body: dict[str, Any] = dict(spec.route.body_defaults or {})
    multipart_data: dict[str, Any] = dict(spec.route.body_defaults or {})
    multipart_files: dict[str, Any] = {}
    yaml_root_body: Any = None
    yaml_root_source: str | None = None

    def _transform(arg, val):
        if arg.bind.transform == "singleton_list":
            return [val]
        if arg.bind.transform == "negate":
            return not val
        return val

    for arg in spec.args:
        val = values.get(arg.name)
        wire_name = arg.bind.name or arg.name
        if arg.bind.target == "client_only":
            continue
        # is_flag args are always present (True/False); only suppress
        # truly-unset values.
        if (val is None and not arg.required) or (arg.multiple and not val):
            continue
        # Flags that default to False and weren't toggled stay in body
        # so the server sees an explicit `false` (mirrors today's CLI).
        if arg.bind.target == "path_param":
            path = path.replace("{" + wire_name + "}", str(_transform(arg, val)))
        elif arg.bind.target == "query":
            params[wire_name] = _transform(arg, val)
        elif arg.bind.target == "body":
            body[wire_name] = _transform(arg, val)
        elif arg.bind.target in ("body_yaml_inline", "body_yaml_file"):
            label = arg.cli_name or arg.name
            if yaml_root_source is not None:
                raise click.UsageError(
                    f"{label} and {yaml_root_source} are mutually exclusive",
                )
            yaml_root_source = label
            raw = _read_text(val, label) if arg.bind.target == "body_yaml_file" else val
            try:
                yaml_root_body = yaml.safe_load(raw)
            except yaml.YAMLError as e:
                raise click.UsageError(f"invalid YAML in {label}: {e}") from e
        elif arg.bind.target == "body_structured":
            from ansa_cli.main import parse_props

            label = arg.cli_name or ("--" + arg.name.replace("_", "-"))
            body[wire_name] = parse_props(val, label=label)
        elif arg.bind.target == "body_text_file":
            body[wire_name] = _read_text(val, arg.cli_name or arg.name)
        elif arg.bind.target == "multipart_field":
            multipart_data[wire_name] = str(_transform(arg, val))
        elif arg.bind.target == "multipart_file_bytes":
            file = Path(val)
            try:
                data = file.read_bytes()
            except OSError as e:
                raise click.UsageError(f"cannot read {file}: {e}") from e
            multipart_files[wire_name] = (file.name, data, "application/octet-stream")

    out: dict[str, Any] = {"method": spec.route.method, "path": path}
    if "summary" in params and params.get("fields"):
        params["summary"] = False
    if params:
        out["params"] = params
    if spec.route.body_style == "json":
        if yaml_root_source is not None:
            out["json"] = yaml_root_body
        else:
            out["json"] = body
    elif spec.route.body_style == "multipart":
        if multipart_data:
            out["data"] = multipart_data
        if multipart_files:
            out["files"] = multipart_files
    return out


def _render_result(spec: CommandSpec, payload: Any, *, pretty: bool) -> None:
    """Emit `payload` to stdout per the spec's render directives."""
    if payload is None:
        if spec.render.result_empty is not None:
            payload = spec.render.result_empty
        else:
            return
    if isinstance(payload, dict) and spec.render.result_pick:
        payload = {k: payload.get(k) for k in spec.render.result_pick}
    from ansa_cli.main import emit

    emit(payload, pretty)


def _brief(row):
    """Flatten projected nodes, preserving relationships and batch errors."""
    if isinstance(row, list):
        return [_brief(item) for item in row]
    for key in ("member_preview", "node"):
        if key in row:
            return {**row, key: _brief(row[key])}
    if "properties" not in row:
        return row
    identity = {k: row[k] for k in ("id", "type", "edge_id", "edge_properties") if k in row}
    props = row["properties"]
    collisions = identity.keys() & props.keys()
    if collisions:
        from ansa_cli.main import fail

        fail(f"--brief property collision: {', '.join(sorted(collisions))}; omit --brief")
    return {**identity, **props}


def _read_text(path: str, label: str) -> str:
    try:
        return (
            sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
        )
    except (OSError, UnicodeError) as e:
        raise click.UsageError(f"cannot read {label} {path!r}: {e}") from e


def _command_key(spec: CommandSpec) -> str:
    return " ".join([*spec.group_path, spec.name])


def _compatible_spec(spec: CommandSpec, key: str) -> CommandSpec:
    """Fill in built-in options missing from older daemons' descriptions."""
    args = {arg.name: arg for arg in spec.args}
    client_only = ArgBind(target="client_only")
    if key == "note ls":
        if "target" in args:
            args["target"] = args["target"].model_copy(update={"required": False})
        args.setdefault("limit", Arg(name="limit", type="int", bind=client_only))
    elif key == "paper fetch-pdf" and "paper_id" in args:
        args["paper_id"] = args["paper_id"].model_copy(
            update={
                "is_argument": True,
                "required": False,
            }
        )
        args.setdefault(
            "paper_id_option",
            Arg(name="paper_id_option", cli_name="--id", bind=client_only),
        )
    elif key == "paper scratchpad":
        args.setdefault("edit", Arg(name="edit", is_flag=True, bind=client_only))
        args.setdefault("set_file", Arg(name="set_file", bind=client_only))
    elif key == "paper import":
        if "bib_path" in args and args["bib_path"].bind.target == "client_only":
            args["bib_path"] = args["bib_path"].model_copy(
                update={
                    "bind": ArgBind(target="multipart_file_bytes", name="bib"),
                }
            )
        # Older descriptions projected away IDs, warnings and PDF status.
        spec = spec.model_copy(
            update={"render": spec.render.model_copy(update={"result_pick": None})}
        )
    else:
        return spec
    return spec.model_copy(update={"args": list(args.values())})


_SINGLE_PAPER_ROUTES = {
    "paper fetch-pdf": "/papers/{id}/pdf/fetch",
    "paper verify": "/papers/{id}/verify",
    "paper rekey": "/papers/{id}/rekey",
    "paper enrich": "/papers/{id}/enrich",
    "paper cites extract": "/papers/{id}/cites/extract",
}


def _cli_request(spec: CommandSpec, key: str, values: dict[str, Any]):
    """Handle built-in CLI conventions that aren't a single declarative binding."""
    from ansa_cli.main import fail

    v = values.get
    if key == "query run":
        if v("inline_yaml") is None and v("file_path") is None:
            fail("--inline or --file required")
        try:
            req = _pack_request(spec, values)
        except click.UsageError as e:
            fail(str(e))
        if not isinstance(req.get("json"), dict):
            fail("query spec must be a YAML mapping")
        try:
            json.dumps(req["json"], allow_nan=False)
        except (TypeError, ValueError) as e:
            fail(f"query spec must be JSON-compatible: {e}")
        return req, False

    if key in {"note add", "note set-body", "paper set-scratchpad"}:
        body, file = v("body"), v("body_file")
        if body is not None and file is not None:
            raise click.UsageError("provide at most one of --body / --body-file")
        if body is None and file is None and key != "note add":
            raise click.UsageError("provide one of --body / --body-file")
        if body == "-" and key.startswith("note "):
            values["body"] = sys.stdin.read()

    if key == "note ls" and not v("target"):
        query: dict[str, Any] = {"type": "note"}
        if v("limit"):
            query["limit"] = v("limit")
        return {"method": "POST", "path": "/query", "json": query}, False

    if key == "paper scratchpad" and v("set_file") is not None:
        if v("edit"):
            raise click.UsageError("--edit and --set-file are mutually exclusive.")
        req = _pack_request(spec, values)
        return {
            **req,
            "method": "PUT",
            "json": {"body": _read_text(v("set_file"), "--set-file")},
        }, False

    if key == "paper import":
        sources = {
            "bib_path": "bibtex-import",
            "doi": "crossref-import",
            "arxiv_id": "arxiv-import",
            "pdf_path": "pdf-drop",
        }
        selected = [name for name in sources if v(name)]
        if len(selected) != 1:
            fail("specify exactly one of --bib, --doi, --arxiv, --pdf")
        if not v("provenance"):
            values["provenance"] = sources[selected[0]]
    elif (
        key == "book import"
        and sum(bool(v(name)) for name in ("isbn", "pdf_path", "bib_path")) != 1
    ):
        raise click.UsageError("provide exactly one of --isbn / --pdf / --bib")
    elif key == "paper set-doi":
        if v("clear") and v("doi"):
            raise click.UsageError("--clear and an explicit DOI are mutually exclusive")
        if not (v("clear") or v("doi")):
            raise click.UsageError("provide a DOI argument or pass --clear")
    elif key == "paper edit" and not any(
        v(arg.name) for arg in spec.args if not arg.is_argument
    ):
        raise click.UsageError(
            "specify at least one of --title/--year/--journal/--abstract/--author/--clear"
        )

    if key in _SINGLE_PAPER_ROUTES:
        paper_id = v("paper_id")
        if key == "paper fetch-pdf":
            if paper_id and v("paper_id_option"):
                fail("give PAPER_ID positionally or via --id, not both")
            paper_id = paper_id or v("paper_id_option")
            if bool(paper_id) == bool(v("all_missing")):
                fail("specify exactly one of PAPER_ID, --all-missing")
            tiers = v("tiers") or ()
            if isinstance(tiers, str):
                tiers = (tiers,)
            values["tiers"] = [
                tier.strip().upper()
                for group in tiers
                for tier in group.split(",")
                if tier.strip()
            ] or None
        elif key == "paper enrich":
            if not (v("do_ocr") or v("do_embed") or v("refresh_text_flag")):
                fail("specify --ocr, --embed, or --refresh-text")
            if sum(bool(x) for x in (paper_id, v("all_missing"), v("do_all"))) != 1:
                fail("specify exactly one of --id <id>, --all-missing, or --all")
        elif bool(paper_id) == bool(v("do_all")):
            fail("specify exactly one of --id, --all")
        if paper_id:
            req = _pack_request(spec, values)
            body = req.pop("json", {})
            for selector in ("ids", "all", "all_missing", "limit"):
                body.pop(selector, None)
            if body:
                req["json"] = body
            req["path"] = _SINGLE_PAPER_ROUTES[key].format(id=paper_id)
            return req, False

    req = _pack_request(spec, values)
    if key == "paper cite":
        req["json"].setdefault("type", "cites")
        req["json"]["properties"] = {"context": v("context")} if v("context") else {}
    elif key == "book set-cover":
        name, data, _ = req["files"]["file"]
        mime = "image/png" if Path(name).suffix.lower() == ".png" else "image/jpeg"
        req["files"]["file"] = (name, data, mime)
    return req, spec.route.response == "stream"


def _stream_result(client, spec: CommandSpec, req: dict, key: str):
    result = None
    render = spec.render
    for event in client._request_stream(**req):
        if event.get("type") == "result":
            result = {k: v for k, v in event.items() if k != "type"}
        elif (
            event.get("type") == render.info_event
            and render.info_template
            and render.info_dest != "none"
        ):
            info = event
            if key in {"paper verify", "paper fetch-pdf"}:
                info = {
                    **event,
                    "citekey": event.get("citekey") or (event.get("id") or "")[:8],
                    "source": event.get("source") or "-",
                }
            elif key == "paper cites extract":
                info = {**event, "id": event["id"][:8]}
            click.echo(
                render.info_template.format(**info), err=render.info_dest == "stderr"
            )
    if result is None and key.startswith("paper ") and render.result_empty is None:
        return {}  # Legacy bulk commands emitted an empty object without a terminal event.
    return result


def _json_result(client, req: dict, key: str, values: dict[str, Any]):
    from ansa_cli.client import ClientError

    try:
        return client._request(**req)
    except ClientError as e:
        if not (
            key == "paper import"
            and values.get("bib_path")
            and e.status == 400
            and e.detail == "provide exactly one of: pdf upload, doi, arxiv"
        ):
            raise
        # This exact validation error predates BibTeX uploads; it is raised
        # before mutating anything. Preserve the legacy client-side importer.
        from dataclasses import asdict

        try:
            from ansa_papers.importers import import_bibtex
        except ImportError:
            raise e from None
        summary = import_bibtex(
            client, values["bib_path"], provenance=values["provenance"]
        )
        return {"paper_id": next(iter(summary.paper_ids), None), **asdict(summary)}


def build_command(spec: CommandSpec):
    """Create a Click command that dispatches the same way on every backend."""
    from ansa_cli.main import (
        _client_ctx,
        _handle,
        db_option,
        pretty_option,
        socket_option,
    )

    key = _command_key(spec)
    spec = _compatible_spec(spec, key)

    @click.pass_context
    def callback(ctx, **values):
        req, stream = _cli_request(spec, key, values)
        db_url = values.get("db_url")
        if key == "paper extract" and db_url is None:
            db_url = "sqlite:///:memory:"  # Extraction needs no persistent graph.
        client = _client_ctx(ctx, values.get("socket_path"), db_url)
        if stream:
            payload = _handle(lambda: _stream_result(client, spec, req, key))
        else:
            payload = _handle(lambda: _json_result(client, req, key, values))

        if key == "paper scratchpad":
            if values.get("edit"):
                edited = click.edit(text=payload["body"], require_save=True)
                if edited is None:
                    click.echo("(unchanged)", err=True)
                else:
                    _handle(
                        lambda: client._request(
                            "PUT", req["path"], json={"body": edited}
                        )
                    )
            elif req["method"] == "GET":
                click.echo(payload["body"], nl=False)
            return
        if key == "book text":
            click.echo(payload["text"])
            return
        if key == "paper extract":
            payload = {"path": values["pdf_path"], **payload}
        if key == "note ls" and values.get("target") and values.get("limit"):
            payload = payload[: values["limit"]]
        if values.get("brief"):
            payload = _brief(payload)
        _render_result(spec, payload, pretty=bool(values.get("pretty")))

    func = callback
    # Decorators apply bottom-up; we apply ambient options first so they
    # appear last in --help.
    func = socket_option(func)
    func = db_option(func)
    func = pretty_option(func)
    if any(a.name == "fields" for a in spec.args) and not any(a.name == "brief" for a in spec.args):
        func = click.option(
            "--brief", is_flag=True,
            help="Flatten node properties alongside id and type; omit timestamps and provenance.",
        )(func)

    # Then attach spec args in reverse so they appear in declared order.
    for arg in reversed(spec.args):
        func = _arg_to_click(arg)(func)

    cmd = click.command(
        name=spec.name,
        help=spec.help,
        short_help=spec.short_help,
    )(func)
    return cmd


def build_group(name: str, specs: list[CommandSpec]) -> click.Group:
    """Expose a plugin's generated group to legacy CLI registration hooks."""
    root = click.Group()
    install_dynamic_commands(root, specs)
    return root.commands[name]


def install_dynamic_commands(
    cli: click.Group,
    specs: list[CommandSpec],
) -> None:
    """Install commands derived from `specs` under `cli`.

    Group nesting follows `spec.group_path`. Groups are created on demand.
    If a name collides with an existing static command, the dynamic spec
    wins (the user wanted the remote tree).
    """
    for spec in specs:
        parent: click.Group = cli
        for grp_name in spec.group_path:
            existing = parent.commands.get(grp_name)
            if isinstance(existing, click.Group):
                parent = existing
                continue
            new = click.Group(name=grp_name, help=f"{grp_name} commands.")
            parent.add_command(new)
            parent = new
        parent.add_command(build_command(spec))
