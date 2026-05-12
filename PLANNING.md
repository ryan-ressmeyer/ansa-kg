# ansa-kg — roadmap

Forward-looking planning doc. **Architecture, dev workflow, and API surface live in `CLAUDE.md`** — this doc only covers what's next and why. When something here ships, leave just a summary description of the changes in "Roadmap" and update `CLAUDE.md` if architecture changed.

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

The combination that makes ansa usable from any machine for the QLMRI workflow. Split into four stages, each its own PR / session. Start a fresh session for each stage — the context cost of carrying earlier stages is not worth it.

#### Stage A1 — HTTP transport, remotes config, agent manifest

**Shipped:** `Client.over_http(base_url)`, `~/.config/ansa/remotes.yaml` + `ansa connect` group, `--remote` / `ANSA_REMOTE`, and `GET /api/manifest`. Resolution precedence: remote → socket → in-process. All core commands route through `Client`, so they work against a remote unchanged.

The plumbing that makes "talk to a remote daemon" a first-class CLI mode. Smallest, no schema changes, unblocks everything below.

**HTTP client.**

- New `Client.over_http(base_url, *, timeout=...)` parallel to `over_uds` / `in_process`. Same method surface; uses `httpx.Client(base_url=...)` instead of a UDS transport.
- Multipart imports (`ansa paper import --pdf`) stream over HTTP unchanged — verify in tests, don't refactor.

**Remotes config.**

- `~/.config/ansa/remotes.yaml`:
  ```yaml
  default: kamaji
  remotes:
    kamaji: { url: http://kamaji:7327 }
  ```
- New `ansa connect` group: `add <name> <url> [--use]`, `--use <name>` (sets default), `--list`, `remove <name>`, `--clear`.
- Root `ansa` group gains `--remote NAME`; new env var `ANSA_REMOTE`.
- `resolve_client` precedence: `--remote` flag → `ANSA_REMOTE` env → config default → `--socket` / `ANSA_SOCKET` → `XDG_RUNTIME_DIR` socket → `Graph.open` in-process.
- No auth — tailnet posture matches current.

**Agent manifest endpoint.**

- `GET /api/manifest` returns compact JSON:
  ```
  { version, node_types[{name, required[], optional[], description}],
    edge_types[{name, valid_source_types[], valid_target_types[]}],
    routes[{method, path, summary}],
    plugins[{name, version, description}] }
  ```
- Built from `TypeRegistry`, `app.routes` filtered to `/api/*`, and `PluginHost.info()`. No new state. Few-KB payload, fetched once per agent session.

**Verification for A1.** From totoro: `ansa connect add kamaji http://kamaji:7327 --use && ansa node list --type paper --limit 3` returns kamaji rows. `curl http://kamaji:7327/api/manifest` returns the catalog. All core commands (`ansa node|edge|query|search|fts|db`) work against the remote with no further changes — they already go through `Client`.

#### Stage A2 — per-paper scratchpad

**Shipped:** Papers plugin declares a `scratchpads` storage root. `GET /api/papers/{id}/scratchpad` lazily materializes `papers/scratchpads/{citekey}.md` with a `# {citekey} — {title}\n\n` stub and stamps `properties.scratchpad_path`; `PUT` overwrites. `Client.get_scratchpad` / `put_scratchpad` and `ansa paper scratchpad <id> [--edit]` cover CLI. `rekey` moves the scratchpad after the sidecar (warn + continue on missing/failure).

**Web shipped:** paper detail page is a 50/50 split — left pane keeps the existing detail view (metadata, abstract, PDF iframe, similar, cites/cited-by); right pane is a monospace plaintext scratchpad editor that loads via `GET` on mount, PUTs on an explicit Save button (disabled when unchanged), and shows a relative "saved …" indicator from the returned `mtime`.

A known, predictable markdown file per paper, owned by the human. Depends on A1 only for testing from totoro; nothing in A2 requires A1 to merge first if priorities shift.

