"""ansa-papers plugin: schemas + CLI for research papers."""

from __future__ import annotations

from importlib import resources

from ansa_core.types import TypeRegistry, load_type_def
from ansa_plugin_sdk import hookimpl

__version__ = "0.0.1"


@hookimpl
def ansa_plugin_info() -> dict:
    return {
        "name": "papers",
        "version": __version__,
        "description": "Research-paper schemas, importers, and storage policies.",
    }


@hookimpl
def ansa_register_schemas(registry: TypeRegistry) -> None:
    schema_pkg = resources.files("ansa_papers") / "schemas"
    for fname, kind in (
        ("paper.yaml", "node"),
        ("author.yaml", "node"),
        ("attachment.yaml", "node"),
        ("cite_candidate.yaml", "node"),
        ("cites.yaml", "edge"),
        ("authored_by.yaml", "edge"),
        ("attached_to.yaml", "edge"),
        ("pending_cite_of.yaml", "edge"),
    ):
        with resources.as_file(schema_pkg / fname) as p:
            registry.register(load_type_def(p, kind=kind))


@hookimpl
def ansa_register_cli_commands(cli) -> None:
    from ansa_papers.cli import paper

    cli.add_command(paper)


@hookimpl
def ansa_register_routes(app) -> None:
    from ansa_papers.api import register

    register(app)


@hookimpl
def ansa_describe_commands():
    from ansa_papers.command_specs import paper_command_specs

    return paper_command_specs()


@hookimpl
def ansa_storage_roots() -> list[str]:
    return ["pdfs", "ocr", "scratchpads", "attachments"]
