"""`ansa paper ...` CLI subcommands."""

from __future__ import annotations

import json
import os
import sys

import click

from ansa_core import Graph

DEFAULT_DB_URL = os.environ.get("ANSA_DB_URL", "sqlite:///graph.db")


@click.group()
def paper():
    """Research-paper operations (papers plugin)."""


@paper.command("import")
@click.option("--bib", "bib_path", required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--db", "db_url", default=DEFAULT_DB_URL, envvar="ANSA_DB_URL", show_default=True)
@click.option("--pretty", is_flag=True)
@click.option("--provenance", default="bibtex-import", show_default=True)
def paper_import(bib_path, db_url, pretty, provenance):
    """Import papers from a BibTeX file."""
    from ansa_papers.importers import import_bibtex

    g = Graph.open(db_url)
    try:
        summary = import_bibtex(g, bib_path, provenance=provenance)
    except Exception as e:
        click.echo(json.dumps({"error": str(e)}), err=True)
        sys.exit(1)

    out = {
        "papers_added": summary.papers_added,
        "authors_added": summary.authors_added,
        "edges_added": summary.edges_added,
        "skipped": summary.skipped,
    }
    click.echo(json.dumps(out, indent=2 if pretty else None))


@paper.command("cite")
@click.argument("source_id")
@click.argument("target_id")
@click.option("--context", default=None)
@click.option("--db", "db_url", default=DEFAULT_DB_URL, envvar="ANSA_DB_URL", show_default=True)
@click.option("--pretty", is_flag=True)
def paper_cite(source_id, target_id, context, db_url, pretty):
    """Record that paper SOURCE_ID cites paper TARGET_ID."""
    from uuid import UUID

    g = Graph.open(db_url)
    props = {"context": context} if context else {}
    try:
        edge = g.add_edge(UUID(source_id), UUID(target_id), "cites", props)
    except Exception as e:
        click.echo(json.dumps({"error": str(e)}), err=True)
        sys.exit(1)
    click.echo(edge.model_dump_json(indent=2 if pretty else None))
