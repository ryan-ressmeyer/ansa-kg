# ansa-kg — roadmap

Forward-looking planning doc. **Architecture, dev workflow, and API surface live in `CLAUDE.md`** — this doc only covers what's next and why. When something here ships, move it out of "Roadmap" and update `CLAUDE.md` if architecture changed.

## Where ansa stands

Live on kamaji at `http://kamaji:7327/` (tailnet-only). Active use: my paper library. ansa now owns PDF storage, metadata, search, and embeddings for papers I'd previously kept in the Obsidian vault — the Obsidian literature path is on its way out, not parallel.

The proximal concern is real world usage of ansa via Claude and the web UI over the tailnet. This will entail a system to decide what edges and nodes to add and how to build meaningful structure to aid in the research process. The roadmap below is what's needed to make this development phase pleasant to live in, not a new abstract phase.

## Principles still load-bearing

1. **Minimal core, plugin everything domain-specific.** What a "paper" is, where PDFs live, how to import a DOI — all plugin policy.
2. **Multigraph.** `(source, target, type)` is not unique. Evidence merges via curation, not enforcement.
3. **Filesystem-canonical artifacts, DB-canonical graph.** PDFs, sidecars, scratchpads, attachments all live as real files on disk that survive any tool.
4. **Agent access via CLI and HTTP, not a special protocol.** Same surface for the SvelteKit UI, the CLI, and agents.
5. **Provenance always recorded.** Every node and edge carries a free-form provenance string.
6. **Build edges in response to real queries.** Premature ontology kills graph projects.
7. **Opt in to structure.** Untyped nodes are fine; typed nodes get validated; strictness is a per-type choice.

## Existing AI-assisted literature workflow

The skills that drive my current paper workflow live in `~/code/agent-config/skills/` (symlinked into `~/.claude/skills/` and `~/.agents/skills/` by `agent-config/install.sh`). Each is a directory with `SKILL.md` + helper `scripts/`. They were built before ansa existed and assume a **filesystem-canonical** literature database:

```
references/
├── index.yaml                       # paper metadata (one entry per paper)
├── references.bib                   # BibTeX mirror
├── themes/<theme>.md                # cross-paper syntheses
└── <paper-id>/                      # one folder per paper, id = firstauthor-seniorauthor-year
    ├── <paper-id>.pdf
    ├── <paper-id>-summary.md        # QLMRI summary, written by paper-summarize
    ├── references.yaml              # citation graph (this paper cites …)
    ├── cited-by.yaml                # citation graph (… cites this paper)
    └── related.yaml                 # semantic-search neighbors
```

The `obsidian-literature-review` skill is a vault-flavored variant (flat layout, citekey notes with embedded PDFs in `vault/References/`) that reuses the same sub-scripts via explicit path flags.

Current skill landscape:

| Skill (`agent-config/skills/<name>/`) | What it does today | Data it writes |
|---|---|---|
| `literature-review` | Interactive orchestrator: discover → add → summarize → synthesize | Drives the others; no direct writes |
| `paper-summarize` | Reads PDF, produces QLMRI summary | `<paper-id>-summary.md`, updates `index.yaml` |
| `pdf-retrieve` | Unpaywall / PMC / arXiv / S2 open-access lookup | Downloads to `<paper-id>/<paper-id>.pdf` |
| `citation-fetch` | Metadata + citation graph via Crossref, PubMed, arXiv, S2 | `index.yaml` entry, BibTeX, `references.yaml`, `cited-by.yaml`, `related.yaml` |
| `database-search` | Grep + YAML filter over `references/` | None (read-only) |
| `database-check` | Integrity check of folder/index/bib cross-references | Auto-fixes `has_pdf` / `has_summary` flags |
| `theme-synthesize` | Cross-paper synthesis writer | `themes/<theme>.md` |
| `citation-management` | Generic Google Scholar / PubMed search + BibTeX | Standalone JSON / BibTeX output |
| `obsidian-literature-review` | Vault-flavored variant of `literature-review` | Same scripts, vault paths |

Ansa already covers most of this surface — importers replace `pdf-retrieve` + most of `citation-fetch`; FTS5 + embeddings replace `database-search`; schema + migrations replace `database-check`. The skills with **no ansa analog** are the writing ones (`paper-summarize`, `theme-synthesize`), which is why Phase A builds the scratchpad and Phase C builds notes — those are the missing substrate.

The roadmap below replaces this filesystem layout entirely. After Phase E, no skill should know about `references/<id>/` folders or `index.yaml`.

## Roadmap

Sequenced by what unblocks the next step. Each phase is a coherent shippable chunk.

### Phase A — remote routing and per-paper scratchpads

The combination that makes ansa usable from any machine for the QLMRI workflow.

**A1. `ansa connect`** — local CLI routes to a remote ansa daemon over HTTP.

