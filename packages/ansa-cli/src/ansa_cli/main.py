"""The `ansa` CLI entry point.

Verb-noun shape (`ansa <noun> <verb>`), JSON output by default, --pretty for
humans. The CLI talks to the `ansa-api` daemon over HTTP — by default a
Unix socket; falls back to an in-process app when no socket is reachable.

Plugins extend the CLI by registering subcommands via
`ansa_register_cli_commands`. Plugin commands receive a `Client` from the
Click context, not a `Graph`.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import click
import httpx
import yaml

from ansa_cli.client import Client, ClientError, NoBackendError, resolve_client

DEFAULT_DB_URL = os.environ.get("ANSA_DB_URL", "sqlite:///graph.db")


# ---- output helpers ----------------------------------------------------

def emit(obj, pretty: bool = False) -> None:
    """Print `obj` as JSON: indented for a terminal (or --pretty), compact
    when piped or captured by an agent. Non-ASCII stays unescaped."""
    indent = 2 if pretty or sys.stdout.isatty() else None
    click.echo(json.dumps(obj, indent=indent, ensure_ascii=False, default=str))


def fail(msg, code: int = 1, *, status: int | None = None) -> None:
    """Print `{"error": msg[, "status": status]}` to stderr and exit.

    `msg` may be any JSON value: a daemon's structured validation detail
    stays a list/object instead of being flattened into a string.
    """
    err = {"error": msg} if status is None else {"error": msg, "status": status}
    click.echo(json.dumps(err, default=str), err=True)
    sys.exit(code)


def parse_props(raw: str | None, *, label: str = "--props") -> dict:
    """Parse an object-valued CLI option into a mapping.

    Accepts JSON/YAML text, `@PATH` to read a file, or `-` to read stdin —
    real property blobs are large enough to hit argv limits. Raises
    `click.UsageError` on bad syntax or a non-mapping result, so the failure
    surfaces client-side instead of as a server validation error.

    Shared with the dynamic remote CLI's `body_structured` bind so both
    surfaces accept exactly the same input.
    """
    if raw == "-":
        raw = sys.stdin.read()
    elif isinstance(raw, str) and raw.startswith("@"):
        raw = Path(raw[1:]).read_text(encoding="utf-8")
    try:
        parsed = yaml.safe_load(raw) if raw else None
    except yaml.YAMLError as e:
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
    """Run `call` (a thunk) and surface ClientError as `fail`."""
    try:
        return call()
    except ClientError as e:
        fail(e.detail, code=2 if e.status == 404 else 1, status=e.status)


# ---- common options ----------------------------------------------------

socket_option = click.option(
    "--socket", "socket_path",
    default=None,
    envvar="ANSA_SOCKET",
    help="Path to the ansa daemon's Unix socket. Falls back to in-process if absent.",
)
db_option = click.option(
    "--db", "db_url",
    default=None,
    envvar="ANSA_DB_URL",
    help="Database URL for in-process mode when no remote or socket is in "
         "use. Default: ./graph.db, if it exists.",
)
pretty_option = click.option("--pretty", is_flag=True, help="Pretty-print JSON output.")


# ---- top-level group ---------------------------------------------------

class _AnsaGroup(click.Group):
    """Root group that installs its subcommands on first use.

    When `--remote NAME` (or `ANSA_REMOTE` / `remotes.yaml` default) is in
    effect, we peek for the remote before delegating to Click's option
    parser, fetch `GET /api/commands`, and install the daemon's command
    tree on this group. This must happen before Click handles `--help`
    (an eager option), so the dynamic commands show up in help output too.

    The locally-installed plugins' static commands cost ~0.7 s of imports,
    so remote mode loads them only when argv does not name a spec-backed
    command (a static-only command such as `note edit`, or group help).
    Local mode, and a remote whose commands are unavailable, always loads
    them.
    """

    def parse_args(self, ctx, args):
        if "--version" not in args:
            try:
                self._install_commands(args)
            except Exception:
                # Never let a bad remote tree break the static CLI.
                _install_plugin_commands()
        return super().parse_args(ctx, args)

    def invoke(self, ctx):
        try:
            return super().invoke(ctx)
        except httpx.TransportError as e:
            try:
                url = str(e.request.url)
            except RuntimeError:
                url = "the ansa daemon"
            fail(f"request to {url} failed ({type(e).__name__}: {e})")

    def _install_commands(self, args):
        from ansa_cli.dynamic import install_dynamic_commands

        specs = _remote_specs(_peek_remote(args))
        if specs:
            install_dynamic_commands(self, specs)
            if _names_a_command(self, args):
                return
        _install_plugin_commands()
        if specs:
            # Static plugin groups just replaced the dynamic ones; merge
            # the specs back over them (dynamic wins on a name collision).
            install_dynamic_commands(self, specs)


def _remote_specs(remote: str | None):
    """The remote's CommandSpecs, or None when there's no remote or no specs.

    Never raises: a failed fetch must not break the static CLI.
    """
    if not remote:
        return None
    try:
        from ansa_cli import remotes as r
        from ansa_cli.dynamic import fetch_commands

        return fetch_commands(r.resolve_remote_url(remote), remote_name=remote)
    except Exception:
        return None


def _names_a_command(group: click.Group, args: list[str]) -> bool:
    """True when argv's leading words walk `group`'s tree to a leaf command."""
    node: click.Command | None = group
    tokens = iter(args)
    for tok in tokens:
        if tok == "--remote":
            next(tokens, None)
            continue
        if tok.startswith("--remote="):
            continue
        if tok.startswith("-") or not isinstance(node, click.Group):
            break
        node = node.commands.get(tok)
        if node is None:
            return False
    return not isinstance(node, click.Group)


def _peek_remote(args: list[str]) -> str | None:
    """Best-effort lookup of the active remote name without parsing.

    Checks --remote/--remote= in argv, ANSA_REMOTE env var, then
    remotes.yaml's default. Returns None when local-mode is in effect.
    """
    for i, tok in enumerate(args):
        if tok == "--remote" and i + 1 < len(args):
            return args[i + 1]
        if tok.startswith("--remote="):
            return tok.split("=", 1)[1]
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
    "--remote", "remote_name",
    default=None,
    envvar="ANSA_REMOTE",
    help="Named remote from ~/.config/ansa/remotes.yaml (overrides --socket).",
)
@click.pass_context
def cli(ctx: click.Context, remote_name: str | None):
    """ANSA-KG: a minimal, plugin-extensible knowledge-graph tool."""
    ctx.ensure_object(dict)
    ctx.obj["remote"] = remote_name


def _client_ctx(ctx: click.Context, socket_path: str | None, db_url: str | None) -> Client:
    """Build a Client and register its cleanup on the Click context.

    Plugin subcommands can call `get_client(ctx)` to obtain it.
    """
    remote = (ctx.obj or {}).get("remote") if ctx.obj else None
    from ansa_cli.remotes import UnknownRemoteError

    try:
        cm = resolve_client(socket=socket_path, db_url=db_url, remote=remote)
        client = ctx.with_resource(cm)
    except (UnknownRemoteError, NoBackendError) as e:
        fail(str(e))
    ctx.obj["client"] = client
    return client


def get_client(ctx: click.Context) -> Client:
    """Used by plugin subcommands to fetch the active Client."""
    if ctx.obj is None or "client" not in ctx.obj:
        raise click.UsageError("no client on context — call from inside a CLI command")
    return ctx.obj["client"]


# ---- node group --------------------------------------------------------

@cli.group()
def node():
    """CRUD on nodes."""


@node.command("add")
@socket_option
@db_option
@pretty_option
@click.option("--type", "ntype", required=True, help="Node type.")
@click.option("--props", default="{}", help="Properties as JSON or YAML.")
@click.option("--provenance", default="manual", show_default=True)
@click.pass_context
def node_add(ctx, socket_path, db_url, pretty, ntype, props, provenance):
    """Create a node."""
    properties = parse_props(props)
    client = _client_ctx(ctx, socket_path, db_url)
    n = _handle(lambda: client.add_node(type=ntype, properties=properties, provenance=provenance))
    emit(n, pretty)


@node.command("get")
@socket_option
@db_option
@pretty_option
@click.argument("node_id")
@click.option("--full", is_flag=True,
              help="Include heavy fields (_raw, embedding, text). Default strips them.")
@click.option("--fields", default=None,
              help="Comma-separated property keys to keep (implies a full fetch).")
@click.pass_context
def node_get(ctx, socket_path, db_url, pretty, node_id, full, fields):
    """Fetch a node by id.

    Lean by default: `_raw`, `embedding`, and `text` are stripped.
    """
    client = _client_ctx(ctx, socket_path, db_url)
    n = _handle(lambda: client.get_node(
        node_id, summary=not (full or fields), fields=fields,
    ))
    emit(n, pretty)


@node.command("list")
@socket_option
@db_option
@pretty_option
@click.option("--type", "ntype", default=None, help="Filter by type.")
@click.option("--limit", default=None, type=int)
@click.option("--full", is_flag=True,
              help="Include heavy fields (_raw, embedding, text). Default strips them.")
@click.option("--fields", default=None,
              help="Comma-separated property keys to keep (implies a full fetch).")
@click.pass_context
def node_list(ctx, socket_path, db_url, pretty, ntype, limit, full, fields):
    """List nodes.

    Lean by default: the bulky `_raw`, `embedding`, and `text` properties are
    stripped. Use --full to keep everything, or --fields to project to a
    specific set of property keys.
    """
    client = _client_ctx(ctx, socket_path, db_url)
    want_summary = not (full or fields)
    out = _handle(lambda: client.list_nodes(
        type=ntype, limit=limit, summary=want_summary, fields=fields,
    ))
    emit(out, pretty)


@node.command("update")
@socket_option
@db_option
@pretty_option
@click.argument("node_id")
@click.option("--props", required=True, help="Replacement properties (JSON/YAML).")
@click.option("--provenance", default=None)
@click.pass_context
def node_update(ctx, socket_path, db_url, pretty, node_id, props, provenance):
    """Replace a node's properties."""
    properties = parse_props(props)
    client = _client_ctx(ctx, socket_path, db_url)
    n = _handle(lambda: client.update_node(node_id, properties=properties, provenance=provenance))
    emit(n, pretty)


