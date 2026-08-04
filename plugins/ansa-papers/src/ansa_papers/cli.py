"""`ansa paper ...` CLI subcommands.

Plugin commands receive a `Client` from the Click context — set up by the
top-level `ansa` group — rather than opening a `Graph` directly. Same
command works against the daemon (over UDS) and the in-process fallback.

Output shaping lives in the HTTP routes (see `ansa_papers.api`): each
route returns the exact JSON the CLI prints. Both the static CLI here
and the dynamic remote CLI just pretty-print the response.
"""

from __future__ import annotations

import json
import sys

import click

from ansa_cli.client import ClientError
from ansa_cli.main import (
    _client_ctx,
    _handle,
    db_option,
    fail,
    pretty_option,
    socket_option,
)


def _drain_stream(events, *, on_info, info_event: str = "info"):
    """Iterate an NDJSON event stream; call `on_info(ev)` per info event.

    Returns the terminal `result` event (or None). ClientError is
    surfaced via `fail()` so output matches `_handle`.
    """
    try:
        result = None
        for ev in events:
            if ev["type"] == info_event:
                on_info(ev)
            elif ev["type"] == "result":
                result = ev
        return result
    except ClientError as e:
        fail(str(e.detail) if not isinstance(e.detail, dict) else json.dumps(e.detail),
             code=2 if e.status == 404 else 1)


def _emit(obj, pretty: bool) -> None:
    click.echo(json.dumps(obj, indent=2 if pretty else None))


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
              help="Import a local PDF (metadata auto-extracted; flags override).")
@click.option("--title", help="Title (PDF-drop override; auto-extracted if absent).")
@click.option("--authors", help='Authors override; separator " and " or ";". Auto-extracted if absent.')
@click.option("--year", type=int, help="Publication year override; auto-extracted if absent.")
@click.option("--citekey", help="Override the generated citekey (PDF-drop only).")
@click.option("--enrich-crossref/--no-enrich-crossref", default=True,
              help="When the PDF carries a DOI, fetch Crossref metadata to fill gaps.")
@click.option("--fetch-pdf/--no-fetch-pdf", default=True, show_default=True,
              help="After a DOI/arXiv import, best-effort download a public PDF.")
@click.option("--provenance", default=None, help="Override default provenance string.")
@click.pass_context
def paper_import(
    ctx, socket_path, db_url, pretty,
    bib_path, doi, arxiv_id, pdf_path,
    title, authors, year, citekey, enrich_crossref, fetch_pdf, provenance,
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
                fetch_pdf=fetch_pdf,
            )
        elif arxiv_id:
            from ansa_papers.importers import import_arxiv
            summary = import_arxiv(
                client, arxiv_id, provenance=provenance or "arxiv-import",
                fetch_pdf=fetch_pdf,
            )
        else:
            from ansa_papers.importers import import_pdf
            import re as _re
            author_list = (
                [a.strip() for a in _re.split(r"\s+and\s+|;", authors) if a.strip()]
                if authors else None
            )
            summary = import_pdf(
                client, pdf_path,
                title=title, authors=author_list, year=year, citekey=citekey,
                enrich_crossref=enrich_crossref,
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
        "pdf_fetch": getattr(summary, "pdf_fetch", None),
    }
    _emit(out, pretty)


@paper.command("enrich")
@socket_option
@db_option
@pretty_option
@click.option("--ocr", "do_ocr", is_flag=True,
              help="Run the text pipeline (ocrmypdf with PyMuPDF fallback).")
@click.option("--embed", "do_embed", is_flag=True, help="Compute title+abstract embedding (Ollama).")
@click.option("--refresh-text", "refresh_text_flag", is_flag=True,
              help="Regenerate plain-text sidecar via PyMuPDF; migrates legacy ocr_text/ocr_status keys.")
@click.option("--id", "paper_id", default=None, help="A single paper id.")
@click.option("--all-missing", "all_missing", is_flag=True,
              help="Run on every paper missing the requested artifact.")
@click.option("--all", "do_all", is_flag=True,
              help="With --refresh-text, run on every paper that needs migration/regeneration.")