- New `Client.over_http(base_url)` parallel to `over_uds` / `in_process`. Same wire shape; no new endpoints required.
- `~/.config/ansa/remotes.yaml` stores named remotes. `ansa connect <name> <url>` adds one, `ansa connect --use <name>` sets default, `ansa connect --list` / `--clear`.
- `resolve_client` precedence: `--remote` flag → `ANSA_REMOTE` env → `--socket`/`ANSA_SOCKET` → `XDG_RUNTIME_DIR` socket → `Graph.open` in-process.
- No auth — tailnet posture matches current.
- Multipart imports (`ansa paper import --pdf`) already stream over HTTP, so they work against a remote unchanged.

**A2. Per-paper scratchpad.** A known, predictable markdown file per paper, auto-created on import, owned by the human.

- Papers plugin declares a third storage root: `papers/scratchpads/{citekey}.md`.
- `properties.scratchpad_path` on the paper.
- Auto-created at import with a one-line stub (`# {citekey} — {title}\n\n`). No section structure imposed — the scratchpad is free-form until friction proves otherwise.
- Moves with `rekey` alongside the PDF and OCR sidecar. PDF moves first, then text sidecar, then scratchpad, then DB update.
- Surfaces:
  - `GET /api/papers/{id}/scratchpad` → `{path, body, mtime}`
  - `PUT /api/papers/{id}/scratchpad` → overwrites body (read/overwrite only — no patching, no section locking)
  - CLI: `ansa paper scratchpad <id>` (print), `ansa paper scratchpad <id> --edit` (open `$EDITOR` on a temp file, `PUT` on close)
  - UI: paper detail page gains a split view — PDF reader + scratchpad editor.

**A3. Dynamic remote CLI (`ansa_describe_commands`).** Local plugin installs are no longer required to drive a remote daemon.

- New hookspec: `ansa_describe_commands() -> list[CommandSpec]`. Each `CommandSpec` is a JSON-serializable description of a Click command (name, help text, arguments, options with types/defaults, target HTTP route or RPC method).
- Daemon serves `GET /api/plugins/{name}/commands` and aggregate `GET /api/commands`.
- When `ansa` runs with an active remote, it fetches the command specs once per session (cached by daemon ETag/manifest hash), generates Click groups dynamically, and dispatches each command's args back to the daemon's HTTP surface.
- Local in-process mode still uses the entry-point-registered commands (no behavior change there).
- Constraint: the daemon still owns its plugin set; what's eliminated is the local-install requirement.

**A4. Agent manifest endpoint.** Token-cheap "what tools exist" surface for agents.

- `GET /api/manifest` returns compact JSON: registered node types (required/optional fields), edge types (valid endpoints), HTTP routes including plugin routes, each with a one-line description. Few-KB payload, fetched once per agent session.
- Independent of A3 but trivially derived from the same plugin metadata.

**Verification for Phase A:** from totoro, `ansa connect kamaji http://kamaji:7327 && ansa paper import --doi <doi>` adds a paper to the kamaji daemon, auto-creates its scratchpad, and `ansa paper scratchpad <id> --edit` round-trips through the daemon over HTTP. Agent on totoro reads `/api/manifest`, then issues only manifest-derived calls.

### Phase B — `paper-summarize` rewrite

With scratchpads live, retarget the summarize workflow from filesystem to ansa.

**Before** (`agent-config/skills/paper-summarize/`): skill takes a `references/<paper-id>/` folder, reads `<paper-id>.pdf` natively, writes `<paper-id>-summary.md` next to it, and calls `update_index.py` to mark `has_summary: true` in `index.yaml`. Assumes the nested-folder layout (or the flat vault layout with explicit `--summary-path`).

**After**: skill takes a paper UUID against an ansa remote.

1. Resolve text source: prefer `properties.text` (already-extracted body); fall back to fetching the OCR sidecar via `GET /api/storage/papers/ocr/{citekey}.txt`; last resort, download the PDF via `GET /api/storage/papers/pdfs/{citekey}.pdf` and read it directly.
2. Produce the QLMRI markdown.
3. `PUT /api/papers/{id}/scratchpad` with the rendered body — single overwrite, no section logic.

No `<id>-summary.md`, no `index.yaml`, no `update_index.py`. The skill becomes a thin orchestrator: resolve UUID → fetch text → write markdown → `PUT`. The `agent-config/skills/paper-summarize/scripts/` directory shrinks to just the QLMRI rendering helper (or disappears if Claude does it inline).

This is the first real test of whether Phase A is enough — if the QLMRI workflow round-trips cleanly from totoro against the kamaji daemon, the rest of the consolidation can follow.

### Phase C — `note` and `attachment` node types

Once scratchpads are proven, generalize beyond per-paper.

**C1. `note` node type** — cross-paper / cross-anything notes. Likely lives in a new `ansa-notes` plugin (reusable across content types), not inside `ansa-papers`. Decide based on whether non-paper content types want notes by the time we get here.

- `properties.body_path` → markdown file under a `notes/` storage root.
- Edge `note_of` from `note` to any node.
- Surfaces: `POST /api/notes`, `GET|PUT|DELETE /api/notes/{id}`, plus existing edges API for attachment.

