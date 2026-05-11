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
              help="Import a local PDF (metadata auto-extracted; flags override).")
@click.option("--title", help="Title (PDF-drop override; auto-extracted if absent).")
@click.option("--authors", help='Authors override; separator " and " or ";". Auto-extracted if absent.')
@click.option("--year", type=int, help="Publication year override; auto-extracted if absent.")
@click.option("--citekey", help="Override the generated citekey (PDF-drop only).")
@click.option("--enrich-crossref/--no-enrich-crossref", default=True,
              help="When the PDF carries a DOI, fetch Crossref metadata to fill gaps.")
@click.option("--provenance", default=None, help="Override default provenance string.")
@click.pass_context
def paper_import(
    ctx, socket_path, db_url, pretty,
    bib_path, doi, arxiv_id, pdf_path,
    title, authors, year, citekey, enrich_crossref, provenance,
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
            from ansa_papers.importers import import_pdf
            # Accept bibtex's " and " or a ";" separator. Comma is reserved
            # for the "Family, Given" form within a single author.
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
    }
    click.echo(json.dumps(out, indent=2 if pretty else None))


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
    from ansa_papers.enrichers import iter_targets, refresh_text, run_embed, run_ocr

    out: dict = {}

    if do_ocr:
        targets = iter_targets(
            client, all_missing=all_missing,
            paper_ids=[paper_id] if paper_id else [], kind="ocr",
        )
        out["ocr"] = []
        for t in targets:
            res = run_ocr(client, t["id"], force=force)
            out["ocr"].append({"id": res.paper_id, "citekey": res.citekey, "status": res.status})

    if do_embed:
        targets = iter_targets(
            client, all_missing=all_missing,
            paper_ids=[paper_id] if paper_id else [], kind="embed",
        )
        out["embed"] = []
        for t in targets:
            res = run_embed(client, t["id"], model=model, force=force)
            out["embed"].append({
                "id": res.paper_id, "citekey": res.citekey,
                "status": res.status, "dim": res.dim,
            })

    if refresh_text_flag:
        if paper_id:
            targets = [client.get_node(paper_id)]
        else:
            # Both --all-missing and --all are accepted; both walk all papers
            # that match the migration predicate.
            targets = iter_targets(
                client, all_missing=True, paper_ids=[], kind="refresh-text",
            )
        out["refresh_text"] = []
        for t in targets:
            res = refresh_text(client, t["id"])
            out["refresh_text"].append({
                "id": res.paper_id, "citekey": res.citekey, "status": res.status,
            })

    click.echo(json.dumps(out, indent=2 if pretty else None))


