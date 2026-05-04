"""The `ansa` CLI entry point.

Verb-noun shape (`ansa <noun> <verb>`), JSON output by default, --pretty for
humans. Plugins extend the CLI by registering their own subcommands via
`ansa_register_cli_commands`.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from uuid import UUID

import click
import yaml
from pydantic import BaseModel

from ansa_core import Graph

DEFAULT_DB_URL = os.environ.get("ANSA_DB_URL", "sqlite:///graph.db")


# ---- output helpers ----------------------------------------------------

def _serialize(obj):
    if isinstance(obj, BaseModel):
        return obj.model_dump(mode="json")
    if isinstance(obj, list):
        return [_serialize(o) for o in obj]
    if isinstance(obj, tuple):
        return [_serialize(o) for o in obj]
    if isinstance(obj, UUID):
        return str(obj)
    return obj


def emit(obj, pretty: bool = False) -> None:
    data = _serialize(obj)
    if pretty:
        click.echo(json.dumps(data, indent=2, default=str))
    else:
        click.echo(json.dumps(data, default=str))


def fail(msg: str, code: int = 1) -> None:
    click.echo(json.dumps({"error": msg}), err=True)
    sys.exit(code)


# ---- common options ----------------------------------------------------

db_option = click.option(
    "--db", "db_url",
    default=DEFAULT_DB_URL,
    show_default=True,
    envvar="ANSA_DB_URL",
    help="Database URL (SQLAlchemy syntax).",
)
pretty_option = click.option("--pretty", is_flag=True, help="Pretty-print JSON output.")


def _graph(db_url: str) -> Graph:
    return Graph.open(db_url)


# ---- top-level group ---------------------------------------------------

@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option()
def cli():
    """ANSA-KG: a minimal, plugin-extensible knowledge-graph tool."""


# ---- node group --------------------------------------------------------

@cli.group()
def node():
    """CRUD on nodes."""


@node.command("add")
@db_option
@pretty_option
@click.option("--type", "ntype", required=True, help="Node type.")
@click.option("--props", default="{}", help="Properties as JSON or YAML.")
@click.option("--provenance", default="manual", show_default=True)
def node_add(db_url, pretty, ntype, props, provenance):
    """Create a node."""
    try:
        properties = yaml.safe_load(props) or {}
    except yaml.YAMLError as e:
        fail(f"invalid --props: {e}")
    g = _graph(db_url)
    try:
        n = g.add_node(ntype, properties, provenance=provenance)
    except Exception as e:
        fail(str(e))
    emit(n, pretty)


@node.command("get")
@db_option
@pretty_option
@click.argument("node_id")
def node_get(db_url, pretty, node_id):
    """Fetch a node by id."""
    g = _graph(db_url)
    n = g.get_node(UUID(node_id))
    if n is None:
        fail(f"node {node_id} not found", code=2)
    emit(n, pretty)


@node.command("list")
@db_option
@pretty_option
@click.option("--type", "ntype", default=None, help="Filter by type.")
@click.option("--limit", default=None, type=int)
def node_list(db_url, pretty, ntype, limit):
    """List nodes."""
    g = _graph(db_url)
    emit(g.list_nodes(type=ntype, limit=limit), pretty)


@node.command("update")
@db_option
@pretty_option
@click.argument("node_id")
@click.option("--props", required=True, help="Replacement properties (JSON/YAML).")
@click.option("--provenance", default=None)
def node_update(db_url, pretty, node_id, props, provenance):
    """Replace a node's properties."""
    g = _graph(db_url)
    n = g.get_node(UUID(node_id))
    if n is None:
        fail(f"node {node_id} not found", code=2)
    try:
        n.properties = yaml.safe_load(props) or {}
    except yaml.YAMLError as e:
        fail(f"invalid --props: {e}")
    if provenance is not None:
        n.provenance = provenance
    try:
        n = g.update_node(n)
    except Exception as e:
        fail(str(e))
    emit(n, pretty)


@node.command("rm")
@db_option
@click.argument("node_id")
def node_rm(db_url, node_id):
    """Delete a node."""
    g = _graph(db_url)
    ok = g.delete_node(UUID(node_id))
    emit({"deleted": ok})


# ---- edge group --------------------------------------------------------

@cli.group()
def edge():
    """CRUD on edges."""