@node.command("rm")
@socket_option
@db_option
@click.argument("node_id")
@click.pass_context
def node_rm(ctx, socket_path, db_url, node_id):
    """Delete a node."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.delete_node(node_id))
    emit(out)


# ---- orphans group -----------------------------------------------------

@cli.group()
def orphans():
    """Find/prune nodes with no anchor edge."""


def _orphan_options(f):
    f = click.option(
        "--direction", required=True,
        type=click.Choice(["incoming", "outgoing"]),
        help="Direction the anchor edge would attach to the node.",
    )(f)
    f = click.option(
        "--edge", "edge_type", required=True,
        help="Anchor edge type (e.g. authored_by).",
    )(f)
    f = click.option(
        "--type", "ntype", required=True,
        help="Node type to scan (e.g. author).",
    )(f)
    return f


@orphans.command("list")
@socket_option
@db_option
@pretty_option
@_orphan_options
@click.option("--limit", default=None, type=int)
@click.pass_context
def orphans_list(ctx, socket_path, db_url, pretty, ntype, edge_type, direction, limit):
    """List orphan nodes."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.find_orphans(
        type=ntype, edge=edge_type, direction=direction, limit=limit,
    ))
    emit(out, pretty)


@orphans.command("prune")
@socket_option
@db_option
@_orphan_options
@click.option("--yes", is_flag=True, help="Skip confirmation prompt.")
@click.pass_context
def orphans_prune(ctx, socket_path, db_url, ntype, edge_type, direction, yes):
    """Delete orphan nodes (with confirmation)."""
    client = _client_ctx(ctx, socket_path, db_url)
    orphan_list = _handle(lambda: client.find_orphans(
        type=ntype, edge=edge_type, direction=direction,
    ))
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


