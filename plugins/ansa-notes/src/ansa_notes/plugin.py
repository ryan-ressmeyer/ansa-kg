"""ansa-notes plugin: schemas + routes + CLI for free-form notes."""

from __future__ import annotations

from importlib import resources

from ansa_core.types import TypeRegistry, load_type_def
from ansa_plugin_sdk import hookimpl

from ansa_notes import __version__


@hookimpl
def ansa_plugin_info() -> dict:
    return {
        "name": "notes",
        "version": __version__,
        "description": "Free-form markdown notes attachable to any node.",
    }


@hookimpl
def ansa_register_schemas(registry: TypeRegistry) -> None:
    schema_pkg = resources.files("ansa_notes") / "schemas"
    for fname, kind in (
        ("note.yaml", "node"),
        ("note_of.yaml", "edge"),
    ):
        with resources.as_file(schema_pkg / fname) as p:
            registry.register(load_type_def(p, kind=kind))


@hookimpl
def ansa_register_cli_commands(cli) -> None:
    from ansa_notes.cli import note

    cli.add_command(note)


@hookimpl
def ansa_register_routes(app) -> None:
    from ansa_notes.api import register

    register(app)


@hookimpl
def ansa_describe_commands():
    from ansa_notes.command_specs import note_command_specs

    return note_command_specs()


@hookimpl
def ansa_storage_roots() -> list[str]:
    return ["notes"]
