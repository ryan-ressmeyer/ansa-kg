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

The reference plugin is **`ansa-papers`**, a literature-management workflow for PDF, DOI, arXiv, and BibTeX imports. **`ansa-books`** represents edition-specific books, resolves ISBN metadata, preserves source scans, and provides explicit page-preserving OCR. Two other plugins ship in-tree: `ansa-notes` attaches markdown notes to any node, and `ansa-collections` groups arbitrary nodes.

## Quick start

```bash
uv sync
uv run ansa serve --host 127.0.0.1 --port 7327 --db sqlite:///./scratch.db
# in another shell
ANSA_DB_URL=sqlite:///./scratch.db uv run ansa paper import --pdf path/to/paper.pdf
ANSA_DB_URL=sqlite:///./scratch.db uv run ansa book import --isbn 9780070242548
ANSA_DB_URL=sqlite:///./scratch.db uv run ansa search "visual cortex"
```

Install the `ansa` CLI onto your PATH (editable, with all plugins) so you can
call it from anywhere instead of `uv run` inside the repo:

```bash
scripts/install-cli.sh
# then, from any directory:
ansa --remote myserver search "visual cortex"
```

The script uses `uv tool install`, so the CLI lives in its own environment and
`git pull` updates it with no reinstall. Rerun the script after a new plugin
lands; its entry point is only registered at install time. If `ansa` isn't on
your PATH afterwards, run `uv tool update-shell` and restart your shell.

For the web UI:

```bash
cd web && npm install && npm run build
# the daemon mounts web/build/ at / on next start
```

For local graph development, create a separate synthetic database (640 nodes,
1,840 edges, including disconnected nodes and a dense cluster). The seeder
requires a new `ansa-graph-*` directory and refuses to overwrite one:

```bash
uv run python tools/seed_graph_explorer.py --sandbox /tmp/ansa-graph-demo
ANSA_STORAGE_ROOT=/tmp/ansa-graph-demo/storage uv run ansa serve \
  --host 127.0.0.1 --port 7327 --db sqlite:////tmp/ansa-graph-demo/graph.db
# in another shell, from web/
npm run dev
```

Vite proxies `/api` to the local daemon; `/nodes` remains a web route. The graph
loads all non-transient nodes and their induced edges. Legend type toggles,
Only, and Show all types change visibility without rearranging positions; Show
all types keeps manually hidden nodes hidden. Legacy `?type=` links set the
legend state. Re-layout is explicit. A worker runs a component-aware force
layout while the toolbar shows an indeterminate progress indicator; settled
positions are saved for reloads in this browser session (up to 5,000 nodes).
The home graph uses Sigma 4.0.3/WebGL and Graphology. Nodes, strokes, arrows,
and text retain screen-pixel sizes when zooming. Labels are placed without
overlap in the visible canvas, with selected and neighboring nodes first;
background labels disappear while a node is selected. The cache reuses legacy
Cytoscape node positions but resets its incompatible pan/zoom once; subsequent
Sigma views restore both positions and camera.
Search matches titles, names, citekeys, and filenames in the loaded graph, even
when a node is hidden. Selecting a match reveals and centers it. Hovering or
selecting a node emphasizes its immediate relationships; Focus selection shows
only that node's neighborhood without reloading or rearranging the graph. Clear
focus restores the browse camera and type visibility. Choosing a search result
outside focus exits focus before centering the result. The selection preview
shows paper metadata and a short abstract, with grouped, direction-aware
connections. Choose a connection to preview and center it without leaving the
graph, or use Open paper/Open page to navigate; a PDF link appears when a local
file is available. UUID and raw properties are under a disclosure. Additional
connections can be revealed in batches.

A NixOS module (`services.ansa`) is shipped in `nix/` for running as a system service.

### Optional: automatic PDF fetch

After a DOI or arXiv import, ansa-papers can best-effort download a public PDF via tiered resolvers (Unpaywall, Crossref `link[]`, OpenAlex, Europe PMC, arXiv direct, bioRxiv/medRxiv). Per-import opt-out via the web UI checkbox or `ansa paper import --no-fetch-pdf`. After-the-fact: `ansa paper fetch-pdf <paper-id>` or `--all-missing`.

Configure via environment (defaults shown):

```
ANSA_PDF_FETCH=1                  # set to 0 to disable auto-fetch on import
ANSA_PDF_FETCH_TIERS="A,B,C"      # A=published, B=accepted, C=preprint
ANSA_PDF_FETCH_MAX_BYTES=80000000 # per-download cap
ANSA_UNPAYWALL_EMAIL=             # required for Unpaywall; resolver is skipped if unset
ANSA_CONTACT_EMAIL=               # embedded as mailto: in the User-Agent for polite Crossref/S2 access; falls back to the project URL if unset
```

Provenance is recorded on `properties.pdf.fetched_from = {source, tier, version, url, license}` and in `_raw.pdf_fetch.candidates_tried`.

### Books

`ansa-books` creates one `book` node per edition. Import by ISBN, PDF, or a BibTeX `@book` entry:

```bash
ansa book import --isbn 9780070242548
ansa book import --pdf "Introduction to Fourier Optics.pdf"
ansa book import --bib books.bib
```

PDF imports preserve the uploaded bytes. Scanned books receive only bounded front-matter OCR during import; full OCR is explicit:

```bash
ansa book enrich BOOK_ID --ocr
ansa book text BOOK_ID --pages 30-42
ansa book search-text BOOK_ID "Fraunhofer approximation"
```

Open Library is the default ISBN and cover provider. Set `ANSA_GOOGLE_BOOKS_API_KEY` to let Google Books fill metadata missing from Open Library. Book citations reuse the `cites` edge and are manual in v1. Supplementary files reuse `attachment` nodes.

## Remote knowledge graph & agents

In practice I run the daemon on an always-on host and treat it as a personal
paper database that follows me across machines. The daemon binds a TCP port —
tailnet-only is a supported mode, see the NixOS module's `tailnetOnly` — and
every client talks the same wire shape whether it's in-process, over a Unix
socket, or across the network.

Point the CLI at the remote once, then work against it from anywhere:

```bash
ansa connect add myserver http://myserver:7327 --use
ansa paper import --doi 10.1234/abcd    # lands on the remote
ansa search "visual cortex"             # queried against the remote
```

Because the CLI rebuilds its command tree from the daemon's `/api/commands`, a
remote-only install exposes exactly the commands the server's plugins provide —
no local plugin install needed.

**Driving it from an agent.** The CLI emits machine-readable output and the
daemon exposes the same operations over HTTP, so an LLM agent (or any script)
can import papers, search, read summaries, and write notes without scraping a
UI. This is how I mostly use ANSA: as the backing store for a
literature-review workflow where agents add papers by DOI/PDF, summarize them,
and synthesize themes across the graph — all against the one shared remote.

Output is JSON on stdout: compact when piped or captured, indented on a
terminal (or with `--pretty`). A failed request prints
`{"error": ..., "status": ...}` to stderr (`status` is the daemon's HTTP status,
when there is one) and exits 2 for a missing node, 1 otherwise; a usage error
prints Click's plain-text message and exits 2. An unreachable daemon, or no
backend configured at all, is an error, never an empty result.

### Response shapes

Three families of response carry a node, and they are not identical. Every one
of them keys the node's id on `id`:

| Call | Shape |
|---|---|
| `node list` / `node get` / `query run` / `orphans list` | `{id, type, properties, provenance, created_at, updated_at}` |
| `search` | `{id, node_id, type, score, snippet, title, citekey, year}` — no `properties`; `citekey`/`year` are null for nodes without them |
| `similar` | `{id, node_id, type, score}` — fetch the node if you need more |
| `neighbors` | `{edge, node}`, where `node` is the full shape above |
| `collection members` / `GET /api/nodes/{id}/notes` | the full node shape plus per-membership extras (`edge_id`, `edge_properties`, `body_preview`) |

`search` and `similar` also emit `node_id` alongside `id` for callers written
before `id` existed; prefer `id`.

**Lean by default.** `node get`, `node list`, `query run`, `neighbors`, and
`collection members` strip `_raw`, `embedding`, and `text` — a paper's
embedding alone is 768 floats, and one paper's `node get` drops from ~52 KB to
~5 KB, so the full shape is far too large to read in an agent's context. Pass `--full` to keep them, or `--fields title,year,citekey`
to project down to named keys. Over HTTP the wire default is unchanged;
opt in with `?summary=true`.

## Layout

```
packages/
├── ansa-core/          # models, repository, types, query DSL, plugin host, Graph, migrations
├── ansa-api/           # FastAPI app + uvicorn launcher (UDS + TCP)
├── ansa-cli/           # `ansa` CLI (Click), Client, `ansa serve`
└── ansa-plugin-sdk/    # Pluggy hookspecs + pytest fixtures
plugins/
├── ansa-papers/        # paper/author/attachment/cite_candidate + importers + web slots
├── ansa-books/         # edition books + ISBN metadata + OCR + web slots
├── ansa-notes/         # note schema + note_of edge + CRUD
└── ansa-collections/   # collection + in_collection edges
web/                    # SvelteKit shell (src/app.css = design tokens + base styles; responsive, dark-mode aware)
nix/                    # flake + uv2nix package + NixOS module
```

## Naming

- **Project / repo:** `ansa-kg`
- **Binary / CLI:** `ansa`

## Status

ANSA is a personal project I build for my own research workflow. It's shared in
case it's useful to someone, but it is not a supported product: there's no
roadmap, no stability guarantees, and I may change or break things to suit my
own needs. Issues and PRs are welcome, but I can't promise timely responses.

If it saves you some time, you can buy me a coffee:

[![Buy Me A Coffee](https://img.shields.io/badge/Buy%20Me%20A%20Coffee-donate-yellow.svg?style=flat-square&logo=buy-me-a-coffee)](https://buymeacoffee.com/ryanress)