# ---- storage group -----------------------------------------------------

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
    if not prune:
        out = _handle(lambda: client.storage_gc(prune=False))
        emit(out, pretty)
        return
    preview = _handle(lambda: client.storage_gc(prune=False))
    orphans = preview.get("orphans", [])
    if not orphans:
        click.echo("No orphaned files found.")
        return
    click.echo(f"Found {len(orphans)} orphaned file(s).")
    if not yes:
        click.confirm(
            f"Delete {len(orphans)} file(s)? This cannot be undone.", abort=True,
        )
    out = _handle(lambda: client.storage_gc(prune=True))
    emit(out, pretty)


# ---- edge group --------------------------------------------------------

@cli.group()
def edge():
    """CRUD on edges."""


@edge.command("add")
@socket_option
@db_option
@pretty_option
@click.option("--source", required=True)
@click.option("--target", required=True)
@click.option("--type", "etype", required=True)
@click.option("--props", default="{}")
@click.option("--provenance", default="manual", show_default=True)
@click.pass_context
def edge_add(ctx, socket_path, db_url, pretty, source, target, etype, props, provenance):
    """Create an edge."""
    properties = parse_props(props)
    client = _client_ctx(ctx, socket_path, db_url)
    e = _handle(lambda: client.add_edge(
        source=source, target=target, type=etype, properties=properties, provenance=provenance,
    ))
    emit(e, pretty)