@click.option("--force", is_flag=True, help="Rerun even if already enriched.")
@click.option("--model", default=None, help="Embedding model (default ANSA_EMBED_MODEL or nomic-embed-text).")
@click.pass_context
def paper_enrich(
    ctx, socket_path, db_url, pretty,
    do_ocr, do_embed, refresh_text_flag, paper_id, all_missing, do_all, force, model,
):
    """Run text and/or embedding enrichers on one or many papers."""
    if not (do_ocr or do_embed or refresh_text_flag):
        click.echo(json.dumps({"error": "specify --ocr, --embed, or --refresh-text"}), err=True)
        sys.exit(1)
    if not paper_id and not all_missing and not do_all:
        click.echo(json.dumps({"error": "specify --id <id>, --all-missing, or --all"}), err=True)
        sys.exit(1)
    selectors = sum(bool(x) for x in (paper_id, all_missing, do_all))
    if selectors > 1:
        click.echo(json.dumps({"error": "--id, --all-missing, --all are mutually exclusive"}), err=True)
        sys.exit(1)

    client = _client_ctx(ctx, socket_path, db_url)

    if paper_id:
        out = _handle(lambda: client.enrich_paper(
            paper_id,
            ocr=do_ocr, refresh_text=refresh_text_flag, embed=do_embed,
            force=force, model=model,
        ))
        _emit(out, pretty)
        return

    summary = _drain_stream(
        client.enrich_papers(
            ids=None, all_missing=all_missing, all=do_all,
            ocr=do_ocr, refresh_text=refresh_text_flag, embed=do_embed,
            force=force, model=model,
        ),
        on_info=lambda ev: None,  # legacy CLI never streamed enrich progress
    ) or {"type": "result"}

    out = {k: v for k, v in summary.items() if k != "type"}
    _emit(out, pretty)


@paper.command("extract")
@socket_option
@pretty_option
@click.argument("pdf_path", type=click.Path(exists=True, dir_okay=False))
@click.pass_context
def paper_extract(ctx, socket_path, pretty, pdf_path):
    """Dry-run: print metadata that would be imported from PDF_PATH. No DB writes."""
    from pathlib import Path as _P

    # Extract never touches the graph; force in-process fallback to an
    # ephemeral in-memory DB so we don't drop a graph.db in CWD.
    client = _client_ctx(ctx, socket_path, "sqlite:///:memory:")
    data = _P(pdf_path).read_bytes()
    meta = _handle(lambda: client.extract_pdf(data))
    out = {"path": str(pdf_path), **meta}
    _emit(out, pretty)


@paper.command("verify")
@socket_option
@db_option
@pretty_option
@click.option("--id", "paper_id", default=None, help="A single paper id.")
@click.option("--all", "do_all", is_flag=True, help="Verify every paper.")
@click.option("--force", is_flag=True,
              help="Re-verify even papers already marked metadata_source != pdf-extracted.")
@click.option("--dry-run", is_flag=True, help="Compute matches but don't write changes.")
@click.option("--limit", type=int, default=None, help="Stop after N papers (with --all).")
@click.option("--no-s2", is_flag=True,
              help="Skip Semantic Scholar fallback (Crossref only).")
@click.option("--no-rebuild-authors", is_flag=True,
              help="Don't replace authored_by edges with the canonical author list.")
@click.pass_context
def paper_verify(
    ctx, socket_path, db_url, pretty,
    paper_id, do_all, force, dry_run, limit, no_s2, no_rebuild_authors,
):
    """Re-resolve paper metadata against Crossref / Semantic Scholar."""
    if bool(paper_id) == bool(do_all):
        click.echo(json.dumps({"error": "specify exactly one of --id, --all"}), err=True)
        sys.exit(1)

    client = _client_ctx(ctx, socket_path, db_url)

    if paper_id:
        out = _handle(lambda: client.verify_paper(
            paper_id, force=force, dry_run=dry_run,
            no_s2=no_s2, no_rebuild_authors=no_rebuild_authors,
        ))
        _emit(out, pretty)
        return

    def _info(ev):
        short = ev.get("citekey") or (ev["id"][:8])
        click.echo(
            f"  [{ev['index']}/{ev['total']}] {short}: {ev['status']}",
            err=True,
        )

    summary = _drain_stream(
        client.verify_papers(
            all=True, limit=limit, dry_run=dry_run, force=force,
            no_s2=no_s2, no_rebuild_authors=no_rebuild_authors,
        ),
        on_info=_info,
    ) or {"type": "result"}

    out = {k: v for k, v in summary.items() if k != "type"}
    _emit(out, pretty)


