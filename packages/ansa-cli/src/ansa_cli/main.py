"""`ansa` CLI entry point and handwritten administrative commands."""

from __future__ import annotations

import json
import logging
import os
import sys
from copy import copy
from pathlib import Path

import click
import httpx
import yaml

from ansa_cli.client import Client, ClientError, NoBackendError, resolve_client

DEFAULT_DB_URL = os.environ.get("ANSA_DB_URL", "sqlite:///graph.db")


def emit(obj, pretty: bool = False) -> None:
    """Print JSON: indented for a terminal (or --pretty), compact when piped."""
    indent = 2 if pretty or sys.stdout.isatty() else None
    click.echo(json.dumps(obj, indent=indent, ensure_ascii=False, default=str))


def fail(msg, code: int = 1, *, status: int | None = None) -> None:
    """Print a JSON error to stderr, preserving structured validation detail."""
    err = {"error": msg} if status is None else {"error": msg, "status": status}
    click.echo(json.dumps(err, default=str), err=True)
    sys.exit(code)


def parse_props(raw: str | None, *, label: str = "--props") -> dict:
    """Parse a JSON/YAML mapping, with `@PATH` and `-` for file/stdin."""
    try:
        if raw == "-":
            raw = sys.stdin.read()
        elif isinstance(raw, str) and raw.startswith("@"):
            raw = Path(raw[1:]).read_text(encoding="utf-8")
        parsed = yaml.safe_load(raw) if raw else None
    except (OSError, UnicodeError, yaml.YAMLError) as e:
        raise click.UsageError(f"invalid {label}: {e}") from e
    if parsed is None:
        return {}
    if not isinstance(parsed, dict):
        raise click.UsageError(
            f"{label} must be a mapping (JSON object / YAML mapping), "
            f"got {type(parsed).__name__}",
        )
    return parsed


def _handle(call):
    try:
        return call()
    except ClientError as e:
        fail(e.detail, code=2 if e.status == 404 else 1, status=e.status)


socket_option = click.option(
    "--socket",
    "socket_path",
    default=None,
    envvar="ANSA_SOCKET",
    help="Path to the ansa daemon's Unix socket. Falls back to in-process if absent.",
)
db_option = click.option(
    "--db",
    "db_url",
    default=None,
    envvar="ANSA_DB_URL",
    help="Database URL for in-process mode when no remote or socket is in "
    "use. Default: ./graph.db, if it exists.",
)
pretty_option = click.option("--pretty", is_flag=True, help="Pretty-print JSON output.")


def _copy_tree(group: click.Group) -> click.Group:
    """Copy mutable group containers without rebuilding leaf commands."""
    tree = copy(group)
    tree.commands = {
        name: _copy_tree(cmd) if isinstance(cmd, click.Group) else cmd
        for name, cmd in group.commands.items()
    }
    return tree


class _AnsaGroup(click.Group):
    """Resolve a fresh command tree before Click handles eager help options."""

    def parse_args(self, ctx, args):
        remote, command_args = _split_remote(args)
        try:
            if command_args[:1] != ["--version"]:
                ctx.meta["ansa.commands"] = self._command_tree(ctx, remote, command_args).commands
            return super().parse_args(ctx, args)
        except BaseException:
            # Click does not enter the root context on eager help or parse errors.
            ctx.close()
            raise

    def get_command(self, ctx, cmd_name):
        return ctx.meta.get("ansa.commands", self.commands).get(cmd_name)

    def list_commands(self, ctx):
        return sorted(ctx.meta.get("ansa.commands", self.commands))

    def invoke(self, ctx):
        try:
            return super().invoke(ctx)
        except httpx.TransportError as e:
            try:
                url = str(e.request.url)
            except RuntimeError:
                url = "the ansa daemon"
            fail(f"request to {url} failed ({type(e).__name__}: {e})")

    def _command_tree(self, ctx, remote, args):
        from ansa_cli.dynamic import install_dynamic_commands

        tree = _copy_tree(self)
        if _names_a_command(tree, args):
            return tree  # Handwritten command: don't contact a remote for discovery.
        specs = _remote_specs(ctx, _active_remote(remote))
        if specs:
            remote_tree = _copy_tree(self)
            try:
                install_dynamic_commands(remote_tree, specs)
            except Exception:
                specs = None  # A bad remote tree must not break the local CLI.
            else:
                if _names_a_command(remote_tree, args):
                    return remote_tree  # No server or local plugin imports on this path.

        from ansa_api.command_specs import core_command_specs
        from ansa_core.plugins import PluginHost

        install_dynamic_commands(tree, core_command_specs())
        host = PluginHost()
        try:
            host.discover()
            for plugin_specs in host.describe_commands().values():
                install_dynamic_commands(tree, plugin_specs)
        except Exception:
            # A broken plugin description must not disable the legacy hook.
            logging.getLogger(__name__).debug("Could not load plugin specs", exc_info=True)
        try:
            host.call_register_cli_commands(cli=tree)
        except Exception:
            logging.getLogger(__name__).debug("Legacy CLI hook failed", exc_info=True)
        if specs:
            # Legacy hooks can register module-global groups. Don't mutate them
            # when layering the remote commands onto this invocation's tree.
            tree = _copy_tree(tree)
            install_dynamic_commands(tree, specs)
        return tree