@edge.command("list")
@socket_option
@db_option
@pretty_option
@click.option("--source", default=None)
@click.option("--target", default=None)
@click.option("--type", "etype", default=None)
@click.option("--limit", default=None, type=int)
@click.pass_context
def edge_list(ctx, socket_path, db_url, pretty, source, target, etype, limit):
    """List edges."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.list_edges(
        source=source, target=target, type=etype, limit=limit,
    ))
    emit(out, pretty)


@edge.command("rm")
@socket_option
@db_option
@click.argument("edge_id")
@click.pass_context
def edge_rm(ctx, socket_path, db_url, edge_id):
    """Delete an edge."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.delete_edge(edge_id))
    emit(out)


# ---- query group -------------------------------------------------------

@cli.group()
def query():
    """Run queries."""


@query.command("run")
@socket_option
@db_option
@pretty_option
@click.option("--inline", "inline_yaml", default=None, help="Inline YAML query spec.")
@click.option("--file", "file_path", default=None, help="Path to YAML query file.")
@click.option("--full", is_flag=True,
              help="Include heavy fields (_raw, embedding, text). Default strips them.")
@click.option("--fields", default=None,
              help="Comma-separated property keys to keep (implies a full fetch).")
@click.pass_context
def query_run(ctx, socket_path, db_url, pretty, inline_yaml, file_path, full, fields):
    """Execute a query spec.

    Lean by default: `_raw`, `embedding`, and `text` are stripped.
    """
    if not inline_yaml and not file_path:
        fail("--inline or --file required")
    if inline_yaml and file_path:
        fail("--inline and --file are mutually exclusive")
    if file_path:
        spec = yaml.safe_load(Path(file_path).read_text())
    else:
        spec = yaml.safe_load(inline_yaml)
    if not isinstance(spec, dict):
        fail("query spec must be a YAML mapping")
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.query(
        spec, summary=not (full or fields), fields=fields,
    ))
    emit(out, pretty)


# ---- neighbors ---------------------------------------------------------

@cli.command("neighbors")
@socket_option
@db_option
@pretty_option
@click.argument("node_id")
@click.option("--edge", "edge_type", default=None)
@click.option("--direction", default="both", type=click.Choice(["out", "in", "both"]))
@click.option("--full", is_flag=True,
              help="Include heavy fields (_raw, embedding, text). Default strips them.")
@click.option("--fields", default=None,
              help="Comma-separated property keys to keep (implies a full fetch).")
@click.pass_context
def neighbors(ctx, socket_path, db_url, pretty, node_id, edge_type, direction,
              full, fields):
    """List neighbors of a node (one hop).

    Lean by default: `_raw`, `embedding`, and `text` are stripped.
    """
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.neighbors(
        node_id, edge_type=edge_type, direction=direction,
        summary=not (full or fields), fields=fields,
    ))
    emit(out, pretty)


# ---- type group --------------------------------------------------------

@cli.group(name="type")
def type_():
    """Inspect registered types."""


@type_.command("list")
@socket_option
@db_option
@pretty_option
@click.pass_context
def type_list(ctx, socket_path, db_url, pretty):
    """List all registered node and edge types."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.list_types())
    emit(out, pretty)


@type_.command("show")
@socket_option
@db_option
@pretty_option
@click.argument("name")
@click.option("--kind", default="node", type=click.Choice(["node", "edge"]))
@click.pass_context
def type_show(ctx, socket_path, db_url, pretty, name, kind):
    """Show a type definition."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.show_type(name, kind=kind))
    emit(out, pretty)


# ---- plugin group ------------------------------------------------------

@cli.group()
def plugin():
    """Plugin management."""


