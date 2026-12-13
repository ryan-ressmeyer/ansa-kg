"""ansa-collections plugin: schemas + routes + CLI for collections."""

from __future__ import annotations

from importlib import resources

from ansa_core.types import TypeRegistry, load_type_def
from ansa_plugin_sdk import hookimpl

from ansa_collections import __version__


@hookimpl
def ansa_plugin_info() -> dict:
    return {
        "name": "collections",
        "version": __version__,
        "description": "Project/theme/reading-list groupings of any nodes.",
    }


@hookimpl
def ansa_register_schemas(registry: TypeRegistry) -> None:
    schema_pkg = resources.files("ansa_collections") / "schemas"
    for fname, kind in (
        ("collection.yaml", "node"),
        ("in_collection.yaml", "edge"),
    ):
        with resources.as_file(schema_pkg / fname) as p:
            registry.register(load_type_def(p, kind=kind))


@hookimpl
def ansa_register_cli_commands(cli) -> None:
    if "collection" not in cli.commands:
        from ansa_collections.cli import collection

        cli.add_command(collection)


@hookimpl
def ansa_register_routes(app) -> None:
    from ansa_collections.api import register

    register(app)


@hookimpl
def ansa_describe_commands():
    from ansa_collections.command_specs import collection_command_specs

    return collection_command_specs()
