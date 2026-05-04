---
Type: Reference
Tags:
---

# Research knowledge system

Design note for a self-hosted, plugin-extensible knowledge-graph tool. The first concrete use case is my own research-paper library, but the tool itself is general-purpose: a minimal graph core plus a plugin ecosystem for typed nodes, file artifacts, ingestion, enrichment, UI, and agent access. Hosted alongside the rest of [[Kamaji - Home lab]].

This supersedes the previous Paperless-centric draft. The shift is from "personal paper pipeline scaffolded by Paperless" to "general-purpose knowledge-graph core, with research papers as the first reference plugin."

## 1. My use case

I'm a vision/computational neuroscience researcher (LGN, eye tracking, V1, retinal modeling). I want one place to:

1. **Store and retrieve research artifacts** — primarily papers (PDFs + metadata), but also datasets, code links, talks, web archives, project threads.
2. **Attach structured metadata** — DOI, authors, publisher, year, abstract; eventually richer fields like methods, claims, summaries.
3. **Build connections iteratively** — `cites`, `extends`, `contradicts`, `uses_method`, `relevant_to_project`, etc. Connections accrete over time as I read and synthesize, not in advance.
4. **Subset the graph easily** — pull every paper relevant to a specific project, every claim about a concept, every paper from authors I follow. Saved queries, not hand-curated folders.
5. **Expose the graph to LLM agents** — agents on the tailnet should be able to query the graph, fetch PDF text, traverse citations, and use that context when answering questions or drafting writing.
6. **AI-assisted distillation** — extract claims from PDFs, propose edges, summarize, embed for semantic search. Always human-curated; LLM proposes, human approves.
7. **A nice web UI** — graph view, list view with filters, type-aware detail pages, PDF viewing/download. Self-hosted, accessible across my tailnet, optionally publishable later.

The longer-term goal is broader than personal use. I want this to be **open-source, general-purpose, and useful to others** with different research domains and personal organizing styles. Knowledge graphs are deeply personal — different thinkers want different schemas — so the tool's job is to provide flexibility and principles, not a fixed ontology.

## 2. Guiding design principles

In rough priority order. When in doubt, the higher principle wins.

1. **Minimal core, plugin everything domain-specific.** The core knows about nodes, edges, types, and queries. Everything else — what a "paper" is, where PDFs live, how to import a DOI, how to render a node — is a plugin. Built-in plugins are reference implementations, not privileged.
2. **Opt in to structure.** Untyped nodes are fine. Typed nodes are validated against a declarative schema. Strictness is a choice the user makes per type, not a global setting. Research is messy; the tool should accommodate that without losing the option of rigor.
3. **Bring your own files.** The graph stores *references* to files at arbitrary paths. The tool does not demand you reorganize your disk. Plugins *may* manage their own storage layouts (the papers plugin might own `pdfs/{citekey}.pdf`), but that is plugin policy, not core policy.
4. **Filesystem-canonical for artifacts, database-canonical for the graph.** Files are durable, inspectable, copyable, survive any tool. The DB is the source of truth for nodes, edges, and properties — but is rebuildable from declarative exports (YAML dump per node) so it's never a black box.
5. **Open formats only.** SQLite (single-file, ubiquitous), YAML/JSON for schemas and exports, plain files for content. No proprietary blobs. No format the user can't read with `cat`.
6. **Stable UUIDs everywhere.** Names, titles, paths, citekeys all change. UUIDs don't. Every node has one; every edge points to two.
7. **Agent access via CLI, not a special protocol.** The canonical agent surface is a well-designed CLI with structured (JSON) output. Any agent that can run `bash` can use the tool — same as `git`, `gh`, `jq`. The HTTP API is a parallel skin over the same operations for the web UI and remote consumers. No MCP, no special protocol.
8. **Build edges in response to real queries.** Premature ontology kills knowledge-graph projects. Ship a tiny seed schema; let pressure from actual use grow it.
9. **Composability over completeness.** A small tool that plays well with Obsidian, Zotero, Paperless, and the user's existing workflow beats a monolith that tries to replace all of them. Importers and exporters are how the tool earns its place.
10. **Provenance always recorded.** Every node and edge carries a free-form `source` string set by its creator (`"manual"`, `"crossref-import"`, `"claude-sonnet-4.6-extraction"`, etc.). The core does not prescribe a vocabulary or a review workflow — that's a plugin concern. But you can always ask "where did this come from?" and get an answer.
11. **Open source, useful to others.** Decisions that would optimize for my workflow but make the tool less general should be plugins, not core changes.