@plugin.command("list")
@socket_option
@db_option
@pretty_option
@click.pass_context
def plugin_list(ctx, socket_path, db_url, pretty):
    """List installed plugins."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.list_plugins())
    emit(out, pretty)


# ---- search / fts -----------------------------------------------------

@cli.command("search")
@socket_option
@db_option
@pretty_option
@click.argument("query")
@click.option("--type", "ntype", default=None, help="Restrict to a node type.")
@click.option("--limit", default=50, type=int, show_default=True)
@click.option(
    "--author",
    "authors",
    multiple=True,
    help=(
        "Restrict to papers with a matching author (case-insensitive, "
        "substring tokenized by FTS). Multiple --author flags AND together."
    ),
)
@click.pass_context
def search(ctx, socket_path, db_url, pretty, query, ntype, limit, authors):
    """Full-text search over indexed nodes (currently: papers)."""
    client = _client_ctx(ctx, socket_path, db_url)
    auth_list = list(authors) if authors else None
    out = _handle(
        lambda: client.search(query, type=ntype, limit=limit, authors=auth_list),
    )
    emit(out, pretty)


@cli.group()
def fts():
    """Full-text-search index admin."""


@fts.command("rebuild")
@socket_option
@db_option
@pretty_option
@click.pass_context
def fts_rebuild(ctx, socket_path, db_url, pretty):
    """Rebuild the FTS index from current node state."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.rebuild_fts())
    emit(out, pretty)


@fts.command("status")
@socket_option
@db_option
@pretty_option
@click.pass_context
def fts_status(ctx, socket_path, db_url, pretty):
    """Report FTS index health (indexed rows vs indexable nodes, staleness)."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.fts_status())
    emit(out, pretty)


# ---- db group ---------------------------------------------------------

@cli.group()
def db():
    """Database schema management (alembic)."""


@db.command("migrate")
@click.option("--db", "db_url", default=DEFAULT_DB_URL, envvar="ANSA_DB_URL",
              show_default=True, help="Database URL to upgrade.")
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
@click.option("--autogenerate", is_flag=True, default=False,
              help="Use autogenerate (compares metadata to a live DB).")
@click.option("--db", "db_url", default=DEFAULT_DB_URL, envvar="ANSA_DB_URL",
              show_default=True, help="DB to compare against (autogenerate only).")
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


# ---- ansa connect (named remotes) -------------------------------------

@cli.group("connect", invoke_without_command=True)
@click.option("--list", "list_", is_flag=True, help="List configured remotes.")
@click.option("--use", "use_name", default=None, help="Set the default remote.")
@click.option("--clear", is_flag=True, help="Remove the remotes config file.")
@click.pass_context
def connect(ctx, list_, use_name, clear):
    """Manage named ansa daemon remotes."""
    from ansa_cli import remotes as r

    if ctx.invoked_subcommand is not None:
        # Subcommand handles its own work; ignore option flags here.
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
    if list_ or (not ctx.invoked_subcommand):
        data = r.load_remotes()
        emit({"default": data.get("default"), "remotes": data.get("remotes", {})})
        return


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


# ---- ansa serve --------------------------------------------------------

@cli.command("serve")
@click.option("--socket", "socket_path", default=None,
              help="Bind to this Unix socket. Default: $XDG_RUNTIME_DIR/ansa/ansa.sock.")
@click.option("--host", default=None,
              help="Bind to this TCP host. Omit to skip TCP binding.")
@click.option("--port", default=7327, type=int, show_default=True)
@click.option("--db", "db_url", default=DEFAULT_DB_URL, envvar="ANSA_DB_URL", show_default=True)
@click.option("--log-level", default="info", show_default=True)
def serve(socket_path, host, port, db_url, log_level):
    """Run the ansa-api daemon."""
    from ansa_api.server import run

    run(db_url=db_url, socket=socket_path, host=host, port=port, log_level=log_level)


# ---- plugin-registered commands ---------------------------------------
# Plugins extend the CLI. `_AnsaGroup.parse_args` installs them (once) before
# Click resolves the command, so `ansa --help` reflects everything available.
# Plugin commands fetch the Client from the Click context.

_static_plugins_installed = False


def _install_plugin_commands() -> None:
    global _static_plugins_installed
    if _static_plugins_installed:
        return
    _static_plugins_installed = True
    try:
        from ansa_core.plugins import PluginHost

        host = PluginHost()
        host.discover()
        host.call_register_cli_commands(cli=cli)
    except Exception:
        # Plugin-import failures must not break the base CLI. The error
        # surfaces when the user invokes that plugin's commands.
        pass