**C2. `attachment` node type** — for supplementary PDFs, datasets, videos, code, figures.

- `properties.kind` (`supplementary-pdf` | `dataset` | `video` | `code` | `figure` | …), `properties.path`, `properties.mime_type`, `properties.title`, `properties.description`.
- Edge `attached_to` from `attachment` to any node.
- Papers plugin declares `papers/attachments/<paper-citekey>/` storage root.
- UI renders by kind: PDF viewer for supplementary PDFs, video player for videos, download button for everything else. Large-file streaming may need a dedicated endpoint — check during implementation.

### Phase D — `collection` node type (project-level subsetting)

One generic type with a `kind` property — `project` | `theme` | `reading-list` | whatever — committed as a single type until we hit real friction.

- `collection` node with `properties.name`, `properties.description`, `properties.status`, `properties.kind`.
- Edge `in_collection` from any node to a `collection`. Edge properties carry per-member context (`relevance`, `role`, free-form `notes`).
- Project page in UI = collection detail with a neighbor list, filterable by member type.
- Project-level notes use C1: a `note` with `note_of` → collection node. Theme synthesis becomes "a `note` attached to a `collection` of `kind=theme`."
- The query DSL array `contains` op stays deferred — collection is the answer.

### Phase E — skill consolidation

Go from 9 literature skills to ~4, all ansa-driven. Changes happen in `~/code/agent-config/skills/` and propagate to `~/.claude/skills/` and `~/.agents/skills/` via the existing symlinks.

| New / kept (in `agent-config/skills/`) | Replaces or absorbs | Status |
|---|---|---|
| `ansa-literature-review` | `literature-review`, `database-search`, `database-check`, `citation-management` | New orchestrator over ansa CLI/HTTP |
| `paper-summarize` | (rewritten in Phase B) | Retargeted from filesystem to scratchpad |
| `theme-synthesize` | (rewritten) | Writes a `note` attached to a `collection` of `kind=theme`; no `themes/<name>.md` |
| `pdf-retrieve` | — | Kept while ansa importers still miss cases; absorb when those gaps close |
| `citation-fetch` | — | Slimmed: `fetch_metadata.py` deleted (ansa importers cover it); `fetch_citation_graph.py` kept until Phase F lands |

Explicit retirements (delete the directories, remove install hooks):

- `obsidian-literature-review` — ansa replaces the vault literature path.
- `citation-management` — duplicates `citation-fetch`; any BibTeX-export bits worth keeping move into ansa as a CLI command.
- `database-search` — superseded by `ansa search` / `ansa query`.
- `database-check` — superseded by ansa's schema + migrations + the existing `ansa paper verify` / `rekey` flows.

Skill-side data assumptions to scrub: references to `references/<id>/` folder layouts, `index.yaml`, `references.bib`, `<paper-id>-summary.md`, `themes/<name>.md`, `--database` / `--pdf-path` / `--summary-path` / `--graph-dir` flags. All of these become ansa UUIDs + HTTP calls.

### Phase F — citation graph extraction

Currently deferred ("Crossref `reference[]` and arXiv refs are noisy; importers don't build `cites` edges"). Worth revisiting now that the regression-test harness is in place — capture a handful of papers where the reference list is clean (Crossref-deposited DOIs) and prototype `cites`-edge construction with provenance `"crossref-references"`. Decide from there whether noisy is fatal or just annoying.

Until then, `cites` edges are manual or via the thin `citation-fetch` helper.

## Open questions

- **`note` plugin packaging.** Standalone `ansa-notes` plugin vs. living inside `ansa-papers` initially. Standalone if any non-paper content type wants notes by the time we get there; otherwise start in papers and extract later.
- **`attachment` streaming.** `GET /api/storage/{plugin}/{root}/{path}` already serves files. Verify it handles large video/dataset blobs with reasonable streaming behavior; if not, add a range-aware endpoint.
- **Scratchpad concurrency.** Read/overwrite via `PUT` is racy if both the UI and an agent edit at once. Likely fine for solo use; revisit with an `If-Match: <mtime>` header if a collision ever bites.
- **Citation graph go/no-go.** Decide after Phase A–C land and the regression harness gets stretched.

## Deferred (do not add speculatively)

Carried forward from `CLAUDE.md` — kept here only because the roadmap might prompt the question:

- Saved-views schema (`/api/views` returns `[]`).
- Array `contains` operator in the query DSL — collections are the answer; only add if collections fail.
- Multi-hop traversal, aggregations.
- Exports YAML mirror (filesystem-canonical backup story; emitter not written).
- `sqlite-vec` for similarity search — brute-force fine to ~10k papers.
- FTS sync via SQL triggers — Python-side sync is current posture.
- Storage API auth — tailnet-only posture.
- Crossref / arXiv response cache — raw responses already live in `properties._raw`.
- `_raw` schema validator.

## Companion docs

- `CLAUDE.md` — current architecture, dev workflow, API surface, deployment
- `README.md` — elevator pitch
- `~/.claude/skills/` — skills to be reworked in Phase E