## 3. How the tool should be structured

### Architecture overview

```
┌─────────────────────────────────────────────────────────────┐
│  Surfaces                                                   │
│  ┌──────────┐   ┌──────────────────────┐   ┌──────────┐     │
│  │  Web UI  │   │   CLI (`ansa`)         │   │  HTTP    │     │
│  │ (SPA)    │   │   canonical agent    │   │   API    │     │
│  │          │   │   surface, JSON out  │   │          │     │
│  └────┬─────┘   └──────────┬───────────┘   └────┬─────┘     │
│       └──────────┬─────────┴────────────────────┘           │
│                  │                                          │
│  ┌───────────────▼──────────────────────────────────────┐   │
│  │  Core service (Python)                               │   │
│  │  ┌──────────────┐  ┌──────────────────────────────┐  │   │
│  │  │  Graph API   │  │  Plugin registry             │  │   │
│  │  │  CRUD/query  │◄─┤  (schemas, importers,        │  │   │
│  │  │  validation  │  │  enrichers, storage,         │  │   │
│  │  │              │  │  UI ext, agent tools)        │  │   │
│  │  └──────┬───────┘  └──────────────────────────────┘  │   │
│  │         │                                            │   │
│  │  ┌──────▼───────┐                                    │   │
│  │  │  Repository  │  pluggable: SQLite (default),      │   │
│  │  │  interface   │  Postgres, DuckDB, ...             │   │
│  │  └──────┬───────┘                                    │   │
│  └─────────┼────────────────────────────────────────────┘   │
│            ▼                                                │
│  ┌───────────────────┐    ┌──────────────────────────────┐  │
│  │  graph.db         │    │  file references on disk     │  │
│  │  (SQLite default) │    │  (paths owned by plugins or  │  │
│  └───────────────────┘    │   by the user, never by core)│  │
│                           └──────────────────────────────┘  │
└─────────────────────────────────────────────────────────────┘
```

### Core data model

| Element | Required | Notes |
|---|---|---|
| **Node.id** | yes | UUIDv7. Stable across renames, retitles, plugin churn. |
| **Node.type** | yes | String. May or may not be a registered type. |
| **Node.created_at / updated_at** | yes | UTC. |
| **Node.provenance** | yes | Free-form string set by the creator (`"manual"`, `"crossref-import"`, `"claude-sonnet-4.6-extraction"`, …). No fixed vocabulary; queryable by substring or exact match. |
| **Node.properties** | yes | JSON object. Validated against type schema if type is registered. |
| **Edge.id** | yes | UUIDv7. |
| **Edge.source / target** | yes | Node ids. |
| **Edge.type** | yes | String, optionally registered. |
| **Edge.properties / provenance** | yes | Same shape as nodes. |

Properties may be primitives, arrays, or one of a small set of **special property types** the core understands:
- `file_ref` — a file path (absolute, or relative to a configured root) plus optional `content_hash` and `managed_by_plugin`.
- `node_ref` — pointer to another node id (denormalized convenience for things like "primary author"; edges are still preferred for queryable relationships).
- `external_ref` — URI/DOI/arXiv-id with a scheme tag.

### Type system (formatted nodes)

A **type definition** is a YAML file declaring a schema:

```yaml
# types/paper.yaml (shipped by the papers plugin)
type: paper
extends: null
fields:
  title:        { type: string,    required: true }
  authors:      { type: string[],  required: true }
  year:         { type: integer,   required: false }
  doi:          { type: string,    required: false, unique: true }
  arxiv_id:     { type: string,    required: false }
  abstract:     { type: string,    required: false }
  pdf:          { type: file_ref,  required: false, managed_by: papers }
  ocr_text:     { type: file_ref,  required: false, managed_by: papers }
  citekey:      { type: string,    required: false, unique: true }
provenance_default: "manual"
completeness:
  # contributes to a 0–1 "completeness score" surfaced in the curation queue
  weight:
    title: 0.2
    authors: 0.2
    year: 0.1
    doi: 0.2
    pdf: 0.3
```