@paper.command("rekey")
@socket_option
@db_option
@pretty_option
@click.option("--id", "paper_id", default=None, help="A single paper id.")
@click.option("--all", "do_all", is_flag=True, help="Rekey every paper.")
@click.option("--dry-run", is_flag=True, help="Compute proposed citekeys without writing.")
@click.option("--limit", type=int, default=None, help="Stop after N papers (with --all).")
@click.pass_context
def paper_rekey(
    ctx, socket_path, db_url, pretty,
    paper_id, do_all, dry_run, limit,
):
    """Recompute citekeys from current metadata; rename PDFs and text sidecars."""
    if bool(paper_id) == bool(do_all):
        click.echo(json.dumps({"error": "specify exactly one of --id, --all"}), err=True)
        sys.exit(1)

    client = _client_ctx(ctx, socket_path, db_url)

    if paper_id:
        out = _handle(lambda: client.rekey_paper(paper_id, dry_run=dry_run))
        _emit(out, pretty)
        return

    def _info(ev):
        click.echo(
            f"  [{ev['index']}] {ev['old_citekey']} → {ev['new_citekey']}: {ev['status']}",
            err=True,
        )

    summary = _drain_stream(
        client.rekey_papers(all=True, limit=limit, dry_run=dry_run),
        on_info=_info,
    ) or {"type": "result"}

    out = {k: v for k, v in summary.items() if k != "type"}
    _emit(out, pretty)


@paper.command("set-doi")
@socket_option
@db_option
@pretty_option
@click.argument("paper_id")
@click.argument("doi", required=False)
@click.option("--clear", is_flag=True,
              help="Unset the paper's DOI (and metadata_source/metadata_score). "
                   "For papers without a canonical DOI (e.g. NeurIPS proceedings) "
                   "or to undo a bad metadata-verify match.")
@click.option("--fetch/--no-fetch", default=True, show_default=True,
              help="Fetch Crossref metadata for the DOI and update descriptive fields.")
@click.option("--dry-run", is_flag=True, help="Show the proposed update without writing.")
@click.option("--rebuild-authors/--no-rebuild-authors", default=True, show_default=True,
              help="When fetching Crossref metadata, replace authored_by edges.")
@click.pass_context
def paper_set_doi(
    ctx, socket_path, db_url, pretty, paper_id, doi, clear, fetch, dry_run, rebuild_authors,
):
    """Set PAPER_ID's DOI; optionally refresh metadata from Crossref.

    Pass --clear instead of a DOI to remove the DOI entirely.
    """
    if clear and doi:
        raise click.UsageError("--clear and an explicit DOI are mutually exclusive")
    if not clear and not doi:
        raise click.UsageError("provide a DOI argument or pass --clear")
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.set_paper_doi(
        paper_id, doi=doi, fetch=fetch, dry_run=dry_run,
        rebuild_authors=rebuild_authors, clear=clear,
    ))
    _emit(out, pretty)


@paper.command("edit")
@socket_option
@db_option
@pretty_option
@click.argument("paper_id")
@click.option("--title", default=None, help="New title.")
@click.option("--year", type=int, default=None, help="New publication year.")
@click.option("--journal", default=None, help="New journal/venue.")
@click.option("--abstract", default=None, help="New abstract.")
@click.option("--author", "authors", multiple=True,
              help="Author name; repeatable. Replaces the full author list "
                   "(in the order given). Omit to leave authors unchanged.")
@click.option("--clear", "clear_fields", multiple=True,
              type=click.Choice(["year", "journal", "abstract"]),
              help="Unset an optional field; repeatable.")
@click.pass_context
def paper_edit(
    ctx, socket_path, db_url, pretty,
    paper_id, title, year, journal, abstract, authors, clear_fields,
):
    """Edit PAPER_ID's descriptive metadata (title/year/journal/abstract/authors).

    Merges into existing properties — identity/storage/enrichment fields
    (citekey, doi, pdf, embeddings, _raw) are preserved. Run `paper rekey`
    separately if the citekey should follow the new metadata.
    """
    if not any((title, year, journal, abstract, authors, clear_fields)):
        raise click.UsageError(
            "specify at least one of "
            "--title/--year/--journal/--abstract/--author/--clear",
        )
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.set_paper_metadata(
        paper_id,
        title=title, year=year, journal=journal, abstract=abstract,
        clear=list(clear_fields) or None,
        authors=list(authors) or None,
    ))
    _emit(out, pretty)


@paper.command("set-pdf")
@socket_option
@db_option
@pretty_option
@click.argument("paper_id")
@click.argument("pdf_path", type=click.Path(exists=True, dir_okay=False))
@click.pass_context
def paper_set_pdf(ctx, socket_path, db_url, pretty, paper_id, pdf_path):
    """Upload (or replace) PAPER_ID's primary PDF and refresh extracted text."""
    from pathlib import Path as _P

    client = _client_ctx(ctx, socket_path, db_url)
    data = _P(pdf_path).read_bytes()
    out = _handle(lambda: client.replace_paper_pdf(
        paper_id, file_bytes=data, filename=_P(pdf_path).name,
    ))
    _emit(out, pretty)