- Papers plugin declares a third storage root: `papers/scratchpads/{citekey}.md`.
- `properties.scratchpad_path` on the paper (set when the file is first materialized).
- **Lazy creation:** the file is materialized on first `GET /api/papers/{id}/scratchpad` with a one-line stub (`# {citekey} — {title}\n\n`). No backfill step, no auto-create at import. No section structure imposed.
- Moves with `rekey` alongside the PDF and OCR sidecar **iff present** (lazy creation means most existing papers won't have one yet). Order: PDF → text sidecar → scratchpad → DB update.
- Surfaces:
  - `GET /api/papers/{id}/scratchpad` → `{path, body, mtime}` (creates stub on first hit)
  - `PUT /api/papers/{id}/scratchpad` → overwrites body (read/overwrite only — no patching, no section locking)
  - CLI: `ansa paper scratchpad <id>` (print), `ansa paper scratchpad <id> --edit` (open `$EDITOR` on a temp file, `PUT` on close)
  - UI: paper detail page gains a split view — PDF reader + scratchpad editor.

**Verification for A2.** From totoro against the kamaji daemon: `ansa paper scratchpad <id> --edit` round-trips. Rekeying a paper that has a scratchpad renames the file alongside the PDF; rekeying one that doesn't is a no-op for scratchpads.

#### Stage A3a — HTTP endpoint coverage for paper subcommands

**Shipped:** every `ansa paper …` subcommand now dispatches through an HTTP route. Routes added on the papers plugin (all under `/api/papers/`):

- `POST /{id}/verify`, `POST /verify` (bulk) — single returns a `VerifyResult` dict; bulk is `StreamingResponse` NDJSON (`{type:info}` per paper, terminal `{type:result, total, matched, skipped, failed, dry_run, results}`).
- `POST /{id}/rekey`, `POST /rekey` (bulk) — single returns a `RekeyResult` dict; bulk streams the same shape with a `{scanned, changed, dry_run, results}` result.
- `POST /{id}/enrich`, `POST /enrich` (bulk) — body selects kinds (`ocr` / `refresh_text` / `embed`). Single returns a per-kind dict; bulk streams per-kind info events and a terminal `{ocr?, embed?, refresh_text?}` result.
- `POST /extract` — multipart PDF upload, returns the `ExtractedMeta` dict (no DB write).

Client methods: `verify_paper` / `verify_papers` (iter), `rekey_paper` / `rekey_papers`, `enrich_paper` / `enrich_papers`, `extract_pdf`. The bulk methods return an `Iterator[dict]` over NDJSON events; the streaming primitive (`_SyncBackend.stream_lines` + `Client._request_stream`) is general — any future plugin's bulk endpoint can reuse it.

CLI: `paper verify`, `paper rekey`, `paper enrich`, `paper extract` rewired through `Client`. Stdout/stderr byte-identical to legacy on a scratch DB (verified by stash-and-diff). `paper extract` uses an in-process `sqlite:///:memory:` fallback so it doesn't drop a `graph.db` in CWD when no daemon is configured.

**Verified.** `uv run pytest` clean (214 passed). Manual: `ansa paper {verify,rekey,enrich,extract}` byte-identical before/after the rewire. Remote-mode verification against kamaji deferred until A3a+A3b deploy together.

#### Stage A3b — dynamic remote CLI (`ansa_describe_commands`)

**Shipped:**

- New hookspec `ansa_describe_commands() -> list[CommandSpec]` and the matching pydantic models in `ansa_plugin_sdk.command_spec` (`CommandSpec` / `Arg` / `ArgBind` / `Route` / `Render`). Specs describe Click args (positional vs option, types, defaults, flags, dual flags via `flag_pair`) and how each arg lands on the wire (`path_param` / `query` / `body` / `multipart_field` / `multipart_file_bytes` / `client_only`). Small extras: `transform="singleton_list"` (for `--id X → ids:[X]`) and `Route.body_defaults` (for constants like `type=paper`).
- `ansa-papers` implements the hook for every `paper …` subcommand. Core commands are described in `ansa_api.command_specs.core_command_specs` and served alongside plugin specs.
- Daemon serves `GET /api/commands` (aggregate, with `ETag` header; honors `If-None-Match → 304`) and `GET /api/plugins/{name}/commands` (per-plugin).
- Output-shape unification: paper single-id verify/rekey/enrich routes and the bulk routes' `result` events now return the exact JSON the static CLI prints (trim/wrap logic lives in `ansa_papers.api`, not the CLI). Both static and dynamic CLI render via plain `json.dumps`.
- Client-side: `ansa_cli.dynamic` fetches specs lazily from a custom `click.Group` (`_AnsaGroup`) whose `parse_args` peeks for `--remote`/`ANSA_REMOTE`/config-default and installs dynamic commands before Click handles `--help`. Cache at `${XDG_CACHE_HOME:-~/.cache}/ansa/commands/<remote>-<etag>.json`.
- Fallback: any error fetching `/api/commands` (404, network) silently falls through to locally-installed static commands. A remote-only install (no `ansa-papers` locally) hits an empty `paper` tree when the daemon doesn't expose the endpoint.

**Verification.** `uv run pytest` clean (235 passed). Static CLI smoke against an in-process graph produces the new server-side shape end-to-end. Remote-mode verification against kamaji deferred until A3a+A3b deploy together.

**Overall verification for Phase A.** From totoro: `ansa connect add kamaji http://kamaji:7327 --use && ansa paper import --doi <doi>` adds a paper to the kamaji daemon and `ansa paper scratchpad <id> --edit` round-trips through the daemon over HTTP. Agent on totoro reads `/api/manifest`, then issues only manifest-derived calls.

### Phase B — `paper-summarize` rewrite

With scratchpads live, retarget the summarize workflow from filesystem to ansa.

**Before** (`agent-config/skills/paper-summarize/`): skill takes a `references/<paper-id>/` folder, reads `<paper-id>.pdf` natively, writes `<paper-id>-summary.md` next to it, and calls `update_index.py` to mark `has_summary: true` in `index.yaml`. Assumes the nested-folder layout (or the flat vault layout with explicit `--summary-path`).

**After**: skill takes a paper UUID against an ansa remote.

1. Resolve text source: prefer `properties.text` (already-extracted body); fall back to fetching the OCR sidecar via `GET /api/storage/papers/ocr/{citekey}.txt`; last resort, download the PDF via `GET /api/storage/papers/pdfs/{citekey}.pdf` and read it directly.
2. Produce the QLMRI markdown.
3. `PUT /api/papers/{id}/scratchpad` with the rendered body — single overwrite, no section logic.

No `<id>-summary.md`, no `index.yaml`, no `update_index.py`. The skill becomes a thin orchestrator: resolve UUID → fetch text → write markdown → `PUT`. The `agent-config/skills/paper-summarize/scripts/` directory shrinks to just the QLMRI rendering helper (or disappears if Claude does it inline).

This is the first real test of whether Phase A is enough — if the QLMRI workflow round-trips cleanly from totoro against the kamaji daemon, the rest of the consolidation can follow.

**Shipped:**

- `agent-config/skills/paper-summarize/SKILL.md` rewritten end-to-end. New flow: resolve UUID (or citekey/title via `ansa query` / `ansa search`) → fetch text from `properties.text` (a `file_ref` pointing at `papers/ocr/<citekey>.txt`, fetched via `Client.get_file`), falling back to `properties.pdf` → render QLMRI markdown → `GET /api/papers/{id}/scratchpad` to check for human content → `PUT` the body with a short inline `Client.put_scratchpad` call. Step 7 ("next papers") replaced the old `references.yaml`/`cited-by.yaml`/`related.yaml` traversal with `ansa paper similar` (semantic) plus a `cites`-edge pointer that's still future-tense until Phase F.
- `agent-config/skills/paper-summarize/scripts/` directory deleted — both `update_index.py` and `update_bibtex.py` only mutated `index.yaml` / `references.bib`, which are gone. No piece worth saving; BibTeX export from ansa is a different shape and belongs in ansa itself if/when wanted.
- `obsidian-literature-review` left untouched — its retirement is Phase E.
- Verified against kamaji with paper `019e00e6-7f45-7c13-a058-77b301365be6` (`chklovskii2004maps`): scratchpad PUT round-trips via both `Client` and `ansa paper scratchpad`, OCR sidecar fetch yielded ~74 KB of body text. Test scratchpad reverted to its auto-stub after verification.

**Follow-ups noted, deferred:**

- `ansa paper scratchpad <id> --body-file <path>` would let the skill avoid the inline-Python `put_scratchpad` call. Not in Phase B; ergonomics only.
- The "HTTP API surface" section of `CLAUDE.md` describes `properties.text` ambiguously ("body text"); it's actually a `file_ref` dict. Worth a one-line clarification next time that section is touched.

### Phase C — `note` and `attachment` node types

Once scratchpads are proven, generalize beyond per-paper. **Decision locked in:** `note` lives in a **new `ansa-notes` plugin**, not in `ansa-papers` — notes are general-purpose, attachable to any node type, and shouldn't carry a papers-shaped dependency. Same posture applies to `attachment` (see C2).

**C1. `note` node type — new `ansa-notes` plugin.**

- Plugin layout mirrors `ansa-papers`: `plugins/ansa-notes/src/ansa_notes/` (Python: hookimpls, schemas, importers, routes) + `plugins/ansa-notes/web/` (manifest.js + Svelte slot components).
- Node schema (`schemas/note.yaml`): `title: string (required)`, `body: file_ref (managed_by: notes)` pointing at `notes/<note-id>.md` under storage, `tags: string[] (optional)`, `created_at` / `updated_at` from the base node model.
- Edge `note_of` from `note → any node`. Multigraph-allowed; multiple notes per target are fine.
- Storage root: `notes/` (declared via `ansa_storage_roots`). One markdown file per note keyed by note UUID. Use the same `file_ref` pattern as `paper.text`/`paper.pdf`.
- HTTP routes (all under `/api/notes`):
  - `POST /api/notes` — `{title, body, tags?, attach_to?: uuid}` creates the node, writes the markdown to storage, and (if `attach_to` given) creates a `note_of` edge.
  - `GET /api/notes/{id}` — node + resolved body string.
  - `PUT /api/notes/{id}` — `{title?, body?, tags?}`; partial updates. Body PUT overwrites markdown wholesale (same shape as scratchpad).
  - `DELETE /api/notes/{id}` — deletes node, all `note_of` edges, and the markdown file.
  - `GET /api/nodes/{id}/notes` — convenience: notes attached to a given target node. Implementable via existing edge query, but worth a sugar route for the UI's per-node note panel.
- `Client` mirrors: `create_note`, `get_note`, `update_note`, `delete_note`, `list_notes_for(node_id)`.
- CLI: `ansa note add --target <uuid> --title ... [--body-file ...]`, `ansa note ls [--target <uuid>]`, `ansa note show <id>`, `ansa note edit <id>` (opens `$EDITOR`), `ansa note rm <id>`. Static commands locally, dynamic via `ansa_describe_commands` for remote-only CLIs.
- **Note UI (new in the SvelteKit shell).** Notes are a first-class type with their own routes — they are not a sidebar widget on paper pages:
  - `/notes` — list view (table) with title, target type/title, tags, updated_at. Search box hits FTS once notes are indexed (add `note` to the FTS pipeline; see CLAUDE.md "Adding another type to FTS").
  - `/notes/[id]` — detail view: rendered markdown body, edit button, target node link, tag chips.
  - `/notes/new?target=<uuid>` — create form prefilled with a target.
  - Plugin slots: `detail/note` (renders markdown body + edit affordance), `list-columns/note`, `list-filters/note` (tag filter, target-type filter).
  - **Cross-plugin slot consumption.** Paper detail pages should show notes attached to that paper. Two options worth weighing in implementation: (a) add a generic `node-notes-panel` slot that any node's detail page can mount, fed by `GET /api/nodes/{id}/notes`; (b) have `ansa-notes` register a slot under the host's `detail/<any-type>` namespace. Lean toward (a) — keeps the contract symmetric and avoids notes-plugin knowing about every other type. Decide on the spike.
- FTS: extend `Graph._fts_resync_node` dispatch to handle `note` (title + body). Body is on disk → resync needs to read storage. Acceptable cost; see "FTS sync is Python-side, not SQL triggers" in CLAUDE.md.

**C2. `attachment` node type — also `ansa-notes`? Or stays close to papers?**

Decision left for spike-time, but the user wants attachments addable from the web UI regardless of which plugin owns them. Options:

1. **Fold into `ansa-notes` → rename to `ansa-aux` (or `ansa-annotations`).** Same plugin owns "things that hang off other nodes." Simpler dependency story.
2. **Separate `ansa-attachments` plugin.** Clean single-responsibility; symmetric with notes.
3. **Keep in `ansa-papers`.** Rejected up front — attachments are general (datasets/videos/code), not paper-specific.

Pick during C2 implementation. Schema, edges, storage layout per the previous spec:

- `properties.kind` (`supplementary-pdf` | `dataset` | `video` | `code` | `figure` | `other`), `properties.path` (`file_ref`), `properties.mime_type`, `properties.title`, `properties.description`.
- Edge `attached_to` from `attachment → any node`.
- Storage root: `attachments/<attachment-id>/<filename>` — id-keyed, not citekey-keyed, so attachments can hang off any node type (collections, notes, future types) not just papers.
- HTTP:
  - `POST /api/attachments` — multipart with `file` + JSON metadata fields; creates node, writes file, optionally edges to a target.
  - `GET /api/attachments/{id}` — metadata.
  - `GET /api/attachments/{id}/content` — streams bytes (sets `Content-Type` from `mime_type`). Large files: use `StreamingResponse` with chunked reads from the storage path.
  - `DELETE /api/attachments/{id}` — node + file + edges.
  - `GET /api/nodes/{id}/attachments` — convenience for per-node UI.
- **Attachment UI — web-first.** This is the explicit user requirement: attachments must be addable through the web UI, not CLI-only.
  - Per-node detail page gets an "Attachments" panel (parallel to the notes panel, same generic slot pattern as C1).
  - Panel has an upload control: file picker → `POST /api/attachments` multipart → optimistic refresh.
  - Render-by-kind: inline PDF viewer (existing `<embed>` / `pdf.js`), `<video>` for videos, syntax-highlighted view for code, download button for `other`/`dataset`.
  - Detail page `/attachments/[id]` for direct linking and metadata edits.
  - List view `/attachments` with kind filter.

**Order of work, suggested.** C1 first (notes), end-to-end including web UI, then C2 (attachments) builds on the same "thing-that-hangs-off-a-node" pattern. Verifying C1 against kamaji before starting C2 lets us catch the cross-plugin slot question early.

**Shipped (C1):**

- New `plugins/ansa-notes` workspace member with `notes = "ansa_notes.plugin"` entry point. Plugin declares the `notes` storage root and registers `note` (node) + `note_of` (edge, `valid_source_types: [note]`, target unconstrained — notes attach to any node type) schemas.
- HTTP surface under `/api/notes` (`POST`, `GET/PUT/DELETE /{id}`) plus the convenience `GET /api/nodes/{id}/notes`. Bodies live at `notes/notes/<note-id>.md` (UUID-keyed so they never need to rename); `properties.body` carries a `file_ref` pointing at the same path. `Client.create_note` / `get_note` / `update_note` / `delete_note` / `list_notes_for` mirror the routes.
- Static CLI (`ansa note add/ls/show/edit/rm`) plus `ansa_describe_commands` specs for the dynamic remote CLI. `--body-file` is local-only (the dynamic CLI doesn't have a path → body-string bind); remote-only CLIs author bodies via `ansa note edit`.
- FTS: `Graph._fts_resync_node` dispatches `note → _fts_resync_note`, which reads the markdown body off disk and indexes `(title, body, tags-as-authors_text)`. `rebuild_fts` now walks notes alongside papers.
- Web: new SvelteKit routes `/notes`, `/notes/[id]`, `/notes/new?target=<uuid>`, a "Notes" nav link in the layout, and a host-level `NodeNotesPanel` mounted on every non-note node detail page (calls `GET /api/nodes/{id}/notes`, "Add note" links to `/notes/new?target=…`). The cross-plugin slot question landed on **option (a)** from the planning doc: the panel is a host component, not a notes-plugin slot, so cross-type symmetry holds and the notes plugin doesn't enumerate target types.
- Tests: `tests/ansa_notes/` covers CRUD, edge cascade on delete, FTS index/update/delete/rebuild, storage file lifecycle, and the convenience route. Full suite is 268 passing (was 251 + 17 new — one pre-existing CLI test that used `--type note` as a stand-in untyped name was retyped to `widget` because `note` is now a registered type with a required `title`).

**Shipped (C2):**

- **Scope narrowed.** Discussion at spike-time landed on paper-only supplements (supp PDFs, datasets, videos, code, figures) — not generic "attach to any node" — so attachments live in `ansa-papers`, not a standalone plugin. Notes stay general (any target via `note_of`); attachments are paper-bound via `attached_to` (`valid_target_types: [paper]`).
- Schemas: `attachment` node (`filename`, `kind`, `mime_type?`, `title?`, `description?`, `file: file_ref`, `size_bytes`) and the constrained `attached_to` edge in `ansa-papers`. Plugin declares a fourth storage root `attachments/`.
- Storage layout: `papers/attachments/<paper-id>/<filename>`. Id-keyed (not citekey-keyed) so `rekey` doesn't need to touch attachments; filenames are sanitized server-side (strip path components, reject `.`/`..`/empty); collision within a paper folder returns 409.
- HTTP surface:
  - `POST /api/papers/{paper_id}/attachments` (multipart: `file` + `kind`/`title?`/`description?`/`mime_type?`/`provenance?`).
  - `GET /api/papers/{paper_id}/attachments` (list, walks incoming `attached_to`).
  - `GET /api/attachments/{id}` (metadata).
  - `PATCH /api/attachments/{id}` (title / description / kind edits; no file replace).
  - `GET /api/attachments/{id}/content` (`StreamingResponse` chunked from disk, `Content-Type` from `mime_type`, `Content-Disposition: attachment; filename=...`). No `Range:` support — first deferred follow-up; revisit when real videos choke.
  - `DELETE /api/attachments/{id}` (node + file + edges; file unlink mirrors notes' `graph.storage.resolve(...)`).
- `Client.create_attachment / list_attachments_for / get_attachment / get_attachment_content / update_attachment / delete_attachment`. The content method reads bytes via the raw backend, parallel to `get_file`.
- CLI: `ansa paper attach add/ls/show/rm` (nested subgroup under `paper`). Static commands plus `ansa_describe_commands` specs; the spec for `add` uses `multipart_file_bytes` (already supported via `paper extract`/`paper import --pdf`).
- Web: per the explicit "must be addable from the paper node page" requirement, an `AttachmentsPanel.svelte` ships inside `plugins/ansa-papers/web/` and renders inline in `PaperDetail.svelte` — file picker + kind dropdown + title/description fields above a row-per-attachment list with **Download** (`<a href="/api/attachments/{id}/content" download>`) and **Delete** affordances. A dedicated `web/src/routes/attachments/[id]/+page.svelte` viewer provides kind-aware preview (PDF iframe, `<video>`, `<img>`, `<pre>` for text-like, "download only" otherwise) and a Patch-backed metadata-edit form. No plugin slot for `detail/attachment` — the dedicated route is the entry point and the panel handles in-flow listing.
- FTS: deferred (binary blobs, title-only indexing not yet worth the wiring). `Graph._fts_resync_node` doesn't dispatch on `attachment`. Revisit if attachments grow searchable text fields.
- Tests: `tests/ansa_papers/test_attachments.py` (15 cases) covers CRUD, filename sanitization, collision 409, content streaming, paper-scoped list, paper-delete edge cascade, and the `attached_to → [paper]` target-type constraint.

**Deploy posture.** C1 + C2 batch together — one flake bump + `rebuild` on kamaji.

### Phase D — `collection` node type (project-level subsetting)

One generic type with a `kind` property — `project` | `theme` | `reading-list` | whatever — committed as a single type until we hit real friction.

- `collection` node with `properties.name`, `properties.description`, `properties.status`, `properties.kind`.
- Edge `in_collection` from any node to a `collection`. Edge properties carry per-member context (`relevance`, `role`, free-form `notes`).
- Project page in UI = collection detail with a neighbor list, filterable by member type.
- Project-level notes use C1: a `note` with `note_of` → collection node. Theme synthesis becomes "a `note` attached to a `collection` of `kind=theme`."
- The query DSL array `contains` op stays deferred — collection is the answer.

**Shipped (D):**

- **Packaging.** Standalone `ansa-collections` plugin (not folded into notes) — collections are general-purpose like notes but orthogonal in concern, and the file shape didn't justify sharing a module.
- Schemas: `collection` node (`name` required; `description`, `status`, `kind` optional — all free-form strings, no enum enforcement) and `in_collection` edge with optional `relevance: float`, `role: string`, `notes: string`. `valid_target_types: [collection]`; `valid_source_types` intentionally omitted so any node may be a member. No `file_ref` — collections are pure graph entities.
- HTTP surface under `/api/collections`:
  - `POST /api/collections`, `GET /api/collections?kind=&status=&limit=`, `GET /api/collections/{id}` (node + `member_count` + `member_types` + first 20 `member_preview`), `PATCH /api/collections/{id}`, `DELETE /api/collections/{id}`.
  - `POST /api/collections/{id}/members` (idempotent at the (member, collection) level — duplicate add returns the existing edge unchanged), `DELETE /api/collections/{id}/members/{node_id}`, `GET /api/collections/{id}/members?type=`.
  - `GET /api/nodes/{id}/collections` convenience (mirrors `/api/nodes/{id}/notes`).
  - Edge PATCH not exposed — UI does delete-and-re-add when a role/relevance/notes change is needed. Revisit if real curation friction shows up.
- `Client.{create,list,get,update,delete}_collection`, `add_collection_member` / `remove_collection_member` / `list_collection_members` / `list_collections_for`. CLI: `ansa collection {add, ls, show, rm, add-member, rm-member, members}`. Static commands plus `ansa_describe_commands` specs.
- FTS: `_fts_resync_collection` indexes `name` (as title) + `description` (as abstract); dispatch added to `_fts_resync_node`; `rebuild_fts` walks collections alongside papers and notes.
- Web (first-class type): `/collections`, `/collections/new`, `/collections/[id]` routes (parallel to `/notes`); nav link added. `CollectionDetail.svelte` does inline edit of name/description/status/kind, an add-member form (paste node id; typeahead is the host panel's job), and a member list grouped by node type with role/relevance/notes shown per edge. **Cross-plugin per-node panel**: `web/src/lib/NodeCollectionsPanel.svelte` (host-level, parallel to `NodeNotesPanel`) mounted unconditionally on every non-collection node detail page — shows current memberships, has "+ Add to collection" with a filter input over `GET /api/collections`. Same option-(a) call as C1: host owns the panel, plugin doesn't enumerate target types.
- Tests: `tests/ansa_collections/test_collections_api.py` (24 cases) — CRUD, kind/status filters, member add/remove, idempotent add, edge property round-trip, self-membership 400, target-type constraint, cascade on collection delete, type filter on member list, `/api/nodes/{id}/collections`, FTS index/update/delete/rebuild, and a passing case for `note` `note_of`→`collection` (Phase E precondition).

**Deploy posture.** D is its own deploy — independent of C, no batching needed.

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

**Shipped (E):**

Final literature skill set is **three**, not four — `pdf-retrieve` and `citation-fetch` both retired during the spike (the workflows they covered collapse into a one-line instruction inside the orchestrator):

- `ansa-literature-review` (new) — orchestrator over `ansa` CLI / HTTP. Modes: add (`ansa paper import --doi|--arxiv|--pdf|--bib`), search/question (`ansa search`, `ansa query`, `ansa paper similar`), summarize (delegate → `paper-summarize`), synthesize (delegate → `theme-synthesize`), maintenance (`verify --dry-run`, `rekey --dry-run`, `fts rebuild`). Picks up two responsibilities the retired skills used to own: when `--doi` lands metadata but no PDF, instruct the user to grab the DOI page (Unpaywall one-liner included) and `import --pdf`; citation-graph discovery is deferred to Phase F entirely (orchestrator points at `ansa paper similar`).
- `paper-summarize` — Phase B retarget plus a small scrub of the collection/tagging aside (the parenthetical referenced Phase D as future-tense; now in past tense via `ansa-literature-review`).
- `theme-synthesize` — rewritten end-to-end. Theme = `collection(kind=theme)`; members via `in_collection` edges; synthesis text = a single `note` attached to the collection via `note_of`. Drops `themes/<name>.md` and `database-search`. Verified end-to-end against kamaji on paper `019e00e6-7f45-7c13-a058-77b301365be6` (`chklovskii2004maps`): create theme → add member → POST note with `attach_to=<theme-uuid>` → `GET /api/nodes/<theme>/notes` returned the note → cleanup left `/api/collections` empty.

Retired (directories deleted from `agent-config/skills/`): `literature-review`, `obsidian-literature-review`, `citation-management`, `citation-fetch`, `database-search`, `database-check`, `pdf-retrieve`.

Surviving non-orchestrator skill scrubbed: `literature-writer/SKILL.md` swapped `index.yaml`/`references.bib`/`database-search` references for `ansa search` / `ansa query` / `ansa paper scratchpad` + a one-line note that BibTeX export from ansa isn't implemented yet (when a `.bib` is needed, assemble manually). Out-of-scope per the prompt: `manuscript-planning` still references `database-search` and `index.yaml` — left alone; the `manuscript-*` family is untouched in E.

Docs touched: `agent-config/docs/research-system.md` got a banner marking it stale (kept for history); the three-phase research arc still holds but the storage substrate moved to ansa. `agent-config/shared/AGENTS.md` "Common starting points" line updated.

No `ansa-kg`-side changes needed. No redeploy.

### Phase F — citation graph extraction

**Shipped (F):**

Substrate (the `cites` edge schema and per-paper "Cites / Cited by" web panels) already existed; what was missing was something that *populated* the edges. Phase F reads what `verify` / `set-doi` already cached under `properties._raw.crossref.reference[]` — no new network calls — and turns each DOI-bearing reference into either a real `cites` edge (target paper exists in the graph) or a first-class `cite_candidate` node pointing at the dangling DOI.

- **Extractor** in `plugins/ansa-papers/src/ansa_papers/citations.py`. `extract_tentative_cites(props)` walks `_raw.crossref.reference[]`, lowercases DOIs, emits `(ordinal, target_doi, raw)`. References without a DOI are silently dropped (Phase G territory). `materialize_cites(client, paper_id)` does the lookup-or-create-candidate dance; idempotent on re-run via existing-edge / existing-candidate guards. Provenance on every materialized artifact is `"crossref-references"`.
- **Pending-cite pattern.** New `cite_candidate` node type (fields: `target_doi` required, `ordinal`, `reference_raw`) + `pending_cite_of` edge from candidate → source paper. Mirrors how `note` / `note_of` and `collection` / `in_collection` work — queryable, web-renderable, multigraph-safe. Decided against a `properties.pending_cites` list because querying "what papers does my graph mention but not contain?" becomes a first-class question.
- **Self-healing reconciliation.** Every importer (`bibtex` / `doi` / `arxiv` / `pdf`) and `set_paper_doi` now call `_maybe_auto_cites(client, paper_id)` after the paper lands. It runs `materialize_cites` (in case the new paper itself has a Crossref reference list) and `reconcile_candidates_for_paper` (in case prior candidates were waiting for this DOI). Both gated by `ANSA_AUTO_CITES` (default `1`; tests' autouse fixture flips it `0`).
- **HTTP surface.** Single-id `POST /api/papers/{id}/cites/extract` (JSON `CitesResult`). Bulk streaming `POST /api/papers/cites/extract` (`{ids? | all? | limit?}` → NDJSON `info | result`). Operator escape hatch `POST /api/papers/cites/reconcile` (one-shot reconcile of every dangling candidate against the graph). Three matching `Client` methods + a `paper cites` Click group (`extract`, `reconcile`) + CommandSpecs for the dynamic remote CLI.
- **Web shell.** Existing "Cites" / "Cited by" panels start populating automatically once edges exist (no Svelte code change). Added a "Pending citations (n)" sub-panel under the rels section listing dangling DOIs sourced from the paper, gated on `pendingCites.length > 0` — silent for papers without cached Crossref refs.
- **Regression.** `tests/fixtures/regression/usrey-reid-1999/cites_expected.json` pins the full `(ordinal, target_doi)` tuple set the extractor should emit from that paper's `_raw.crossref.reference[]` (65 of 68 references carry DOIs). `tests/ansa_papers/test_citations.py` exercises the pure extractor against the captured Crossref response plus the materialize/reconcile/idempotency paths against in-memory graphs. `test_citations_api.py` covers the HTTP routes, streaming envelopes, and the auto-cites-on-import hook.
- **Test count.** 299 → 304 (+12 new across two files; some test files net out on the count display).

**Migration story.** No alembic revision needed. Node types are arbitrary strings in the `nodes` table; `cite_candidate` registers via `ansa_register_schemas` like every prior node type addition (`note`, `collection`, `attachment`). Same for `pending_cite_of` as an edge type. (The brief asked for one — verified by reading the migration history that none of those phases shipped one.)

**Out of scope (revisit later).**

- arXiv preprints don't have a clean Crossref reference list; arXiv-only papers won't have outgoing `cites` until someone wires up bbl-parsing or another source.
- Resolving citations by title/author when no DOI is present is Phase G or beyond — too easy to manufacture false-positive `cites` edges from fuzzy matches.
- No force-directed graph view; the existing detail-page panels are the visualization.

**Backfill on kamaji (2026-05-12).** Across 45 papers in the production graph: 28 had Crossref reference lists, totalling 2073 DOI-tagged references. The extractor materialized 40 real `cites` edges (resolution rate ≈ 1.9%) and 2033 `cite_candidate` nodes. Validates the candidate-node design over a `properties.pending_cites` list: a 2033-element list scattered across 28 papers would be ugly to query and unworkable in the UI; a first-class node lets `ansa query '{"type":"cite_candidate"}'` answer "what papers does my graph reference but not contain?" directly. The 1.9% number will climb as the graph grows — every new paper imported with `ANSA_AUTO_CITES=1` triggers a reconcile pass that converts matching candidates into edges.

**Follow-ups noted, deferred.**

- Update `ansa-literature-review` orchestrator to mention `cites` edges as a related-work substrate alongside `ansa paper similar`. One-line addition.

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