@paper.command("extract")
@click.argument("pdf_path", type=click.Path(exists=True, dir_okay=False))
@pretty_option
def paper_extract(pdf_path, pretty):
    """Dry-run: print metadata that would be imported from PDF_PATH. No DB writes."""
    from pathlib import Path as _P
    from ansa_papers import pdf_meta

    data = _P(pdf_path).read_bytes()
    meta = pdf_meta.extract(data)
    out = {
        "path": str(pdf_path),
        "title": meta.title,
        "authors": meta.authors,
        "year": meta.year,
        "doi": meta.doi,
        "abstract": meta.abstract,
        "title_candidates": meta.title_candidates,
        "doi_candidates": meta.doi_candidates,
        "arxiv_candidates": meta.arxiv_candidates,
    }
    click.echo(json.dumps(out, indent=2 if pretty else None))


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
    """Re-resolve paper metadata against Crossref / Semantic Scholar.

    Updates title, doi, year, abstract, journal in place and rebuilds
    authored_by edges to the canonical author list. Skips papers
    already verified unless --force.
    """
    if bool(paper_id) == bool(do_all):
        click.echo(json.dumps({"error": "specify exactly one of --id, --all"}), err=True)
        sys.exit(1)

    client = _client_ctx(ctx, socket_path, db_url)
    from ansa_papers.metadata_resolver import verify_paper

    if paper_id:
        targets = [paper_id]
    else:
        papers = client.query({"type": "paper", "limit": limit or 100000})
        targets = [p["id"] for p in papers]
        if limit:
            targets = targets[:limit]

    results: list[dict] = []
    for pid in targets:
        res = verify_paper(
            client, pid,
            force=force, dry_run=dry_run,
            use_s2=not no_s2,
            rebuild_authors=not no_rebuild_authors,
        )
        row = {
            "id": res.paper_id,
            "citekey": res.citekey,
            "status": res.status,
            "source": res.source,
            "score": res.score,
        }
        if res.old_title != res.new_title and res.new_title:
            row["old_title"] = res.old_title
            row["new_title"] = res.new_title
        results.append(row)
        # Stream progress to stderr so a long --all run is visible.
        if do_all:
            click.echo(
                f"  [{len(results)}/{len(targets)}] {res.citekey or pid[:8]}: {res.status}",
                err=True,
            )

    matched = sum(1 for r in results if r["status"] == "matched")
    skipped = sum(1 for r in results if r["status"].startswith("skipped"))
    failed = sum(1 for r in results if r["status"].startswith("failed"))
    out = {
        "total": len(results),
        "matched": matched,
        "skipped": skipped,
        "failed": failed,
        "dry_run": dry_run,
        "results": results,
    }
    click.echo(json.dumps(out, indent=2 if pretty else None))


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
    """Recompute citekeys from current metadata; rename PDFs and text sidecars.

    Verify rewrites paper metadata in place but never the citekey;
    rekey is the identity-update pass that derives a fresh citekey from
    title/year/first-author and renames storage files. With --all,
    papers whose citekey already matches the proposed value are
    skipped silently.
    """
    if bool(paper_id) == bool(do_all):
        click.echo(json.dumps({"error": "specify exactly one of --id, --all"}), err=True)
        sys.exit(1)

    client = _client_ctx(ctx, socket_path, db_url)
    from ansa_papers.rekey import rekey_paper

    if paper_id:
        targets = [paper_id]
    else:
        papers = client.query({"type": "paper", "limit": limit or 100000})
        targets = [p["id"] for p in papers]
        if limit:
            targets = targets[:limit]

    results: list[dict] = []
    for pid in targets:
        res = rekey_paper(client, pid, dry_run=dry_run)
        if res.status == "unchanged":
            continue
        row = {
            "id": res.paper_id,
            "old_citekey": res.old_citekey,
            "new_citekey": res.new_citekey,
            "status": res.status,
        }
        if res.warnings:
            row["warnings"] = res.warnings
        results.append(row)
        if do_all:
            click.echo(
                f"  [{len(results)}] {res.old_citekey} → {res.new_citekey}: {res.status}",
                err=True,
            )

    out = {
        "scanned": len(targets),
        "changed": len(results),
        "dry_run": dry_run,
        "results": results,
    }
    click.echo(json.dumps(out, indent=2 if pretty else None))


@paper.command("set-doi")
@socket_option
@db_option
@pretty_option
@click.argument("paper_id")
@click.argument("doi")
@click.option("--fetch/--no-fetch", default=True, show_default=True,
              help="Fetch Crossref metadata for the DOI and update descriptive fields.")
@click.option("--dry-run", is_flag=True, help="Show the proposed update without writing.")
@click.option("--rebuild-authors/--no-rebuild-authors", default=True, show_default=True,
              help="When fetching Crossref metadata, replace authored_by edges.")
@click.pass_context
def paper_set_doi(
    ctx, socket_path, db_url, pretty, paper_id, doi, fetch, dry_run, rebuild_authors,
):
    """Set PAPER_ID's DOI; optionally refresh metadata from Crossref."""
    client = _client_ctx(ctx, socket_path, db_url)
    try:
        from ansa_papers.doi_override import set_paper_doi

        result = set_paper_doi(
            client,
            paper_id,
            doi,
            fetch=fetch,
            dry_run=dry_run,
            rebuild_authors=rebuild_authors,
        )
    except Exception as e:
        click.echo(json.dumps({"error": str(e)}), err=True)
        sys.exit(1)
    click.echo(json.dumps(result.as_dict(), indent=2 if pretty else None))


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
    click.echo(json.dumps(out, indent=2 if pretty else None))


@paper.command("scratchpad")
@socket_option
@db_option
@click.argument("paper_id")
@click.option("--edit", "edit_flag", is_flag=True,
              help="Open $EDITOR on the current body; PUT on save.")
@click.pass_context
def paper_scratchpad(ctx, socket_path, db_url, paper_id, edit_flag):
    """Print PAPER_ID's scratchpad markdown, or edit it with --edit."""
    client = _client_ctx(ctx, socket_path, db_url)
    current = _handle(lambda: client.get_scratchpad(paper_id))
    if not edit_flag:
        click.echo(current["body"], nl=False)
        return
    edited = click.edit(text=current["body"], require_save=True)
    if edited is None:
        click.echo("(unchanged)", err=True)
        return
    _handle(lambda: client.put_scratchpad(paper_id, edited))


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
