"""`ansa collection ...` CLI subcommands."""

from __future__ import annotations

import json

import click

from ansa_cli.main import (
    _client_ctx,
    _handle,
    db_option,
    pretty_option,
    socket_option,
)


def _emit(obj, pretty: bool) -> None:
    click.echo(json.dumps(obj, indent=2 if pretty else None, default=str))


@click.group()
def collection():
    """Project/theme/reading-list groupings (collections plugin)."""


@collection.command("add")
@socket_option
@db_option
@pretty_option
@click.option("--name", required=True, help="Collection name.")
@click.option("--description", default=None)
@click.option("--status", default=None, help="Free-form status string (e.g. active|archived).")
@click.option("--kind", default=None, help="Free-form kind (e.g. project|theme|reading-list).")
@click.option("--provenance", default=None)
@click.pass_context
def collection_add(ctx, socket_path, db_url, pretty, name, description, status, kind, provenance):
    """Create a collection."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.create_collection(
        name=name, description=description, status=status, kind=kind,
        provenance=provenance,
    ))
    _emit(out, pretty)


@collection.command("ls")
@socket_option
@db_option
@pretty_option
@click.option("--kind", default=None)
@click.option("--status", default=None)
@click.option("--limit", type=int, default=None)
@click.pass_context
def collection_ls(ctx, socket_path, db_url, pretty, kind, status, limit):
    """List collections, optionally filtered by kind/status."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.list_collections(kind=kind, status=status, limit=limit))
    _emit(out, pretty)


@collection.command("show")
@socket_option
@db_option
@pretty_option
@click.argument("coll_id")
@click.pass_context
def collection_show(ctx, socket_path, db_url, pretty, coll_id):
    """Print a collection (metadata + member preview)."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.get_collection(coll_id))
    _emit(out, pretty)


@collection.command("rm")
@socket_option
@db_option
@pretty_option
@click.argument("coll_id")
@click.pass_context
def collection_rm(ctx, socket_path, db_url, pretty, coll_id):
    """Delete a collection (cascades in_collection edges)."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.delete_collection(coll_id))
    _emit(out, pretty)


@collection.command("add-member")
@socket_option
@db_option
@pretty_option
@click.argument("coll_id")
@click.argument("node_id")
@click.option("--role", default=None)
@click.option("--relevance", type=float, default=None)
@click.option("--notes", default=None)
@click.option("--provenance", default=None)
@click.pass_context
def collection_add_member(ctx, socket_path, db_url, pretty, coll_id, node_id, role, relevance, notes, provenance):
    """Add a node to a collection (creates an in_collection edge)."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.add_collection_member(
        coll_id, node_id, role=role, relevance=relevance, notes=notes,
        provenance=provenance,
    ))
    _emit(out, pretty)


@collection.command("rm-member")
@socket_option
@db_option
@pretty_option
@click.argument("coll_id")
@click.argument("node_id")
@click.pass_context
def collection_rm_member(ctx, socket_path, db_url, pretty, coll_id, node_id):
    """Remove a node from a collection."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.remove_collection_member(coll_id, node_id))
    _emit(out, pretty)


@collection.command("members")
@socket_option
@db_option
@pretty_option
@click.argument("coll_id")
@click.option("--type", "type_", default=None, help="Filter members by node type.")
@click.option("--full", is_flag=True,
              help="Include heavy fields (_raw, embedding, text). Default strips them.")
@click.option("--fields", default=None,
              help="Comma-separated property keys to keep (implies a full fetch).")
@click.pass_context
def collection_members(ctx, socket_path, db_url, pretty, coll_id, type_, full, fields):
    """List a collection's members.

    Lean by default: `_raw`, `embedding`, and `text` are stripped. Papers carry
    a 768-float embedding and their full extracted text, so a modest collection
    is otherwise tens of KB per member.
    """
    from ansa_cli.main import _project_fields

    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.list_collection_members(
        coll_id, type=type_, summary=not (full or fields),
    ))
    _project_fields(out, fields)
    _emit(out, pretty)
