"""CommandSpecs for the papers plugin.

Mirrors `ansa_papers.cli` 1:1 — same arg names, defaults, types. The
dynamic remote CLI rebuilds Click commands from these specs and
dispatches each invocation to the matching HTTP route. Output is
identical because every route returns the same shape the static CLI
prints.
"""

from __future__ import annotations

from ansa_plugin_sdk import Arg, ArgBind, CommandSpec, Render, Route


def paper_command_specs() -> list[CommandSpec]:
    return [
        # ---- paper import -------------------------------------------------
        CommandSpec(
            name="import",
            group_path=["paper"],
            help="Import papers from a source. Exactly one of --bib/--doi/--arxiv/--pdf.",
            args=[
                Arg(name="bib_path", cli_name="--bib", type="path",
                    help="Import a BibTeX file.",
                    bind=ArgBind(target="client_only")),
                Arg(name="doi", help="Import a paper by DOI via Crossref.",
                    bind=ArgBind(target="multipart_field", name="doi")),
                Arg(name="arxiv_id", cli_name="--arxiv",
                    help="Import a paper by arXiv id.",
                    bind=ArgBind(target="multipart_field", name="arxiv")),
                Arg(name="pdf_path", cli_name="--pdf", type="path",
                    help="Import a local PDF (metadata auto-extracted; flags override).",
                    bind=ArgBind(target="multipart_file_bytes", name="pdf")),
                Arg(name="title", help="Title override.",
                    bind=ArgBind(target="multipart_field", name="title")),
                Arg(name="authors",
                    help='Authors override; separator " and " or ";".',
                    bind=ArgBind(target="multipart_field", name="authors")),
                Arg(name="year", type="int", help="Publication year override.",
                    bind=ArgBind(target="multipart_field", name="year")),
                Arg(name="citekey", help="Override the generated citekey.",
                    bind=ArgBind(target="multipart_field", name="citekey")),
                Arg(name="enrich_crossref", flag_pair=True, default=True,
                    cli_name="--enrich-crossref",
                    help="When the PDF carries a DOI, fetch Crossref metadata to fill gaps.",
                    bind=ArgBind(target="multipart_field", name="enrich_crossref")),
                Arg(name="fetch_pdf", flag_pair=True, default=True,
                    cli_name="--fetch-pdf",
                    help="After a DOI/arXiv import, best-effort download a public PDF.",
                    bind=ArgBind(target="multipart_field", name="fetch_pdf")),
                Arg(name="provenance",
                    help="Override default provenance string.",
                    bind=ArgBind(target="multipart_field", name="provenance")),
            ],
            route=Route(method="POST", path="/papers/import",
                        body_style="multipart"),
            render=Render(result_pick=[
                "papers_added", "authors_added", "edges_added", "skipped",
            ]),
        ),
        # ---- paper verify (--id form) ------------------------------------
        # The dynamic CLI uses a single command name; the --all selector
        # routes to the bulk endpoint via a `_dispatch_paper_bulk` quirk
        # represented as two distinct specs. To keep the bookkeeping
        # simple, we emit one spec per route, sharing the group name
        # `paper verify` is impossible — instead, the bulk form lives at
        # the same name and the static CLI's --id/--all branching is
        # mirrored by sending a different route depending on which flag
        # is set. The simplest expression: one spec hits the bulk route
        # (which already handles single-id via `ids=[...]`).
        CommandSpec(
            name="verify",
            group_path=["paper"],
            help="Re-resolve paper metadata against Crossref / Semantic Scholar.",
            args=[
                Arg(name="paper_id", cli_name="--id",
                    help="A single paper id.",
                    bind=ArgBind(target="body", name="ids", transform="singleton_list")),
                Arg(name="do_all", cli_name="--all", is_flag=True,
                    help="Verify every paper.",
                    bind=ArgBind(target="body", name="all")),
                Arg(name="force", is_flag=True,
                    help="Re-verify even already-verified papers.",
                    bind=ArgBind(target="body", name="force")),
                Arg(name="dry_run", cli_name="--dry-run", is_flag=True,
                    help="Compute matches but don't write changes.",
                    bind=ArgBind(target="body", name="dry_run")),
                Arg(name="limit", type="int", help="Stop after N papers.",
                    bind=ArgBind(target="body", name="limit")),
                Arg(name="no_s2", cli_name="--no-s2", is_flag=True,
                    help="Skip Semantic Scholar fallback.",
                    bind=ArgBind(target="body", name="no_s2")),
                Arg(name="no_rebuild_authors", cli_name="--no-rebuild-authors",
                    is_flag=True,
                    help="Don't replace authored_by edges.",
                    bind=ArgBind(target="body", name="no_rebuild_authors")),
            ],
            route=Route(method="POST", path="/papers/verify",
                        body_style="json", response="stream"),
            render=Render(
                info_template="  [{index}/{total}] {citekey}: {status}",
            ),
        ),
        # ---- paper rekey -------------------------------------------------
        CommandSpec(
            name="rekey",
            group_path=["paper"],
            help="Recompute citekeys and rename storage files.",
            args=[
                Arg(name="paper_id", cli_name="--id",
                    help="A single paper id.",
                    bind=ArgBind(target="body", name="ids", transform="singleton_list")),
                Arg(name="do_all", cli_name="--all", is_flag=True,
                    help="Rekey every paper.",
                    bind=ArgBind(target="body", name="all")),
                Arg(name="dry_run", cli_name="--dry-run", is_flag=True,
                    help="Compute proposed citekeys without writing.",
                    bind=ArgBind(target="body", name="dry_run")),
                Arg(name="limit", type="int", help="Stop after N papers.",
                    bind=ArgBind(target="body", name="limit")),
            ],
            route=Route(method="POST", path="/papers/rekey",
                        body_style="json", response="stream"),
            render=Render(
                info_template="  [{index}] {old_citekey} → {new_citekey}: {status}",
            ),
        ),
        # ---- paper enrich ------------------------------------------------
        CommandSpec(
            name="enrich",
            group_path=["paper"],
            help="Run text and/or embedding enrichers on one or many papers.",
            args=[
                Arg(name="do_ocr", cli_name="--ocr", is_flag=True,
                    help="Run the text pipeline (ocrmypdf with PyMuPDF fallback).",
                    bind=ArgBind(target="body", name="ocr")),
                Arg(name="do_embed", cli_name="--embed", is_flag=True,
                    help="Compute title+abstract embedding (Ollama).",
                    bind=ArgBind(target="body", name="embed")),
                Arg(name="refresh_text_flag", cli_name="--refresh-text",
                    is_flag=True,
                    help="Regenerate plain-text sidecar via PyMuPDF.",
                    bind=ArgBind(target="body", name="refresh_text")),
                Arg(name="paper_id", cli_name="--id",
                    help="A single paper id.",
                    bind=ArgBind(target="body", name="ids", transform="singleton_list")),
                Arg(name="all_missing", cli_name="--all-missing", is_flag=True,
                    help="Run on every paper missing the requested artifact.",
                    bind=ArgBind(target="body", name="all_missing")),
                Arg(name="do_all", cli_name="--all", is_flag=True,
                    help="With --refresh-text, run on every paper.",
                    bind=ArgBind(target="body", name="all")),
                Arg(name="force", is_flag=True,
                    help="Rerun even if already enriched.",
                    bind=ArgBind(target="body", name="force")),
                Arg(name="model", help="Embedding model.",
                    bind=ArgBind(target="body", name="model")),
            ],
            route=Route(method="POST", path="/papers/enrich",
                        body_style="json", response="stream"),
            # Legacy CLI suppresses enrich info events; keep that here.
            render=Render(info_template=None),
        ),
        # ---- paper extract -----------------------------------------------
        CommandSpec(
            name="extract",
            group_path=["paper"],
            help="Dry-run: print metadata that would be imported. No DB writes.",
            args=[
                Arg(name="pdf_path", is_argument=True, required=True,
                    type="path",
                    bind=ArgBind(target="multipart_file_bytes", name="pdf")),
            ],
            route=Route(method="POST", path="/papers/extract",
                        body_style="multipart"),
        ),
        # ---- paper set-doi -----------------------------------------------
        CommandSpec(
            name="set-doi",
            group_path=["paper"],
            help="Set PAPER_ID's DOI; optionally refresh metadata from Crossref.",
            args=[
                Arg(name="paper_id", is_argument=True, required=True,
                    bind=ArgBind(target="path_param", name="paper_id")),
                Arg(name="doi", is_argument=True, required=False,
                    bind=ArgBind(target="body", name="doi")),
                Arg(name="clear", cli_name="--clear", is_flag=True,
                    help="Unset the paper's DOI (and metadata_source/metadata_score).",
                    bind=ArgBind(target="body", name="clear")),
                Arg(name="fetch", flag_pair=True, default=True,
                    show_default=True,
                    help="Fetch Crossref metadata for the DOI.",
                    bind=ArgBind(target="body", name="fetch")),
                Arg(name="dry_run", cli_name="--dry-run", is_flag=True,
                    help="Show the proposed update without writing.",
                    bind=ArgBind(target="body", name="dry_run")),
                Arg(name="rebuild_authors", flag_pair=True, default=True,
                    show_default=True,
                    help="When fetching, replace authored_by edges.",
                    bind=ArgBind(target="body", name="rebuild_authors")),
            ],
            route=Route(method="POST", path="/papers/{paper_id}/doi",
                        body_style="json"),
        ),
        # ---- paper edit --------------------------------------------------
        CommandSpec(
            name="edit",
            group_path=["paper"],
            help="Edit PAPER_ID's descriptive metadata "
                 "(title/year/journal/abstract/authors).",
            args=[
                Arg(name="paper_id", is_argument=True, required=True,
                    bind=ArgBind(target="path_param", name="paper_id")),
                Arg(name="title", help="New title.",
                    bind=ArgBind(target="body", name="title")),
                Arg(name="year", type="int", help="New publication year.",
                    bind=ArgBind(target="body", name="year")),
                Arg(name="journal", help="New journal/venue.",
                    bind=ArgBind(target="body", name="journal")),
                Arg(name="abstract", help="New abstract.",
                    bind=ArgBind(target="body", name="abstract")),
                Arg(name="author", cli_name="--author", multiple=True,
                    help="Author name; repeatable. Replaces the full author list.",
                    bind=ArgBind(target="body", name="authors")),
                Arg(name="clear_fields", cli_name="--clear", multiple=True,
                    type="choice", choices=["year", "journal", "abstract"],
                    help="Unset an optional field; repeatable.",
                    bind=ArgBind(target="body", name="clear")),
            ],
            route=Route(method="POST", path="/papers/{paper_id}/metadata",
                        body_style="json"),
        ),
        # ---- paper set-pdf -----------------------------------------------
        CommandSpec(
            name="set-pdf",
            group_path=["paper"],
            help="Upload (or replace) PAPER_ID's primary PDF; auto-refreshes text.",
            args=[
                Arg(name="paper_id", is_argument=True, required=True,
                    bind=ArgBind(target="path_param", name="paper_id")),
                Arg(name="pdf_path", is_argument=True, required=True,
                    type="path",
                    bind=ArgBind(target="multipart_file_bytes", name="file")),
            ],
            route=Route(method="POST", path="/papers/{paper_id}/pdf",
                        body_style="multipart"),
        ),
        # ---- paper fetch-pdf --------------------------------------------
        # Always routed through the bulk streaming endpoint; a single id sends
        # ids=[X] via singleton_list, mirroring `paper verify` / `rekey`.
        # The id is positional so this matches every other per-paper command
        # (`scratchpad`, `set-pdf`, `edit`, `set-doi`); --all-missing is the
        # batch form and takes no id.
        CommandSpec(
            name="fetch-pdf",
            group_path=["paper"],
            help="Best-effort download a public PDF for one or many papers.",
            args=[
                Arg(name="paper_id", is_argument=True, required=False,
                    help="A single paper id.",
                    bind=ArgBind(target="body", name="ids",
                                 transform="singleton_list")),
                Arg(name="all_missing", cli_name="--all-missing", is_flag=True,
                    help="Fetch for every paper without a PDF.",
                    bind=ArgBind(target="body", name="all_missing")),
                Arg(name="limit", type="int",
                    help="Stop after N papers.",
                    bind=ArgBind(target="body", name="limit")),
                Arg(name="tiers", cli_name="--tiers", multiple=True,
                    help='Tiers to try, e.g. "A,B" or repeat the flag '
                         "(default A,B,C).",
                    bind=ArgBind(target="body", name="tiers")),
                Arg(name="force", is_flag=True,
                    help="Re-fetch even if the paper already has a PDF.",
                    bind=ArgBind(target="body", name="force")),
            ],
            route=Route(method="POST", path="/papers/pdf/fetch",
                        body_style="json", response="stream"),
            render=Render(
                info_template="  [{index}/{total}] {citekey}: {status} ({source})",
            ),
        ),
        # ---- paper scratchpad --------------------------------------------
        # The static CLI's `--edit` form needs a local $EDITOR, so the remote
        # tree exposes read and non-interactive write as two plain commands.
        CommandSpec(
            name="scratchpad",
            group_path=["paper"],
            help="Print PAPER_ID's scratchpad markdown.",
            args=[
                Arg(name="paper_id", is_argument=True, required=True,
                    bind=ArgBind(target="path_param", name="paper_id")),
            ],
            route=Route(method="GET", path="/papers/{paper_id}/scratchpad"),
        ),
        CommandSpec(
            name="set-scratchpad",
            group_path=["paper"],
            help="Overwrite PAPER_ID's scratchpad body non-interactively.",
            args=[
                Arg(name="paper_id", is_argument=True, required=True,
                    bind=ArgBind(target="path_param", name="paper_id")),
                Arg(name="body", cli_name="--body",
                    help="Replacement body as a literal string.",
                    bind=ArgBind(target="body", name="body")),
                Arg(name="body_file", cli_name="--body-file",
                    help="Read replacement body from a file ('-' = stdin).",
                    bind=ArgBind(target="body_text_file", name="body")),
            ],
            route=Route(method="PUT", path="/papers/{paper_id}/scratchpad",
                        body_style="json"),
        ),
        # ---- paper similar -----------------------------------------------
        CommandSpec(
            name="similar",
            group_path=["paper"],
            help="List papers similar to PAPER_ID by embedding cosine.",
            args=[
                Arg(name="paper_id", is_argument=True, required=True,
                    bind=ArgBind(target="body", name="node_id")),
                Arg(name="limit", type="int", default=10, show_default=True,
                    bind=ArgBind(target="body", name="limit")),
                # `--type paper` is implicit for this command.
            ],
            route=Route(method="POST", path="/similar", body_style="json",
                        body_defaults={"type": "paper"}),
        ),
        # ---- paper cite --------------------------------------------------
        CommandSpec(
            name="cite",
            group_path=["paper"],
            help="Record that paper SOURCE_ID cites paper TARGET_ID.",
            args=[
                Arg(name="source_id", is_argument=True, required=True,
                    bind=ArgBind(target="body", name="source")),
                Arg(name="target_id", is_argument=True, required=True,
                    bind=ArgBind(target="body", name="target")),
                Arg(name="context",
                    bind=ArgBind(target="client_only")),
            ],
            route=Route(method="POST", path="/edges", body_style="json"),
        ),
        # ---- paper cites extract ----------------------------------------
        CommandSpec(
            name="extract",
            group_path=["paper", "cites"],
            help="Build `cites` edges (+ candidates) from cached Crossref refs.",
            args=[
                Arg(name="paper_id", cli_name="--id",
                    help="A single paper id.",
                    bind=ArgBind(target="body", name="ids", transform="singleton_list")),
                Arg(name="do_all", cli_name="--all", is_flag=True,
                    help="Extract for every paper.",
                    bind=ArgBind(target="body", name="all")),
                Arg(name="limit", type="int", help="Stop after N papers.",
                    bind=ArgBind(target="body", name="limit")),
            ],
            route=Route(method="POST", path="/papers/cites/extract",
                        body_style="json", response="stream"),
            render=Render(
                info_template="  [{index}/{total}] {id}: +{edges_added} edges, +{candidates_added} candidates",
            ),
        ),
        # ---- paper cites reconcile --------------------------------------
        CommandSpec(
            name="reconcile",
            group_path=["paper", "cites"],
            help="Resolve dangling cite_candidates against the current graph.",
            args=[],
            route=Route(method="POST", path="/papers/cites/reconcile",
                        body_style="json", response="stream"),
            render=Render(info_template=None),
        ),
        # ---- paper attach add --------------------------------------------
        CommandSpec(
            name="add",
            group_path=["paper", "attach"],
            help="Attach a file to a paper as a supplementary attachment.",
            args=[
                Arg(name="paper_id", cli_name="--paper", required=True,
                    help="Target paper id.",
                    bind=ArgBind(target="path_param", name="paper_id")),
                Arg(name="file_path", cli_name="--file", required=True,
                    type="path",
                    help="Local file to upload.",
                    bind=ArgBind(target="multipart_file_bytes", name="file")),
                Arg(name="kind", required=True,
                    help="Kind tag (supplementary-pdf|dataset|video|code|figure|other).",
                    bind=ArgBind(target="multipart_field", name="kind")),
                Arg(name="title", help="Display title (optional).",
                    bind=ArgBind(target="multipart_field", name="title")),
                Arg(name="description", help="Description (optional).",
                    bind=ArgBind(target="multipart_field", name="description")),
                Arg(name="mime_type", cli_name="--mime-type",
                    help="MIME type override.",
                    bind=ArgBind(target="multipart_field", name="mime_type")),
                Arg(name="provenance",
                    bind=ArgBind(target="multipart_field", name="provenance")),
            ],
            route=Route(
                method="POST",
                path="/papers/{paper_id}/attachments",
                body_style="multipart",
            ),
        ),
        # ---- paper attach ls ---------------------------------------------
        CommandSpec(
            name="ls",
            group_path=["paper", "attach"],
            help="List attachments for a paper.",
            args=[
                Arg(name="paper_id", cli_name="--paper", required=True,
                    help="Target paper id.",
                    bind=ArgBind(target="path_param", name="paper_id")),
            ],
            route=Route(method="GET",
                        path="/papers/{paper_id}/attachments"),
        ),
        # ---- paper attach show -------------------------------------------
        CommandSpec(
            name="show",
            group_path=["paper", "attach"],
            help="Print an attachment's metadata.",
            args=[
                Arg(name="attachment_id", is_argument=True, required=True,
                    bind=ArgBind(target="path_param", name="attachment_id")),
            ],
            route=Route(method="GET",
                        path="/attachments/{attachment_id}"),
        ),
        # ---- paper attach rm ---------------------------------------------
        CommandSpec(
            name="rm",
            group_path=["paper", "attach"],
            help="Delete an attachment (node + file + edges).",
            args=[
                Arg(name="attachment_id", is_argument=True, required=True,
                    bind=ArgBind(target="path_param", name="attachment_id")),
            ],
            route=Route(method="DELETE",
                        path="/attachments/{attachment_id}"),
        ),
    ]