@paper.command("fetch-pdf")
@socket_option
@db_option
@pretty_option
@click.argument("paper_id_pos", metavar="[PAPER_ID]", required=False)
@click.option("--id", "paper_id_opt", default=None,
              help="A single paper id (alias for the positional form).")
@click.option("--all-missing", "all_missing", is_flag=True,
              help="Run on every paper without a PDF.")
@click.option("--limit", type=int, default=None,
              help="Stop after N papers (with --all-missing).")
@click.option("--tiers", "tiers", default=None,
              help='Comma-separated tier filter, e.g. "A,B" (default A,B,C).')
@click.option("--force", is_flag=True,
              help="Re-fetch even if the paper already has a PDF.")
@click.pass_context
def paper_fetch_pdf(
    ctx, socket_path, db_url, pretty,
    paper_id_pos, paper_id_opt, all_missing, limit, tiers, force,
):
    """Best-effort download a public PDF for PAPER_ID (or --all-missing).

    Tiered resolvers: Unpaywall / Crossref-link / OpenAlex (Tier A),
    Europe PMC + acceptedVersion repos (Tier B), arXiv / bioRxiv (Tier C).
    When every candidate fails, falls back to a title-guarded arXiv search.
    Stops at the first successful download.
    """
    if paper_id_pos and paper_id_opt:
        click.echo(json.dumps(
            {"error": "give PAPER_ID positionally or via --id, not both"}), err=True)
        sys.exit(1)
    paper_id = paper_id_pos or paper_id_opt
    if bool(paper_id) == bool(all_missing):
        click.echo(json.dumps(
            {"error": "specify exactly one of PAPER_ID, --all-missing"}), err=True)
        sys.exit(1)

    tier_list = (
        [t.strip().upper() for t in tiers.split(",") if t.strip()]
        if tiers else None
    )

    client = _client_ctx(ctx, socket_path, db_url)

    if paper_id:
        out = _handle(lambda: client.fetch_paper_pdf(
            paper_id, tiers=tier_list, force=force,
        ))
        _emit(out, pretty)
        return

    def _info(ev):
        short = ev.get("citekey") or (ev["id"][:8])
        src = ev.get("source") or "-"
        click.echo(
            f"  [{ev['index']}/{ev['total']}] {short}: {ev['status']} ({src})",
            err=True,
        )

    summary = _drain_stream(
        client.fetch_paper_pdfs(
            all_missing=True, limit=limit, tiers=tier_list, force=force,
        ),
        on_info=_info,
    ) or {"type": "result"}

    out = {k: v for k, v in summary.items() if k != "type"}
    _emit(out, pretty)