def _remote_specs(ctx, remote: str | None):
    if not remote:
        return None
    try:
        from ansa_cli import remotes as r
        from ansa_cli.dynamic import fetch_commands

        url = r.resolve_remote_url(remote)
        client = ctx.with_resource(Client.over_http(url))
        ctx.meta["ansa.remote_client"] = client
        return fetch_commands(url, remote_name=remote, client=client)
    except Exception:
        return None


def _names_a_command(group: click.Group, args: list[str]) -> bool:
    """True when argv's leading words walk `group`'s tree to a leaf command."""
    node: click.Command = group
    for tok in args:
        if not isinstance(node, click.Group):
            return True
        node = node.commands.get(tok)
        if node is None:
            return False
    return not isinstance(node, click.Group)


def _split_remote(args: list[str]) -> tuple[str | None, list[str]]:
    """Read root options without confusing them with an argument to a leaf."""
    remote = None
    i = 0
    while i < len(args):
        tok = args[i]
        if tok == "--remote" and i + 1 < len(args):
            remote = args[i + 1]
            i += 2
        elif tok.startswith("--remote="):
            remote = tok.split("=", 1)[1]
            i += 1
        else:
            break
    if args[i : i + 1] == ["--"]:
        i += 1
    return remote, args[i:]


def _active_remote(selected: str | None) -> str | None:
    if selected:
        return selected
    env = os.environ.get("ANSA_REMOTE")
    if env:
        return env
    try:
        from ansa_cli import remotes as r

        return r.default_remote_name()
    except Exception:
        return None


