"""Dynamic remote CLI.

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
from pathlib import Path
from typing import Any

import click
import httpx
import yaml

from ansa_plugin_sdk import Arg, CommandSpec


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

    with httpx.Client(
        base_url=base_url.rstrip("/"),
        timeout=10.0,
        transport=transport,
    ) as http:
        try:
            r = http.get("/api/commands", headers=headers)
        except httpx.HTTPError as e:
            raise CommandsUnavailable(str(e)) from e

    if r.status_code == 404:
        raise CommandsUnavailable("daemon does not expose /api/commands")
    if r.status_code == 304:
        if cached_commands is None:
            # Server says unchanged but we have nothing — fetch fresh.
            return fetch_commands(
                base_url, remote_name=None, transport=transport,
            )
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
        if val is None and not arg.required:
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
            raw = Path(val).read_text() if arg.bind.target == "body_yaml_file" else val
            try:
                yaml_root_body = yaml.safe_load(raw)
            except yaml.YAMLError as e:
                raise click.UsageError(f"invalid YAML in {label}: {e}") from e
        elif arg.bind.target == "body_structured":
            label = arg.cli_name or ("--" + arg.name.replace("_", "-"))
            if val == "-":
                raw = sys.stdin.read()
            elif isinstance(val, str) and val.startswith("@"):
                raw = Path(val[1:]).read_text(encoding="utf-8")
            else:
                raw = val
            try:
                parsed = yaml.safe_load(raw) if raw else None
            except yaml.YAMLError as e:
                raise click.UsageError(f"invalid {label}: {e}") from e
            if parsed is None:
                parsed = {}
            if not isinstance(parsed, dict):
                raise click.UsageError(
                    f"{label} must be a mapping (JSON object / YAML mapping), "
                    f"got {type(parsed).__name__}",
                )
            body[wire_name] = parsed
        elif arg.bind.target == "body_text_file":
            text = sys.stdin.read() if val == "-" else Path(val).read_text(encoding="utf-8")
            body[wire_name] = text
        elif arg.bind.target == "multipart_field":
            multipart_data[wire_name] = str(_transform(arg, val))
        elif arg.bind.target == "multipart_file_bytes":
            data = Path(val).read_bytes()
            multipart_files[wire_name] = (
                Path(val).name, data, "application/octet-stream",
            )

    out: dict[str, Any] = {"method": spec.route.method, "path": path}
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
    click.echo(json.dumps(payload, indent=2 if pretty else None, default=str))


def build_command(spec: CommandSpec):
    """Create a Click command that dispatches to the spec's HTTP route."""
    from ansa_cli.client import ClientError
    from ansa_cli.main import _client_ctx, fail, _handle

    @click.pass_context
    def callback(ctx, **values):
        pretty = bool(values.get("pretty"))
        socket_path = values.get("socket_path")
        db_url = values.get("db_url") or os.environ.get(
            "ANSA_DB_URL", "sqlite:///graph.db",
        )
        client = _client_ctx(ctx, socket_path, db_url)
        req = _pack_request(spec, values)

        if spec.route.response == "stream":
            kwargs = {k: req[k] for k in ("params", "json", "data", "files") if k in req}
            try:
                events = client._request_stream(
                    req["method"], req["path"], **kwargs,
                )
                result_event: dict | None = None
                for ev in events:
                    etype = ev.get("type")
                    if etype == spec.render.info_event and spec.render.info_template:
                        line = spec.render.info_template.format(**ev)
                        dest = (
                            sys.stderr if spec.render.info_dest == "stderr"
                            else sys.stdout if spec.render.info_dest == "stdout"
                            else None
                        )
                        if dest is not None:
                            click.echo(line, file=dest)
                    elif etype == "result":
                        result_event = ev
            except ClientError as e:
                detail = e.detail
                fail(
                    detail if isinstance(detail, str) else json.dumps(detail),
                    code=2 if e.status == 404 else 1,
                )
                return
            payload = (
                {k: v for k, v in result_event.items() if k != "type"}
                if result_event else None
            )
            _render_result(spec, payload, pretty=pretty)
            return

        # Non-streaming
        kwargs = {k: req[k] for k in ("params", "json", "data", "files") if k in req}
        payload = _handle(lambda: client._request(
            req["method"], req["path"], **kwargs,
        ))
        _render_result(spec, payload, pretty=pretty)

    # Attach ambient --remote/--socket/--db/--pretty options (transparent).
    from ansa_cli.main import db_option, pretty_option, socket_option

    func = callback
    # Decorators apply bottom-up; we apply ambient options first so they
    # appear last in --help.
    func = socket_option(func)
    func = db_option(func)
    func = pretty_option(func)

    # Then attach spec args in reverse so they appear in declared order.
    for arg in reversed(spec.args):
        func = _arg_to_click(arg)(func)

    cmd = click.command(
        name=spec.name, help=spec.help, short_help=spec.short_help,
    )(func)
    return cmd


def install_dynamic_commands(
    cli: click.Group, specs: list[CommandSpec],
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