Validation is **layered**:
- Universal required fields (`id`, `type`, `created_at`, `provenance`) — hard errors.
- Type-declared `required: true` fields — hard errors.
- Type-declared optional fields — soft warnings, factor into completeness score.
- Untyped nodes — pass through with no validation.

Edge types follow the same pattern, plus optional `valid_source_types` / `valid_target_types` constraints.

### Plugin contract

A plugin is a **Python package** that registers itself via the `ansa.plugins` entry-point group and implements one or more Pluggy hookspecs. Plugins are pip-installable; the host discovers them through standard Python package metadata. This is the same pattern Datasette and pytest use, and it means a plugin author writes ordinary Python with full access to the scientific stack (PyMuPDF, sentence-transformers, anystyle, LLM SDKs).

```toml
# pyproject.toml (papers plugin)
[project]
name = "ansa-papers"
version = "0.1.0"

[project.entry-points."ansa.plugins"]
papers = "ansa_papers.plugin"
```

```yaml
# ansa_papers/plugin.yaml — declarative manifest packaged with the wheel
name: papers
version: 0.1.0
provides:
  schemas: [types/paper.yaml, types/author.yaml, edges/cites.yaml, ...]
  importers: [doi, arxiv, bibtex, pdf-drop]
  storage_roots: [pdfs/, ocr/]
  enrichers: [crossref-metadata, ocrmypdf, embed-text]
  ui_extensions: [paper-detail, paper-list-filters]
  cli_commands: [paper, author]    # registers `ansa paper ...`, `ansa author ...`
```

The six extension points:

| Point                | What it does                         | Example                                              |
| -------------------- | ------------------------------------ | ---------------------------------------------------- |
| **Schemas**          | Register node/edge types             | `paper`, `author`, `concept`, `cites`                |
| **Importers**        | External source → nodes+edges        | DOI lookup → paper node + author nodes + cites edges |
| **Storage policies** | Manage on-disk files for owned types | Papers plugin owns `pdfs/{citekey}.pdf`              |
| **Enrichers**        | Post-create / on-demand hooks        | OCR a new PDF; fetch Crossref metadata; embed text   |
| **UI extensions**    | Frontend renderers and filters       | Paper detail page with embedded PDF viewer           |
| **CLI commands**     | Register subcommands under `ansa`      | `ansa paper import --doi 10.1038/...` → paper + edges  |

Plugins receive a typed `GraphAPI` handle and a file-API scoped to their declared storage roots. **This is convention-enforced, not sandboxed** — plugins run in the host process, so a malicious plugin can do anything Python can do. The mitigations are: (a) `pip install` is a deliberate user act with the same trust posture as any other Python dependency, (b) the `GraphAPI` handle and storage-root file API are the *intended* surface and what the docs describe, (c) the storage-root file API rejects writes outside declared roots. We gave up WASM sandboxing in exchange for ecosystem fit; this is the explicit tradeoff. Heavy work like OCR (`ocrmypdf`) and embeddings (Ollama) still runs as external subprocesses where it makes sense — that's a performance and isolation choice now, not a sandbox necessity.

### Querying and subgraphs

The core query surface is a small declarative DSL (filter + traverse) compiled to SQL. Examples:

```yaml
# all papers tagged "LGN" cited by anything tagged "project:thesis"
type: paper
where:
  tags: contains "LGN"
incoming_edges:
  type: cites
  from:
    where:
      tags: contains "project:thesis"
```

A **saved view** is just a named query. This replaces the old note's "Project archetype with belongs_to_project edges" — projects are views, not a baked-in node type. (A user who wants project nodes can register them via a plugin.)

### Web UI

Single-page app. Default views, all generic:

- **Graph view** — cytoscape.js or sigma.js, with type-aware coloring, filters, focus mode.
- **List view** — sortable/filterable table; columns driven by the active type's schema.
- **Detail view** — dispatched by node type; falls back to a generic property-table renderer if no plugin-supplied renderer is registered.
- **Search** — full-text + semantic (when an embedding enricher is installed).
- **Saved views** — user-defined queries, pinned in the sidebar.

Plugins extend the UI by registering renderers. The **papers plugin** ships:
- A paper-detail page with embedded PDF viewer, author list, abstract, "cited by" / "cites" panes.
- A list-view with paper-specific filters (year range, journal, has-PDF).
- A "drop a PDF / paste a DOI" import affordance.

### CLI as the agent surface

The CLI is the canonical surface for both humans at a terminal and agents driving via `bash`. Same shape, same outputs, no parallel protocol.

Design rules:
- **Verb-noun shape**: `ansa <noun> <verb>` — `ansa node get <id>`, `ansa query run <name>`, `ansa paper import --doi ...`.
- **JSON output by default** for any command an agent might consume; `--pretty` for human reading. Errors structured on stderr.
- **Discoverable**: `ansa --help` and `ansa <subcommand> --help` are the contract. Agents read help text the way humans do.
- **Idempotent where possible**; explicit `--dry-run` on writes.
- **Plugins register subcommands** via the manifest — `ansa paper`, `ansa author` come from the papers plugin and don't exist without it.

Built-in commands (subset):

| Command                                 | Purpose                                              |
| --------------------------------------- | ---------------------------------------------------- |
| `ansa node {add,get,list,update,rm}`      | CRUD on nodes                                        |
| `ansa edge {add,get,list,rm}`             | CRUD on edges                                        |
| `ansa query run <name>`                   | Run a saved query; or `--inline <yaml>` for ad-hoc   |
| `ansa search <text> [--type <t>]`         | FTS + semantic when enricher present                 |
| `ansa neighbors <id> [--edge <t>]`        | Traverse one hop                                     |
| `ansa path <a> <b> [--max-hops N]`        | Shortest path                                        |
| `ansa type {list,show,validate}`          | Inspect registered types                             |
| `ansa plugin {list,install,enable}`       | Plugin management                                    |
| `ansa export <id-or-query>`               | Dump YAML to stdout                                  |

Plugin-added commands (papers plugin example):

| Command                                 | Purpose                                              |
| --------------------------------------- | ---------------------------------------------------- |
| `ansa paper import --doi <doi>`           | Crossref lookup → paper + author nodes + cites edges |
| `ansa paper import --pdf <path>`          | OCR + metadata-best-guess pipeline                   |
| `ansa paper text <id> [--page N]`         | Print OCR text                                       |
| `ansa paper cite <a> <b>`                 | Add `cites` edge                                     |

The HTTP API is a parallel skin over the same operations for the web UI and remote consumers — not a separate surface to learn. Tailnet-only, same firewall posture as Grafana/Paperless on kamaji.

### Where this lives on kamaji

A new NixOS module (`modules/ansa.nix`) with one systemd unit running the FastAPI app from a uv-built venv (`uv sync --frozen` at build time, then `uvicorn ansa_api:app --uds /run/ansa/ansa.sock` and a tailnet-bound TCP port). Tailnet-only, same pattern as Paperless. The CLI (`ansa`) is on `$PATH` for SSH users from the same venv, talking to the daemon over the Unix socket. The graph DB lives at `/tank/ansa/graph.db`; plugin storage roots live under `/tank/ansa/storage/<plugin-name>/`. Backed up by the existing `restic` job by adding the directory to its source list.

## 4. Implementation specifics

### Tech choices