@click.group(cls=_AnsaGroup, context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option()
@click.option(
    "--remote",
    "remote_name",
    default=None,
    envvar="ANSA_REMOTE",
    help="Named remote from ~/.config/ansa/remotes.yaml (overrides --socket).",
)
@click.pass_context
def cli(ctx: click.Context, remote_name: str | None):
    """ANSA-KG: a minimal, plugin-extensible knowledge-graph tool."""
    ctx.obj = {**(ctx.obj or {}), "remote": remote_name}


def _client_ctx(
    ctx: click.Context, socket_path: str | None, db_url: str | None
) -> Client:
    """Build a Client and register its cleanup on the Click context."""
    from ansa_cli.remotes import UnknownRemoteError

    remote = (ctx.obj or {}).get("remote")
    try:
        client = ctx.meta.get("ansa.remote_client") or ctx.with_resource(
            resolve_client(socket=socket_path, db_url=db_url, remote=remote)
        )
    except (UnknownRemoteError, NoBackendError) as e:
        fail(str(e))
    ctx.obj = {**(ctx.obj or {}), "client": client}
    return client


def get_client(ctx: click.Context) -> Client:
    """Used by legacy plugin subcommands to fetch the active Client."""
    if ctx.obj is None or "client" not in ctx.obj:
        raise click.UsageError("no client on context — call from inside a CLI command")
    return ctx.obj["client"]


@cli.group()
def orphans():
    """Find/prune nodes with no anchor edge."""


@orphans.command("prune")
@socket_option
@db_option
@click.option("--type", "ntype", required=True, help="Node type to scan (e.g. author).")
@click.option(
    "--edge", "edge_type", required=True, help="Anchor edge type (e.g. authored_by)."
)
@click.option("--direction", required=True, type=click.Choice(["incoming", "outgoing"]))
@click.option("--yes", is_flag=True, help="Skip confirmation prompt.")
@click.pass_context
def orphans_prune(ctx, socket_path, db_url, ntype, edge_type, direction, yes):
    """Delete orphan nodes (with confirmation)."""
    client = _client_ctx(ctx, socket_path, db_url)
    orphan_list = _handle(
        lambda: client.find_orphans(
            type=ntype,
            edge=edge_type,
            direction=direction,
        )
    )
    if not orphan_list:
        click.echo("No orphans found.")
        return
    click.echo(f"Found {len(orphan_list)} orphan {ntype}(s).")
    if not yes:
        click.confirm(
            f"Delete {len(orphan_list)} node(s)? This cannot be undone.",
            abort=True,
        )
    failed: list[str] = []
    for n in orphan_list:
        nid = n["id"]
        try:
            client.delete_node(nid)
        except Exception as e:  # noqa: BLE001
            failed.append(f"{nid[:8]}: {e}")
    deleted = len(orphan_list) - len(failed)
    click.echo(f"Deleted {deleted} node(s).")
    if failed:
        click.echo("Failures:\n  " + "\n  ".join(failed), err=True)


@cli.group()
def storage():
    """Manage plugin-owned storage files."""


@storage.command("gc")
@socket_option
@db_option
@pretty_option
@click.option("--prune", is_flag=True, help="Remove orphaned files (default: dry-run).")
@click.option("--yes", is_flag=True, help="Skip confirmation when pruning.")
@click.pass_context
def storage_gc(ctx, socket_path, db_url, pretty, prune, yes):
    """List orphaned storage files; --prune to remove them.

    Orphans are storage files no node references. Dry-run by default.
    """
    client = _client_ctx(ctx, socket_path, db_url)
    preview = _handle(lambda: client.storage_gc(prune=False))
    if not prune:
        emit(preview, pretty)
        return
    orphans = preview.get("orphans", [])
    if not orphans:
        click.echo("No orphaned files found.")
        return
    click.echo(f"Found {len(orphans)} orphaned file(s).")
    if not yes:
        click.confirm(
            f"Delete {len(orphans)} file(s)? This cannot be undone.",
            abort=True,
        )
    out = _handle(lambda: client.storage_gc(prune=True))
    emit(out, pretty)


@cli.group()
def db():
    """Database schema management (alembic)."""


@db.command("migrate")
@click.option(
    "--db",
    "db_url",
    default=DEFAULT_DB_URL,
    envvar="ANSA_DB_URL",
    show_default=True,
    help="Database URL to upgrade.",
)
def db_migrate(db_url):
    """Upgrade the schema at --db to head.

    Stamps pre-alembic dev DBs at revision 0001 on first run, then upgrades.
    Downgrades are intentionally not exposed here — invoke `alembic` directly.
    """
    from sqlalchemy import create_engine
    from ansa_core.repository.migrations import upgrade_to_head

    engine = create_engine(db_url, future=True)
    try:
        upgrade_to_head(engine)
    finally:
        engine.dispose()
    emit({"ok": True, "db": db_url})


@db.command("revision")
@click.argument("message")
@click.option(
    "--autogenerate",
    is_flag=True,
    default=False,
    help="Use autogenerate (compares metadata to a live DB).",
)
@click.option(
    "--db",
    "db_url",
    default=DEFAULT_DB_URL,
    envvar="ANSA_DB_URL",
    show_default=True,
    help="DB to compare against (autogenerate only).",
)
def db_revision(message, autogenerate, db_url):
    """Author a new migration (dev-only)."""
    from alembic import command
    from alembic.config import Config
    from ansa_core.repository.migrations import _script_location

    cfg = Config()
    cfg.set_main_option("script_location", _script_location())
    if autogenerate:
        cfg.set_main_option("sqlalchemy.url", db_url)
    command.revision(cfg, message=message, autogenerate=autogenerate)


@cli.group("connect", invoke_without_command=True)
@click.option("--list", "list_", is_flag=True, help="List configured remotes.")
@click.option("--use", "use_name", default=None, help="Set the default remote.")
@click.option("--clear", is_flag=True, help="Remove the remotes config file.")
@click.pass_context
def connect(ctx, list_, use_name, clear):
    """Manage named ansa daemon remotes."""
    from ansa_cli import remotes as r

    if ctx.invoked_subcommand is not None:
        return
    if clear:
        r.clear_remotes()
        emit({"cleared": True})
        return
    if use_name:
        try:
            data = r.set_default(use_name)
        except r.UnknownRemoteError as e:
            fail(str(e))
        emit({"default": data["default"]})
        return
    data = r.load_remotes()
    emit({"default": data.get("default"), "remotes": data.get("remotes", {})})


@connect.command("add")
@click.argument("name")
@click.argument("url")
@click.option("--use", "use_flag", is_flag=True, help="Set this remote as the default.")
def connect_add(name, url, use_flag):
    """Add or update a named remote."""
    from ansa_cli import remotes as r

    data = r.add_remote(name, url, use=use_flag)
    emit({"name": name, "url": url, "default": data["default"]})


@connect.command("remove")
@click.argument("name")
def connect_remove(name):
    """Remove a named remote."""
    from ansa_cli import remotes as r

    data = r.remove_remote(name)
    emit({"removed": name, "default": data["default"]})


@cli.command("serve")
@click.option(
    "--socket",
    "socket_path",
    default=None,
    help="Bind to this Unix socket. Default: $XDG_RUNTIME_DIR/ansa/ansa.sock.",
)
@click.option(
    "--host", default=None, help="Bind to this TCP host. Omit to skip TCP binding."
)
@click.option("--port", default=7327, type=int, show_default=True)
@click.option(
    "--db", "db_url", default=DEFAULT_DB_URL, envvar="ANSA_DB_URL", show_default=True
)
@click.option("--log-level", default="info", show_default=True)
def serve(socket_path, host, port, db_url, log_level):
    """Run the ansa-api daemon."""
    from ansa_api.server import run

    run(db_url=db_url, socket=socket_path, host=host, port=port, log_level=log_level)
