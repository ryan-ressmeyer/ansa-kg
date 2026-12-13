"""Interactive `note edit` and a compatibility export for the note Click group."""

import click

from ansa_cli.dynamic import build_group
from ansa_cli.main import _client_ctx, _handle, db_option, socket_option
from ansa_notes.command_specs import note_command_specs


@click.command("edit")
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


note = build_group("note", note_command_specs())
note.add_command(note_edit)
