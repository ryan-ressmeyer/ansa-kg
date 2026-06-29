"""`ansa note ...` CLI subcommands."""

from __future__ import annotations

import json
import sys
from pathlib import Path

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


def _resolve_body(body: str | None, body_file: str | None) -> str:
    """Resolve note body text from --body / --body-file.

    Either flag accepts ``-`` to read from stdin. They're mutually
    exclusive; absent both, the body is empty.
    """
    if body is not None and body_file is not None:
        raise click.UsageError("provide at most one of --body / --body-file")
    if body_file is not None:
        if body_file == "-":
            return sys.stdin.read()
        try:
            return Path(body_file).read_text(encoding="utf-8")
        except OSError as e:
            raise click.UsageError(f"cannot read --body-file {body_file!r}: {e}")
    if body is not None:
        return sys.stdin.read() if body == "-" else body
    return ""


@click.group()
def note():
    """Free-form notes attachable to any node (notes plugin)."""


@note.command("add")
@socket_option
@db_option
@pretty_option
@click.option("--title", required=True, help="Note title.")
@click.option("--target", "attach_to", default=None,
              help="Attach the note to this node id via a note_of edge.")
@click.option("--body-file", "body_file", default=None,
              help="Read note body from this file (use '-' for stdin).")
@click.option("--body", "body", default=None,
              help="Note body as a literal string (use '-' for stdin).")
@click.option("--tag", "tags", multiple=True, help="Tag (repeatable).")
@click.option("--provenance", default=None, help="Override default provenance string.")
@click.pass_context
def note_add(ctx, socket_path, db_url, pretty, title, attach_to, body_file, body, tags, provenance):
    """Create a note. With --target, attaches it to a node via note_of."""
    body_text = _resolve_body(body, body_file)
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.create_note(
        title=title, body=body_text, tags=list(tags) or None,
        attach_to=attach_to, provenance=provenance,
    ))
    _emit(out, pretty)


@note.command("ls")
@socket_option
@db_option
@pretty_option
@click.option("--target", default=None,
              help="List notes attached to this target node id.")
@click.option("--limit", type=int, default=None)
@click.pass_context
def note_ls(ctx, socket_path, db_url, pretty, target, limit):
    """List notes. With --target, only notes attached to that node."""
    client = _client_ctx(ctx, socket_path, db_url)
    if target:
        out = _handle(lambda: client.list_notes_for(target))
    else:
        spec: dict = {"type": "note"}
        if limit:
            spec["limit"] = limit
        out = _handle(lambda: client.query(spec))
    _emit(out, pretty)


@note.command("show")
@socket_option
@db_option
@pretty_option
@click.argument("note_id")
@click.pass_context
def note_show(ctx, socket_path, db_url, pretty, note_id):
    """Print a note (metadata + body)."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.get_note(note_id))
    _emit(out, pretty)


@note.command("edit")
@socket_option
@db_option
@click.argument("note_id")
@click.pass_context
def note_edit(ctx, socket_path, db_url, note_id):
    """Open the note body in $EDITOR; PUT on save."""
    client = _client_ctx(ctx, socket_path, db_url)
    current = _handle(lambda: client.get_note(note_id))
    edited = click.edit(text=current["body"], require_save=True)
    if edited is None:
        click.echo("(unchanged)", err=True)
        return
    _handle(lambda: client.update_note(note_id, body=edited))


@note.command("set-body")
@socket_option
@db_option
@pretty_option
@click.argument("note_id")
@click.option("--body-file", "body_file", default=None,
              help="Read replacement body from this file (use '-' for stdin).")
@click.option("--body", "body", default=None,
              help="Replacement body as a literal string (use '-' for stdin).")
@click.pass_context
def note_set_body(ctx, socket_path, db_url, pretty, note_id, body_file, body):
    """Overwrite a note's body non-interactively (no $EDITOR)."""
    if body is None and body_file is None:
        raise click.UsageError("provide one of --body / --body-file")
    body_text = _resolve_body(body, body_file)
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.update_note(note_id, body=body_text))
    _emit(out, pretty)


@note.command("rm")
@socket_option
@db_option
@pretty_option
@click.argument("note_id")
@click.pass_context
def note_rm(ctx, socket_path, db_url, pretty, note_id):
    """Delete a note (node + file + edges)."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.delete_note(note_id))
    _emit(out, pretty)
