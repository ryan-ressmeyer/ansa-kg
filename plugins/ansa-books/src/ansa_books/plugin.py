"""ANSA books plugin."""

from __future__ import annotations

from importlib import resources

from ansa_core.types import TypeRegistry, load_type_def
from ansa_plugin_sdk import hookimpl

from ansa_books import __version__


@hookimpl
def ansa_plugin_info() -> dict:
    return {
        "name": "books",
        "version": __version__,
        "description": "Edition metadata, imports, OCR, and storage for books.",
    }


@hookimpl
def ansa_register_schemas(registry: TypeRegistry) -> None:
    schema_pkg = resources.files("ansa_books") / "schemas"
    for filename, kind in (
        ("book.yaml", "node"),
        ("contributed_by.yaml", "edge"),
    ):
        with resources.as_file(schema_pkg / filename) as path:
            registry.register(load_type_def(path, kind=kind))


@hookimpl
def ansa_register_cli_commands(cli) -> None:
    if "book" not in cli.commands:
        from ansa_books.cli import book

        cli.add_command(book)


@hookimpl
def ansa_describe_commands():
    from ansa_books.command_specs import book_command_specs

    return book_command_specs()


@hookimpl
def ansa_register_routes(app) -> None:
    from ansa_books.api import register

    register(app)


@hookimpl
def ansa_storage_roots() -> list[str]:
    return [
        "pdfs",
        "searchable-pdfs",
        "text",
        "page-maps",
        "covers",
        "attachments",
    ]