| Layer | Choice | Why |
|---|---|---|
| Language (host) | **Python 3.12+** | Matches the scientific/LLM ecosystem plugin authors live in; avoids shimming PDF/ML libs across a sandbox boundary; `uv` makes deployment tractable |
| Web framework | `FastAPI` + `uvicorn` | Async, OpenAPI for free, ergonomic dependency injection, batteries included |
| CLI framework | `Click` (Typer optional sugar) | Subcommand registration via entry points lets plugins extend `ansa` cleanly; JSON output via custom formatter |
| DB (default) | SQLite via `sqlite3` stdlib, accessed through SQLAlchemy Core | Single-file, easy backup, FTS5 for full-text search, plenty fast at 10k–1M nodes |
| DB abstraction | **SQLAlchemy Core** (not ORM) | Postgres/DuckDB pluggable later via dialect swap; expression language gives a query builder without ORM lock-in |
| Schema validation | YAML type defs → dynamically-built Pydantic models | Pydantic v2 for the universal core, dynamic models for type-defined fields |
| Plugin runtime | **Pluggy** (entry-point discovery + hookspec/hookimpl) | The Datasette/pytest pattern — proven, well-documented, near-zero conceptual overhead for plugin authors |
| Plugin language | Python | Plugins are pip-installable packages; SDK ships hookspecs + helpers + test fixtures |
| Embeddings | local Ollama via HTTP, or `sentence-transformers` directly when GPU is available | Plugin choice; no API spend by default |
| LLM extraction | Anthropic SDK invoked from importer/enricher plugins | Bursty, benefits from strong model; user-configurable |
| Frontend | SvelteKit, built to static assets, served by FastAPI `StaticFiles` | Lightweight, fast |
| Graph viz | cytoscape.js | Mature, performant at the right scale |
| IPC (CLI ↔ daemon) | Unix socket, same HTTP/JSON contract as the API | One protocol to implement and document |
| Packaging | **`uv` workspace** (multiple packages in one repo) + NixOS flake module | Matches existing kamaji pattern; `uv sync` for dev, `uv build` for wheels, NixOS module wraps a uv-built venv |

### Repository layout (the project itself, not user data)

```
ansa-kg/                              # uv workspace
├── pyproject.toml                    # workspace root (defines members, shared deps)
├── uv.lock
├── packages/
│   ├── ansa-core/                    # graph + types + repository + query DSL + plugin host
│   │   ├── pyproject.toml
│   │   └── src/ansa_core/
│   │       ├── models.py             # Pydantic models for nodes/edges
│   │       ├── repository/
│   │       │   ├── __init__.py       # Repository protocol
│   │       │   └── sqlite.py         # SQLAlchemy Core implementation
│   │       ├── types.py              # YAML type defs → dynamic Pydantic validators
│   │       ├── query.py              # query DSL → SQLAlchemy expressions
│   │       └── plugins.py            # Pluggy host: discovery, hookspecs, capability handles
│   ├── ansa-api/                     # FastAPI app (also serves SPA static assets)
│   │   └── src/ansa_api/
│   ├── ansa-cli/                     # `ansa` Click app; talks to daemon over Unix socket
│   │   └── src/ansa_cli/
│   └── ansa-plugin-sdk/              # hookspecs, helper classes, pytest fixtures for plugin authors
│       └── src/ansa_plugin_sdk/
├── plugins/                          # first-party plugins, each its own pip-installable package
│   ├── ansa-papers/
│   │   ├── pyproject.toml            # entry-point: ansa.plugins = "ansa_papers.plugin"
│   │   ├── src/ansa_papers/
│   │   │   ├── plugin.py             # hookimpl registrations
│   │   │   ├── plugin.yaml           # manifest (schemas, storage_roots, etc.)
│   │   │   ├── schemas/              # type defs (YAML)
│   │   │   ├── importers.py          # doi, arxiv, bibtex, pdf-drop
│   │   │   ├── enrichers.py          # crossref, ocr (subprocess), embed (subprocess)
│   │   │   └── cli.py                # `ansa paper ...` Click subcommands
│   │   └── ui/                       # Svelte components compiled into web bundle
│   ├── ansa-obsidian/                # bidirectional Obsidian sync (later)
│   └── ansa-paperless/               # importer for an existing Paperless instance (later)
├── web/                              # SvelteKit SPA, built to static/, served by ansa-api
├── nix/                              # NixOS module + flake
└── docs/
```

User data lives elsewhere (`/tank/ansa/...`), kept fully separate from the codebase.

### User data layout (on kamaji)

```
/tank/ansa/
├── graph.db                            # SQLite
├── exports/                            # YAML dumps per node, regenerated on write — DR / git-friendly
│   └── {uuid}.yaml
├── storage/
│   └── papers/
│       ├── pdfs/{citekey}.pdf
│       └── ocr/{citekey}.txt
└── config/
    ├── installed-plugins.yaml
    └── views/                          # saved queries
```

