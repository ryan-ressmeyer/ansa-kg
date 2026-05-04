"""`ansa paper ...` CLI subcommands.

Plugin commands receive a `Client` from the Click context — set up by the
top-level `ansa` group — rather than opening a `Graph` directly. Same
command works against the daemon (over UDS) and the in-process fallback.
"""

from __future__ import annotations

import json
import sys

import click

from ansa_cli.main import (
    db_option,
    pretty_option,
    socket_option,
    _client_ctx,
    _handle,
)


@click.group()
def paper():
    """Research-paper operations (papers plugin)."""


@paper.command("import")
@socket_option
@db_option
@pretty_option
@click.option("--bib", "bib_path", type=click.Path(exists=True, dir_okay=False),
              help="Import a BibTeX file.")
@click.option("--doi", "doi", help="Import a paper by DOI via Crossref.")
@click.option("--arxiv", "arxiv_id", help="Import a paper by arXiv id.")
@click.option("--pdf", "pdf_path", type=click.Path(exists=True, dir_okay=False),
              help="Import a local PDF (requires --title --authors --year).")
@click.option("--title", help="Title (PDF-drop only).")
@click.option("--authors", help='Authors separated by " and " or ";", e.g. "Smith, Jane and Doe, John" (PDF-drop only).')
@click.option("--year", type=int, help="Publication year (PDF-drop only).")
@click.option("--citekey", help="Override the generated citekey (PDF-drop only).")
@click.option("--provenance", default=None, help="Override default provenance string.")
@click.pass_context
def paper_import(
    ctx, socket_path, db_url, pretty,
    bib_path, doi, arxiv_id, pdf_path,
    title, authors, year, citekey, provenance,
):
    """Import papers from a source. Exactly one of --bib/--doi/--arxiv/--pdf."""
    flags = [bool(bib_path), bool(doi), bool(arxiv_id), bool(pdf_path)]
    if sum(flags) != 1:
        click.echo(json.dumps({"error": "specify exactly one of --bib, --doi, --arxiv, --pdf"}), err=True)
        sys.exit(1)

    client = _client_ctx(ctx, socket_path, db_url)

    try:
        if bib_path:
            from ansa_papers.importers import import_bibtex
            summary = import_bibtex(
                client, bib_path,
                provenance=provenance or "bibtex-import",
            )
        elif doi:
            from ansa_papers.importers import import_doi
            summary = import_doi(
                client, doi, provenance=provenance or "crossref-import",
            )
        elif arxiv_id:
            from ansa_papers.importers import import_arxiv
            summary = import_arxiv(
                client, arxiv_id, provenance=provenance or "arxiv-import",
            )
        else:
            if not (title and authors and year is not None):
                click.echo(json.dumps({"error": "--pdf requires --title, --authors, --year"}), err=True)
                sys.exit(1)
            from ansa_papers.importers import import_pdf
            # Accept bibtex's " and " or a ";" separator. Comma is reserved
            # for the "Family, Given" form within a single author.
            import re as _re
            author_list = [
                a.strip() for a in _re.split(r"\s+and\s+|;", authors) if a.strip()
            ]
            summary = import_pdf(
                client, pdf_path,
                title=title, authors=author_list, year=year, citekey=citekey,
                provenance=provenance or "pdf-drop",
            )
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
@socket_option
@db_option
@pretty_option
@click.argument("source_id")
@click.argument("target_id")
@click.option("--context", default=None)
@click.pass_context
def paper_cite(ctx, socket_path, db_url, pretty, source_id, target_id, context):
    """Record that paper SOURCE_ID cites paper TARGET_ID."""
    client = _client_ctx(ctx, socket_path, db_url)
    props = {"context": context} if context else {}
    edge = _handle(lambda: client.add_edge(
        source=source_id, target=target_id, type="cites", properties=props,
    ))
    click.echo(json.dumps(edge, indent=2 if pretty else None))
