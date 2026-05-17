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

For the web UI:

```bash
cd web && npm install && npm run build
# the daemon mounts web/build/ at / on next start
```

A NixOS module (`services.ansa`) is shipped in `nix/` for running as a system service.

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