The `exports/` mirror is the "filesystem-canonical" property — `graph.db` is rebuildable from it. It's what gets backed up to B2.

### Build order

#### Phase 0 — core skeleton
1. `ansa-core`: data model + SQLite repository (nodes, edges, properties, indexes, FTS5) via SQLAlchemy Core.
2. Type system: YAML type defs → dynamic Pydantic validators; layered validation (universal-required + type-required + soft warnings + completeness).
3. Query DSL → SQLAlchemy Core expressions.
4. `ansa-cli` minimal: `ansa node {add,get,list}`, `ansa edge add`, `ansa query run --inline`. JSON output by default.
5. **Verification:** create 50 nodes/edges by hand, exercise queries.

#### Phase 1 — daemon, API, plugin host, UI shell
6. `ansa-api`: FastAPI app over the same Repository, served by `uvicorn` on a Unix socket for the CLI plus tailnet TCP for remote/web.
7. Pluggy plugin host inside `ansa-core`: discover plugins via the `ansa.plugins` entry-point group, load each plugin's manifest, hand each plugin a `GraphAPI` instance and a storage-root file API scoped to its declared roots.
8. `ansa-plugin-sdk` package: hookspecs, typed helper classes wrapping `GraphAPI`, and pytest fixtures so plugin authors can test against an in-memory graph.
9. SvelteKit shell: graph view (cytoscape), list view, generic detail view, search, saved views. Built to static assets, served by `ansa-api`.

#### Phase 2 — papers plugin (the real test)
10. Schemas: `paper`, `author`; edges `cites`, `authored_by`.
11. Importers: DOI (Crossref), arXiv, BibTeX, PDF-drop with manual metadata. Each registers as `ansa paper import --doi/--arxiv/--bib/--pdf`.
12. Storage policy: `pdfs/{citekey}.pdf`, owned by the plugin's declared storage root.
13. Enrichers: Crossref metadata fetch (in-process via `httpx`), `ocrmypdf` and Ollama embeddings invoked as subprocesses (declared in manifest).
14. UI extensions: paper-detail page with PDF viewer; paper-list filters.
15. **Verification:** import ~50 real papers from my existing References vault library; confirm queries, filtering, PDF view, search.

#### Phase 3 — agent use, edge-design feedback
16. Wire Claude on the tailnet to use the `ansa` CLI via `bash` (no MCP). Confirm `--help` is enough surface for an agent to be useful.
17. Use it for real literature work for a week.
18. **Decide what edges to add based on queries that felt missing** — not before.

#### Phase 4 — deploy on kamaji
19. NixOS module wrapping a uv-built venv, single systemd unit running `uvicorn ansa_api:app`, tailnet-only firewall posture matching Paperless.
20. Add `/tank/ansa` to the restic source list.
21. Grafana dashboard for service health.

#### Phase 5 — second plugin (proves the abstraction)
22. **Obsidian plugin** — bidirectional sync: vault notes referenced by `obsidian_path` become nodes; wikilinks become edges. Validates that the plugin contract isn't secretly papers-shaped.
23. Or **Paperless adapter plugin** — keeps the existing kamaji Paperless install useful as one possible inbox, decoupled from architecture.

### Open questions / decisions deferred

- **Annotation layer.** Out of scope for v1; W3C Web Annotations format is the eventual target.
- **Multi-user.** Solo for now; a future plugin can add auth + per-user views.
- **Postgres backend.** Worth doing only when SQLite hurts; the repository abstraction keeps the door open.
- **Hosted vs. self-hosted distribution.** Long-term, a one-command Docker/Nix install for others is the goal. Not v1.
- **Vault ↔ graph linking.** Frontmatter `graph_refs: [paper:uuid, ...]` is the starting bet, same as the old design — still a good idea.

## Companion docs

- [[Kamaji - Home lab]] — host this runs on; networking + monitoring patterns.
- [[Arr stack + Jellyfin configuration]] — example of the same plugin-style "small modules with clean boundaries" pattern, applied to media.
