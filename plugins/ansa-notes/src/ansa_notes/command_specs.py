"""CommandSpecs for the notes plugin (dynamic remote CLI)."""

from __future__ import annotations

from ansa_plugin_sdk import Arg, ArgBind, CommandSpec, Route


def note_command_specs() -> list[CommandSpec]:
    return [
        CommandSpec(
            name="add",
            group_path=["note"],
            help="Create a note. With --target, attaches it via note_of.",
            args=[
                Arg(name="title", required=True, cli_name="--title",
                    bind=ArgBind(target="body", name="title")),
                Arg(name="attach_to", cli_name="--target",
                    help="Attach to this node id.",
                    bind=ArgBind(target="body", name="attach_to")),
                Arg(name="body", cli_name="--body",
                    help="Note body as a literal string ('-' = stdin).",
                    bind=ArgBind(target="body", name="body")),
                Arg(name="body_file", cli_name="--body-file",
                    help="Read note body from a file ('-' = stdin).",
                    bind=ArgBind(target="body_text_file", name="body")),
                Arg(name="tags", cli_name="--tag", multiple=True,
                    help="Tag (repeatable).",
                    bind=ArgBind(target="body", name="tags")),
                Arg(name="provenance",
                    bind=ArgBind(target="body", name="provenance")),
            ],
            route=Route(method="POST", path="/notes", body_style="json"),
        ),
        CommandSpec(
            name="ls",
            group_path=["note"],
            help="List notes. With --target, only notes attached to that node.",
            args=[
                Arg(name="target", cli_name="--target",
                    help="List notes attached to this node.",
                    bind=ArgBind(target="path_param", name="node_id")),
                Arg(name="limit", type="int", help="Limit results.",
                    bind=ArgBind(target="client_only")),
            ],
            route=Route(method="GET", path="/nodes/{node_id}/notes"),
        ),
        CommandSpec(
            name="show",
            group_path=["note"],
            help="Print a note (metadata + body).",
            args=[
                Arg(name="note_id", is_argument=True, required=True,
                    bind=ArgBind(target="path_param", name="note_id")),
            ],
            route=Route(method="GET", path="/notes/{note_id}"),
        ),
        CommandSpec(
            name="set-body",
            group_path=["note"],
            help="Overwrite a note's body non-interactively.",
            args=[
                Arg(name="note_id", is_argument=True, required=True,
                    bind=ArgBind(target="path_param", name="note_id")),
                Arg(name="body", cli_name="--body",
                    help="Replacement body as a literal string ('-' = stdin).",
                    bind=ArgBind(target="body", name="body")),
                Arg(name="body_file", cli_name="--body-file",
                    help="Read replacement body from a file ('-' = stdin).",
                    bind=ArgBind(target="body_text_file", name="body")),
            ],
            route=Route(method="PUT", path="/notes/{note_id}", body_style="json"),
        ),
        CommandSpec(
            name="rm",
            group_path=["note"],
            help="Delete a note (node + file + edges).",
            args=[
                Arg(name="note_id", is_argument=True, required=True,
                    bind=ArgBind(target="path_param", name="note_id")),
            ],
            route=Route(method="DELETE", path="/notes/{note_id}"),
        ),
    ]
