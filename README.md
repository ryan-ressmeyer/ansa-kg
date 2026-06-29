<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="logo/banner-dark.png">
    <img src="logo/banner.png" alt="ansa — Anastomotic Node Store & API" width="720">
  </picture>
</p>

# ANSA-KG

A minimal, plugin-extensible knowledge graph.

The name comes from *ansa* (Latin for "loop" or "handle"; in anatomy, a small anastomotic loop). It captures what the tool is for: weaving previously separate knowledge into a network where flow becomes possible across the joins.

## What it is

A general-purpose knowledge graph with a small core (typed nodes, edges, single-hop query DSL, FTS, embeddings) and an explicit plugin contract (schemas, importers, storage roots, enrichers, CLI commands, HTTP routes, web UI slots).

- **Host:** Python, FastAPI daemon, single-worker.
- **Storage:** SQLite + WAL by default, accessed via SQLAlchemy Core (Postgres/DuckDB swappable via dialect). Schema managed by alembic.
- **Plugins:** pip-installable Python packages discovered via [Pluggy](https://pluggy.readthedocs.io/).
- **CLI:** `ansa` — talks to the daemon over UDS, TCP, or in-process; same wire shape everywhere.
- **Web:** SvelteKit shell that the daemon serves at `/`. Plugins ship Svelte slot components alongside their Python.

The reference plugin is **`ansa-papers`** — a literature-management workflow (PDF/DOI/arXiv/BibTeX import, Crossref/Semantic Scholar metadata resolution, OCR, embeddings, Crossref-derived citation graph). Two more ship in-tree: `ansa-notes` (markdown notes attached to any node) and `ansa-collections` (curated groupings of arbitrary nodes).

## Quick start

```bash
uv sync
uv run ansa serve --host 127.0.0.1 --port 7327 --db sqlite:///./scratch.db
# in another shell
ANSA_DB_URL=sqlite:///./scratch.db uv run ansa paper import --pdf path/to/paper.pdf
ANSA_DB_URL=sqlite:///./scratch.db uv run ansa search "visual cortex"
```

Install the `ansa` CLI onto your PATH (editable, with all plugins) so you can
call it from anywhere instead of `uv run` inside the repo:

```bash
scripts/install-cli.sh
# then, from any directory:
ansa --remote kamaji search "visual cortex"
```

The script uses `uv tool install`, so the CLI lives in its own environment and
`git pull` updates it with no reinstall. If `ansa` isn't on your PATH
afterwards, run `uv tool update-shell` and restart your shell.

For the web UI:

```bash
cd web && npm install && npm run build
# the daemon mounts web/build/ at / on next start
```

A NixOS module (`services.ansa`) is shipped in `nix/` for running as a system service.

### Optional: automatic PDF fetch

After a DOI or arXiv import, ansa-papers can best-effort download a public PDF via tiered resolvers (Unpaywall, Crossref `link[]`, OpenAlex, Europe PMC, arXiv direct, bioRxiv/medRxiv). Per-import opt-out via the web UI checkbox or `ansa paper import --no-fetch-pdf`. After-the-fact: `ansa paper fetch-pdf --id <paper-id>` or `--all-missing`.

Configure via environment (defaults shown):

```
ANSA_PDF_FETCH=1                  # set to 0 to disable auto-fetch on import
ANSA_PDF_FETCH_TIERS="A,B,C"      # A=published, B=accepted, C=preprint
ANSA_PDF_FETCH_MAX_BYTES=80000000 # per-download cap
ANSA_UNPAYWALL_EMAIL=             # required for Unpaywall; resolver is skipped if unset
```

Provenance is recorded on `properties.pdf.fetched_from = {source, tier, version, url, license}` and in `_raw.pdf_fetch.candidates_tried`.

## Layout

```
packages/
├── ansa-core/          # models, repository, types, query DSL, plugin host, Graph, migrations
├── ansa-api/           # FastAPI app + uvicorn launcher (UDS + TCP)
├── ansa-cli/           # `ansa` CLI (Click), Client, `ansa serve`
└── ansa-plugin-sdk/    # Pluggy hookspecs + pytest fixtures
plugins/
├── ansa-papers/        # paper/author/attachment/cite_candidate + importers + web slots
├── ansa-notes/         # note schema + note_of edge + CRUD
└── ansa-collections/   # collection + in_collection edges
web/                    # SvelteKit shell
nix/                    # flake + uv2nix package + NixOS module
```

## Naming

- **Project / repo:** `ansa-kg`
- **Binary / CLI:** `ansa`