@edge.command("add")
@db_option
@pretty_option
@click.option("--source", required=True)
@click.option("--target", required=True)
@click.option("--type", "etype", required=True)
@click.option("--props", default="{}")
@click.option("--provenance", default="manual", show_default=True)
def edge_add(db_url, pretty, source, target, etype, props, provenance):
    """Create an edge."""
    try:
        properties = yaml.safe_load(props) or {}
    except yaml.YAMLError as e:
        fail(f"invalid --props: {e}")
    g = _graph(db_url)
    try:
        e = g.add_edge(UUID(source), UUID(target), etype, properties, provenance=provenance)
    except Exception as ex:
        fail(str(ex))
    emit(e, pretty)


@edge.command("list")
@db_option
@pretty_option
@click.option("--source", default=None)
@click.option("--target", default=None)
@click.option("--type", "etype", default=None)
@click.option("--limit", default=None, type=int)
def edge_list(db_url, pretty, source, target, etype, limit):
    """List edges."""
    g = _graph(db_url)
    emit(
        g.list_edges(
            source=UUID(source) if source else None,
            target=UUID(target) if target else None,
            type=etype,
            limit=limit,
        ),
        pretty,
    )


@edge.command("rm")
@db_option
@click.argument("edge_id")
def edge_rm(db_url, edge_id):
    """Delete an edge."""
    g = _graph(db_url)
    ok = g.delete_edge(UUID(edge_id))
    emit({"deleted": ok})


# ---- query group -------------------------------------------------------

@cli.group()
def query():
    """Run queries."""


@query.command("run")
@db_option
@pretty_option
@click.option("--inline", "inline_yaml", default=None, help="Inline YAML query spec.")
@click.option("--file", "file_path", default=None, help="Path to YAML query file.")
def query_run(db_url, pretty, inline_yaml, file_path):
    """Execute a query spec."""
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
    g = _graph(db_url)
    try:
        emit(g.query(spec), pretty)
    except Exception as e:
        fail(str(e))


# ---- neighbors ---------------------------------------------------------

@cli.command("neighbors")
@db_option
@pretty_option
@click.argument("node_id")
@click.option("--edge", "edge_type", default=None)
@click.option("--direction", default="both", type=click.Choice(["out", "in", "both"]))
def neighbors(db_url, pretty, node_id, edge_type, direction):
    """List neighbors of a node (one hop)."""
    g = _graph(db_url)
    pairs = g.neighbors(UUID(node_id), edge_type=edge_type, direction=direction)
    out = [{"edge": _serialize(e), "node": _serialize(n)} for e, n in pairs]
    emit(out, pretty)


# ---- type group --------------------------------------------------------

@cli.group(name="type")
def type_():
    """Inspect registered types."""


@type_.command("list")
@db_option
@pretty_option
def type_list(db_url, pretty):
    """List all registered node and edge types."""
    g = _graph(db_url)
    out = {
        "nodes": [t.name for t in g.types.node_types()],
        "edges": [t.name for t in g.types.edge_types()],
    }
    emit(out, pretty)


@type_.command("show")
@db_option
@pretty_option
@click.argument("name")
@click.option("--kind", default="node", type=click.Choice(["node", "edge"]))
def type_show(db_url, pretty, name, kind):
    """Show a type definition."""
    g = _graph(db_url)
    td = g.types.get_node_type(name) if kind == "node" else g.types.get_edge_type(name)
    if td is None:
        fail(f"{kind} type {name!r} not registered", code=2)
    out = {
        "name": td.name,
        "kind": td.kind,
        "extends": td.extends,
        "fields": {
            f.name: {
                "type": f.type_spec,
                "required": f.required,
                "unique": f.unique,
                "managed_by": f.managed_by,
            }
            for f in td.fields.values()
        },
        "valid_source_types": td.valid_source_types,
        "valid_target_types": td.valid_target_types,
    }
    emit(out, pretty)


# ---- plugin group ------------------------------------------------------

@cli.group()
def plugin():
    """Plugin management."""


@plugin.command("list")
@db_option
@pretty_option
def plugin_list(db_url, pretty):
    """List installed plugins."""
    g = _graph(db_url)
    emit([rec.info for rec in g.plugins.records], pretty)


# ---- plugin-registered commands ---------------------------------------
# Plugins extend the CLI. We do this once at module-import time so that
# `ansa --help` reflects everything available. Plugins discover their own
# Graph instance via env var or --db, same as built-ins.

def _install_plugin_commands() -> None:
    from ansa_core.plugins import PluginHost
    host = PluginHost()
    try:
        host.discover()
        host.call_register_cli_commands(cli=cli)
    except Exception:
        # Plugin-import failures must not break the base CLI. The error
        # surfaces when the user invokes that plugin's commands.
        pass


_install_plugin_commands()