@paper.command("similar")
@socket_option
@db_option
@pretty_option
@click.argument("paper_id")
@click.option("--limit", default=10, type=int, show_default=True)
@click.pass_context
def paper_similar(ctx, socket_path, db_url, pretty, paper_id, limit):
    """List papers similar to PAPER_ID by embedding cosine."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.similar(paper_id, limit=limit, type="paper"))
    _emit(out, pretty)


@paper.command("scratchpad")
@socket_option
@db_option
@click.argument("paper_id")
@click.option("--edit", "edit_flag", is_flag=True,
              help="Open $EDITOR on the current body; PUT on save.")
@click.option("--set-file", "set_file", default=None, metavar="PATH",
              help="Overwrite the body from PATH ('-' reads stdin). "
                   "Mutually exclusive with --edit.")
@click.pass_context
def paper_scratchpad(ctx, socket_path, db_url, paper_id, edit_flag, set_file):
    """Print PAPER_ID's scratchpad markdown, edit it with --edit, or
    overwrite it non-interactively with --set-file PATH."""
    if edit_flag and set_file is not None:
        raise click.UsageError("--edit and --set-file are mutually exclusive.")
    client = _client_ctx(ctx, socket_path, db_url)
    if set_file is not None:
        if set_file == "-":
            body = sys.stdin.read()
        else:
            from pathlib import Path as _P
            body = _P(set_file).read_text()
        _handle(lambda: client.put_scratchpad(paper_id, body))
        return
    current = _handle(lambda: client.get_scratchpad(paper_id))
    if not edit_flag:
        click.echo(current["body"], nl=False)
        return
    edited = click.edit(text=current["body"], require_save=True)
    if edited is None:
        click.echo("(unchanged)", err=True)
        return
    _handle(lambda: client.put_scratchpad(paper_id, edited))


@paper.group("attach")
def paper_attach():
    """Supplementary files attached to a paper (PDFs, datasets, videos, code)."""


@paper_attach.command("add")
@socket_option
@db_option
@pretty_option
@click.option("--paper", "paper_id", required=True, help="Target paper id.")
@click.option("--file", "file_path", required=True,
              type=click.Path(exists=True, dir_okay=False),
              help="Local file to upload.")
@click.option("--kind", required=True,
              help="Kind tag: supplementary-pdf|dataset|video|code|figure|other.")
@click.option("--title", default=None, help="Display title (optional).")
@click.option("--description", default=None, help="Description (optional).")
@click.option("--mime-type", default=None,
              help="MIME type override (else guessed from filename).")
@click.option("--provenance", default=None)
@click.pass_context
def paper_attach_add(
    ctx, socket_path, db_url, pretty,
    paper_id, file_path, kind, title, description, mime_type, provenance,
):
    """Attach a file to PAPER as a supplementary attachment."""
    from pathlib import Path as _P

    p = _P(file_path)
    data = p.read_bytes()
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.create_attachment(
        paper_id,
        file_bytes=data,
        filename=p.name,
        kind=kind,
        title=title,
        description=description,
        mime_type=mime_type,
        provenance=provenance,
    ))
    _emit(out, pretty)


@paper_attach.command("ls")
@socket_option
@db_option
@pretty_option
@click.option("--paper", "paper_id", required=True, help="Target paper id.")
@click.pass_context
def paper_attach_ls(ctx, socket_path, db_url, pretty, paper_id):
    """List attachments for PAPER."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.list_attachments_for(paper_id))
    _emit(out, pretty)


@paper_attach.command("show")
@socket_option
@db_option
@pretty_option
@click.argument("attachment_id")
@click.pass_context
def paper_attach_show(ctx, socket_path, db_url, pretty, attachment_id):
    """Print an attachment's metadata."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.get_attachment(attachment_id))
    _emit(out, pretty)


@paper_attach.command("rm")
@socket_option
@db_option
@pretty_option
@click.argument("attachment_id")
@click.pass_context
def paper_attach_rm(ctx, socket_path, db_url, pretty, attachment_id):
    """Delete an attachment (node + file + edges)."""
    client = _client_ctx(ctx, socket_path, db_url)
    out = _handle(lambda: client.delete_attachment(attachment_id))
    _emit(out, pretty)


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
    _emit(edge, pretty)


@paper.group("cites")
def paper_cites() -> None:
    """Citation-graph extraction from cached Crossref reference lists."""


@paper_cites.command("extract")
@socket_option
@db_option
@pretty_option
@click.option("--id", "paper_id", default=None, help="A single paper id.")
@click.option("--all", "do_all", is_flag=True, help="Extract for every paper.")
@click.option("--limit", type=int, default=None, help="Stop after N papers (with --all).")
@click.pass_context
def paper_cites_extract(ctx, socket_path, db_url, pretty, paper_id, do_all, limit):
    """Build `cites` edges (+ `cite_candidate` nodes) from Crossref refs."""
    if bool(paper_id) == bool(do_all):
        click.echo(json.dumps({"error": "specify exactly one of --id, --all"}), err=True)
        sys.exit(1)

    client = _client_ctx(ctx, socket_path, db_url)

    if paper_id:
        out = _handle(lambda: client.extract_cites(paper_id))
        _emit(out, pretty)
        return

    def _info(ev):
        click.echo(
            f"  [{ev['index']}/{ev['total']}] {ev['id'][:8]}: "
            f"+{ev['edges_added']} edges, +{ev['candidates_added']} candidates",
            err=True,
        )

    summary = _drain_stream(
        client.extract_cites_bulk(all=True, limit=limit),
        on_info=_info,
    ) or {"type": "result"}

    out = {k: v for k, v in summary.items() if k != "type"}
    _emit(out, pretty)


@paper_cites.command("reconcile")
@socket_option
@db_option
@pretty_option
@click.pass_context
def paper_cites_reconcile(ctx, socket_path, db_url, pretty):
    """Resolve any dangling `cite_candidate`s whose target DOI is now in the graph."""
    client = _client_ctx(ctx, socket_path, db_url)
    summary = _drain_stream(
        client.reconcile_cites(),
        on_info=lambda ev: None,
    ) or {"type": "result"}
    out = {k: v for k, v in summary.items() if k != "type"}
    _emit(out, pretty)
