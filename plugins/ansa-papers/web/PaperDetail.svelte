<script>
  import { onMount } from 'svelte';
  import { api } from '$lib/api.js';
  import MarkdownEditor from '$lib/MarkdownEditor.svelte';
  import AttachmentsPanel from './AttachmentsPanel.svelte';

  export let node;       // paper node from /nodes/{id}
  export let neighbors;  // result of /nodes/{id}/neighbors

  // Phone layout only: which pane is showing. Desktop shows all panes side
  // by side and ignores this (the tab bar is display:none there).
  let tab = 'paper'; // 'paper' | 'pdf' | 'scratchpad'

  $: props = node?.properties ?? {};

  // Suffix with content_hash as a query param so the iframe re-fetches after
  // a replace. URL fragments (#) don't bypass cache; query strings do.
  $: pdfUrl = props.pdf?.path
    ? '/api/storage/' + props.pdf.path + (props.pdf.content_hash ? '?v=' + props.pdf.content_hash : '')
    : null;
  $: textUrl = props.text?.path ? '/api/storage/' + props.text.path : null;
  $: hasEmbedding = Array.isArray(props.embedding) && props.embedding.length > 0;

  let similar = [];
  let similarLoading = false;
  let similarError = null;

  let doiEditing = false;
  let doiInput = '';
  let doiFetch = true;
  let doiSaving = false;
  let doiError = null;
  let doiMessage = null;

  // Metadata edit (title/year/journal/abstract/authors)
  let metaEditing = false;
  let metaSaving = false;
  let metaError = null;
  let metaMessage = null;
  let metaTitle = '';
  let metaYear = '';
  let metaJournal = '';
  let metaAbstract = '';
  let metaAuthors = []; // [{ name }]

  // Rekey: manual button + auto-prompt modal after edits
  let rekeyModal = null; // { old, next } | null
  let rekeyApplying = false;
  let rekeyError = null;
  let rekeyMessage = null;
  let rekeyChecking = false;

  let pdfFileInput;
  let pdfUploading = false;
  let pdfError = null;
  let pdfMessage = null;
  let pdfFetching = false;
  let pdfFetchResult = null;

  function pickPdf() {
    if (pdfUploading) return;
    pdfError = null;
    pdfMessage = null;
    pdfFileInput?.click();
  }

  async function onPdfSelected(event) {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    pdfUploading = true;
    pdfError = null;
    pdfMessage = null;
    try {
      const result = await api.replacePaperPdf(node.id, file);
      [node, neighbors] = await Promise.all([api.getNode(node.id), api.neighbors(node.id)]);
      pdfMessage = result.replaced
        ? `Replaced PDF (${formatBytes(result.size_bytes)}, text: ${result.text_status}).`
        : `Uploaded PDF (${formatBytes(result.size_bytes)}, text: ${result.text_status}).`;
    } catch (e) {
      pdfError = String(e.message || e);
    } finally {
      pdfUploading = false;
    }
  }

  async function tryFetchPdf() {
    if (pdfFetching) return;
    pdfFetching = true;
    pdfError = null;
    pdfMessage = null;
    pdfFetchResult = null;
    try {
      const r = await fetch(`/api/papers/${node.id}/pdf/fetch`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({}),
      });
      if (!r.ok) {
        const text = await r.text();
        try { throw new Error(JSON.parse(text).detail ?? text); }
        catch { throw new Error(text); }
      }
      const result = await r.json();
      pdfFetchResult = result;
      if (result.status === 'fetched') {
        [node, neighbors] = await Promise.all([api.getNode(node.id), api.neighbors(node.id)]);
        const src = result.candidate?.source ?? 'unknown';
        const tier = result.candidate?.tier ?? '?';
        pdfMessage = `Fetched PDF from ${src} (tier ${tier}, ${formatBytes(result.size_bytes)}).`;
      } else if (result.status === 'no_candidates') {
        pdfError = 'No public PDF found by any resolver. Try uploading manually.';
      } else if (result.status === 'all_failed') {
        const tried = (result.candidates_tried || []).length;
        pdfError = `Tried ${tried} source${tried === 1 ? '' : 's'}, none returned a valid PDF.`;
      } else {
        pdfError = `fetch returned status: ${result.status}`;
      }
    } catch (e) {
      pdfError = String(e.message || e);
    } finally {
      pdfFetching = false;
    }
  }

  function formatBytes(n) {
    if (n == null) return '?';
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
    return `${(n / 1024 / 1024).toFixed(1)} MB`;
  }

  // Scratchpad state
  let scratchBody = '';
  let scratchMtime = null;
  let scratchLoading = true;
  let scratchError = null;
  let now = Date.now();

  onMount(() => {
    loadScratchpad();
    const tick = setInterval(() => (now = Date.now()), 30_000);
    return () => clearInterval(tick);
  });

  async function loadScratchpad() {
    scratchLoading = true;
    scratchError = null;
    try {
      const r = await api.getScratchpad(node.id);
      scratchBody = r.body ?? '';
      scratchMtime = r.mtime ?? null;
    } catch (e) {
      scratchError = String(e.message || e);
    } finally {
      scratchLoading = false;
    }
  }

  async function saveScratchpad(next) {
    const r = await api.putScratchpad(node.id, next);
    scratchMtime = r.mtime ?? null;
    now = Date.now();
  }

  function formatRelative(mtime, nowMs) {
    if (mtime == null) return '';
    const deltaSec = Math.max(0, Math.round(nowMs / 1000 - mtime));
    if (deltaSec < 5) return 'just now';
    if (deltaSec < 60) return `${deltaSec}s ago`;
    if (deltaSec < 3600) return `${Math.round(deltaSec / 60)}m ago`;
    if (deltaSec < 86400) return `${Math.round(deltaSec / 3600)}h ago`;
    return `${Math.round(deltaSec / 86400)}d ago`;
  }

  $: savedLabel = formatRelative(scratchMtime, now);

  function editDoi() {
    doiInput = props.doi ? `https://doi.org/${props.doi}` : '';
    doiFetch = true;
    doiError = null;
    doiMessage = null;
    doiEditing = true;
  }

  async function saveDoi() {
    doiSaving = true;
    doiError = null;
    doiMessage = null;
    try {
      const result = await api.setPaperDoi(node.id, {
        doi: doiInput,
        fetch: doiFetch,
        rebuild_authors: true,
      });
      [node, neighbors] = await Promise.all([api.getNode(node.id), api.neighbors(node.id)]);
      doiMessage = doiFetch
        ? `Updated DOI and metadata to ${result.new_doi}`
        : `Updated DOI to ${result.new_doi}`;
      doiEditing = false;
      similar = [];
      await maybePromptRekey();
    } catch (e) {
      doiError = String(e.message || e);
    } finally {
      doiSaving = false;
    }
  }

  function editMeta() {
    metaTitle = props.title ?? '';
    metaYear = props.year != null ? String(props.year) : '';
    metaJournal = props.journal ?? '';
    metaAbstract = props.abstract ?? '';
    metaAuthors = authoredEdges.map((a) => ({ name: a.node.properties?.name ?? '' }));
    metaError = null;
    metaMessage = null;
    metaEditing = true;
  }

  function addAuthor() {
    metaAuthors = [...metaAuthors, { name: '' }];
  }

  function removeAuthor(i) {
    metaAuthors = metaAuthors.filter((_, idx) => idx !== i);
  }

  async function saveMeta() {
    metaSaving = true;
    metaError = null;
    metaMessage = null;
    try {
      const fields = {
        title: metaTitle.trim(),
        journal: metaJournal.trim(),
        abstract: metaAbstract.trim(),
      };
      const yearTrimmed = metaYear.trim();
      if (yearTrimmed !== '') {
        const y = Number.parseInt(yearTrimmed, 10);
        if (Number.isNaN(y)) throw new Error(`invalid year: ${metaYear}`);
        fields.year = y;
      }
      const names = metaAuthors.map((a) => a.name.trim()).filter(Boolean);
      if (names.length) fields.authors = names;

      await api.editPaperMetadata(node.id, fields);
      [node, neighbors] = await Promise.all([api.getNode(node.id), api.neighbors(node.id)]);
      metaMessage = 'Metadata updated.';
      metaEditing = false;
      similar = [];
      await maybePromptRekey();
    } catch (e) {
      metaError = String(e.message || e);
    } finally {
      metaSaving = false;
    }
  }

  // After any edit that can change the citekey, ask the backend (dry-run)
  // whether the citekey would change and, if so, prompt to rekey now.
  async function maybePromptRekey() {
    rekeyError = null;
    rekeyMessage = null;
    rekeyChecking = true;
    try {
      const r = await api.rekeyPaper(node.id, { dry_run: true });
      const row = r.changed ? r.results[0] : null;
      if (row && row.status === 'would-rename' && row.new_citekey !== row.old_citekey) {
        rekeyModal = { old: row.old_citekey, next: row.new_citekey };
      }
    } catch (e) {
      rekeyError = String(e.message || e);
    } finally {
      rekeyChecking = false;
    }
  }

  // Manual "Rekey" button: same dry-run → confirm flow.
  async function rekeyNow() {
    await maybePromptRekey();
    if (!rekeyModal && !rekeyError) {
      rekeyMessage = 'Citekey already matches current metadata.';
    }
  }

  async function applyRekey() {
    rekeyApplying = true;
    rekeyError = null;
    try {
      const r = await api.rekeyPaper(node.id, { dry_run: false });
      [node, neighbors] = await Promise.all([api.getNode(node.id), api.neighbors(node.id)]);
      const row = r.changed ? r.results[0] : null;
      rekeyMessage = row
        ? `Rekeyed: ${row.old_citekey} → ${row.new_citekey}`
        : 'Rekey complete.';
      rekeyModal = null;
    } catch (e) {
      rekeyError = String(e.message || e);
    } finally {
      rekeyApplying = false;
    }
  }

  function skipRekey() {
    rekeyModal = null;
  }

  async function loadSimilar() {
    similarLoading = true;
    similarError = null;
    try {
      const hits = await api.similar({ node_id: node.id, type: 'paper', limit: 10 });
      const records = await Promise.all(hits.map((h) => api.getNode(h.node_id)));
      similar = hits.map((h, i) => ({ ...h, node: records[i] }));
    } catch (e) {
      similarError = String(e.message || e);
    } finally {
      similarLoading = false;
    }
  }

  $: authoredEdges = (neighbors ?? [])
    .filter((n) => n.edge.type === 'authored_by')
    .sort((a, b) => (a.edge.properties?.position ?? 0) - (b.edge.properties?.position ?? 0));

  $: cites = (neighbors ?? []).filter(
    (n) => n.edge.type === 'cites' && n.edge.source === node.id
  );
  $: citedBy = (neighbors ?? []).filter(
    (n) => n.edge.type === 'cites' && n.edge.target === node.id
  );
  $: pendingCites = (neighbors ?? []).filter(
    (n) => n.edge.type === 'pending_cite_of' && n.edge.target === node.id
  );
</script>

<input
  type="file"
  accept="application/pdf"
  bind:this={pdfFileInput}
  on:change={onPdfSelected}
  style="display:none"
/>

<div class="seg tabs" role="tablist" aria-label="Paper sections">
  <button type="button" role="tab" data-tab="paper" aria-selected={tab === 'paper'} class:active={tab === 'paper'} on:click={() => (tab = 'paper')}>Paper</button>
  <button type="button" role="tab" data-tab="pdf" aria-selected={tab === 'pdf'} class:active={tab === 'pdf'} on:click={() => (tab = 'pdf')}>PDF</button>
  <button type="button" role="tab" data-tab="scratchpad" aria-selected={tab === 'scratchpad'} class:active={tab === 'scratchpad'} on:click={() => (tab = 'scratchpad')}>Scratchpad</button>
</div>

<div class="split tab-{tab}">
  <article class="paper">
    <header>
      <h1>{props.title || '(untitled)'}</h1>
      <p class="meta">
        {#if authoredEdges.length}
          {#each authoredEdges as a, i}{i > 0 ? ', ' : ''}<a href="/nodes/{a.node.id}">{a.node.properties?.name}</a>{/each}
        {/if}
        {#if props.year} · {props.year}{/if}
        {#if props.journal} · <em>{props.journal}</em>{/if}
      </p>
      <p class="ids">
        {#if props.doi}<span>DOI: <a href="https://doi.org/{props.doi}" target="_blank" rel="noopener">{props.doi}</a></span>{/if}
        <span><button class="linkbtn" type="button" on:click={editDoi}>{props.doi ? 'Edit DOI' : 'Add DOI'}</button></span>
        {#if props.arxiv_id}<span>arXiv: <a href="https://arxiv.org/abs/{props.arxiv_id}" target="_blank" rel="noopener">{props.arxiv_id}</a></span>{/if}
        {#if props.citekey}<span>citekey: <code>{props.citekey}</code></span>{/if}
        <span>provenance: {node.provenance}</span>
        {#if props.text_status}<span>text: {props.text_status}</span>{/if}
        {#if hasEmbedding}<span>embed: {props.embedding_model || 'yes'} ({props.embedding.length}d)</span>{/if}
      </p>
      <p class="paper-actions">
        <button class="linkbtn" type="button" on:click={editMeta}>Edit metadata</button>
        <span class="sep">·</span>
        <button class="linkbtn" type="button" on:click={rekeyNow} disabled={rekeyChecking || rekeyApplying}>
          {rekeyChecking ? 'Checking…' : 'Rekey'}
        </button>
      </p>
      {#if metaEditing}
        <form class="meta-edit" on:submit|preventDefault={saveMeta}>
          <label>
            Title
            <input bind:value={metaTitle} placeholder="Paper title" />
          </label>
          <div class="meta-row">
            <label>
              Year
              <input bind:value={metaYear} inputmode="numeric" placeholder="2024" />
            </label>
            <label>
              Journal / venue
              <input bind:value={metaJournal} placeholder="Journal name" />
            </label>
          </div>
          <label>
            Abstract
            <textarea bind:value={metaAbstract} rows="4" placeholder="Abstract…"></textarea>
          </label>
          <div class="authors-edit">
            <span class="authors-label">Authors (ordered)</span>
            {#each metaAuthors as a, i (i)}
              <div class="author-row">
                <input bind:value={a.name} placeholder="Author name" />
                <button type="button" class="linkbtn" on:click={() => removeAuthor(i)}>Remove</button>
              </div>
            {/each}
            <button type="button" class="add-author" on:click={addAuthor}>+ Add author</button>
          </div>
          <div class="meta-actions">
            <button type="submit" disabled={metaSaving}>{metaSaving ? 'Saving…' : 'Save metadata'}</button>
            <button type="button" on:click={() => (metaEditing = false)} disabled={metaSaving}>Cancel</button>
          </div>
          {#if metaError}<p class="err">Metadata update failed: {metaError}</p>{/if}
        </form>
      {/if}
      {#if metaMessage}<p class="ok">{metaMessage}</p>{/if}
      {#if rekeyMessage}<p class="ok">{rekeyMessage}</p>{/if}
      {#if rekeyError}<p class="err">Rekey check failed: {rekeyError}</p>{/if}
      {#if doiEditing}
        <form class="doi-edit" on:submit|preventDefault={saveDoi}>
          <label>
            DOI or DOI URL
            <input bind:value={doiInput} placeholder="https://doi.org/10.…" required />
          </label>
          <label class="check">
            <input type="checkbox" bind:checked={doiFetch} />
            Fetch Crossref metadata and rebuild authors
          </label>
          <div class="doi-actions">
            <button type="submit" disabled={doiSaving}>{doiSaving ? 'Saving…' : 'Set DOI'}</button>
            <button type="button" on:click={() => (doiEditing = false)} disabled={doiSaving}>Cancel</button>
          </div>
          {#if doiError}<p class="err">DOI update failed: {doiError}</p>{/if}
        </form>
      {/if}
      {#if doiMessage}<p class="ok">{doiMessage}</p>{/if}
      <p class="enrich">
        {#if textUrl}<a href={textUrl} target="_blank" rel="noopener">View plain text</a>{/if}
        {#if hasEmbedding}
          <button on:click={loadSimilar} disabled={similarLoading}>
            {similarLoading ? 'Finding…' : 'Find similar papers'}
          </button>
        {/if}
      </p>
    </header>

    {#if props.abstract}
      <section class="abstract">
        <h3>Abstract</h3>
        <p>{props.abstract}</p>
      </section>
    {/if}

    {#if pdfUrl}
      <section class="pdf">
        <h3>PDF</h3>
        {#if props.pdf?.fetched_from}
          <p class="provenance">
            Source: {props.pdf.fetched_from.source}
            (tier {props.pdf.fetched_from.tier}{props.pdf.fetched_from.version ? `, ${props.pdf.fetched_from.version}` : ''}{props.pdf.fetched_from.license ? `, ${props.pdf.fetched_from.license}` : ''})
          </p>
        {/if}
        <iframe src={pdfUrl} title="PDF"></iframe>
        <p class="dl">
          <a href={pdfUrl} target="_blank" rel="noopener">Open in new tab</a>
          <span class="sep">·</span>
          <button class="linkbtn" type="button" on:click={pickPdf} disabled={pdfUploading}>
            {pdfUploading ? 'Uploading…' : 'Replace PDF'}
          </button>
        </p>
        {#if pdfError}<p class="err">PDF upload failed: {pdfError}</p>{/if}
        {#if pdfMessage}<p class="ok">{pdfMessage}</p>{/if}
      </section>
    {:else}
      <section class="pdf-missing">
        <h3>PDF</h3>
        <p class="muted">No PDF attached to this paper.</p>
        <div class="pdf-actions">
          <button type="button" on:click={pickPdf} disabled={pdfUploading || pdfFetching}>
            {pdfUploading ? 'Uploading…' : 'Upload PDF'}
          </button>
          <button type="button" on:click={tryFetchPdf} disabled={pdfUploading || pdfFetching}>
            {pdfFetching ? 'Searching…' : 'Try to fetch PDF'}
          </button>
        </div>
        {#if pdfError}<p class="err">{pdfError}</p>{/if}
        {#if pdfMessage}<p class="ok">{pdfMessage}</p>{/if}
        {#if pdfFetchResult && pdfFetchResult.candidates_tried?.length}
          <details class="fetch-log">
            <summary>{pdfFetchResult.candidates_tried.length} source{pdfFetchResult.candidates_tried.length === 1 ? '' : 's'} tried</summary>
            <ul>
              {#each pdfFetchResult.candidates_tried as a}
                <li>
                  <code>{a.source ?? '?'}</code>
                  {#if a.tier}(tier {a.tier}){/if}
                  — {a.error ?? `HTTP ${a.http_status ?? '?'}`}
                </li>
              {/each}
            </ul>
          </details>
        {/if}
      </section>
    {/if}

    {#if similarError}<p class="err">Similar failed: {similarError}</p>{/if}
    {#if similar.length}
      <section class="similar">
        <h3>Similar papers</h3>
        <ul>
          {#each similar as s}
            <li>
              <a href="/nodes/{s.node.id}">{s.node.properties?.title || s.node_id.slice(0, 8)}</a>
              <span class="score">cos {s.score.toFixed(3)}</span>
            </li>
          {/each}
        </ul>
      </section>
    {/if}

    <AttachmentsPanel paperId={node.id} />

    <section class="rels">
      <div>
        <h3>Cites ({cites.length})</h3>
        <ul>
          {#each cites as c}
            <li><a href="/nodes/{c.node.id}">{c.node.properties?.title || c.node.id.slice(0, 8)}</a></li>
          {/each}
        </ul>
      </div>
      <div>
        <h3>Cited by ({citedBy.length})</h3>
        <ul>
          {#each citedBy as c}
            <li><a href="/nodes/{c.node.id}">{c.node.properties?.title || c.node.id.slice(0, 8)}</a></li>
          {/each}
        </ul>
      </div>
    </section>

    {#if pendingCites.length}
      <section class="pending">
        <h3>Pending citations ({pendingCites.length})</h3>
        <p class="muted">
          References in this paper's Crossref metadata whose target paper isn't
          in the graph yet. They'll auto-resolve into <code>cites</code> edges
          when a paper with the matching DOI is imported.
        </p>
        <ul>
          {#each pendingCites as p}
            <li>
              <a href="/nodes/{p.node.id}"><code>{p.node.properties?.target_doi}</code></a>
              {#if p.node.properties?.ordinal}
                <span class="muted">(ref #{p.node.properties.ordinal})</span>
              {/if}
            </li>
          {/each}
        </ul>
      </section>
    {/if}
  </article>

  <aside class="scratchpad">
    <div class="scratch-head">
      <h3>Scratchpad</h3>
      <div class="scratch-status">
        {#if scratchLoading}
          <span class="muted">loading…</span>
        {:else if scratchMtime}
          <span class="muted">saved {savedLabel}</span>
        {/if}
      </div>
    </div>
    {#if scratchError}<p class="err">Scratchpad: {scratchError}</p>{/if}
    {#if !scratchLoading}
      <div class="scratch-editor">
        <MarkdownEditor
          bind:value={scratchBody}
          onSave={saveScratchpad}
          placeholder="# Notes…"
          minHeight="100%"
        />
      </div>
    {/if}
  </aside>
</div>

{#if rekeyModal}
  <div class="modal-backdrop" role="presentation" on:click|self={skipRekey}>
    <div class="modal" role="dialog" aria-modal="true" aria-labelledby="rekey-title">
      <h3 id="rekey-title">Citekey will change</h3>
      <p>
        The new metadata produces a different citekey:
      </p>
      <p class="rekey-keys">
        <code>{rekeyModal.old}</code> → <code>{rekeyModal.next}</code>
      </p>
      <p class="muted">
        Rekeying renames the PDF, text sidecar, and scratchpad to match.
      </p>
      {#if rekeyError}<p class="err">{rekeyError}</p>{/if}
      <div class="modal-actions">
        <button type="button" on:click={applyRekey} disabled={rekeyApplying}>
          {rekeyApplying ? 'Rekeying…' : 'Rekey now'}
        </button>
        <button type="button" on:click={skipRekey} disabled={rekeyApplying}>Skip</button>
      </div>
    </div>
  </div>
{/if}

<style>
  .split {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: 1.5rem;
    align-items: start;
  }
  .paper { min-width: 0; }
  .scratchpad {
    position: sticky;
    top: 1rem;
    display: flex;
    flex-direction: column;
    height: calc(100vh - 2rem);
    min-width: 0;
  }
  .scratch-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 0.5rem;
  }
  .scratch-head h3 { margin: 0; font-size: 1rem; }
  .scratch-status { display: flex; align-items: center; gap: 0.75rem; }
  .muted { color: var(--muted); font-size: 0.8rem; }
  .scratch-editor {
    flex: 1;
    display: flex;
    flex-direction: column;
    min-height: 0;
  }
  .scratch-editor :global(.md-editor) { flex: 1; min-height: 0; }
  .scratch-editor :global(.md-editor .src),
  .scratch-editor :global(.md-editor .view) {
    flex: 1;
    overflow: auto;
  }
  .tabs { display: none; margin-bottom: 1rem; }
  @media (max-width: 900px) {
    .tabs { display: inline-flex; }
    .split { grid-template-columns: minmax(0, 1fr); }
    .scratchpad { position: static; height: auto; }
    /* Paper tab: everything but the PDF viewer and the scratchpad */
    .tab-paper .scratchpad,
    .tab-paper section.pdf,
    .tab-paper section.pdf-missing { display: none; }
    /* PDF tab: only the PDF section, viewer as tall as the screen allows */
    .tab-pdf .scratchpad { display: none; }
    /* :global so child-component roots (AttachmentsPanel) are matched too */
    .tab-pdf .paper > :global(:not(.pdf):not(.pdf-missing)) { display: none; }
    .tab-pdf section.pdf h3, .tab-pdf section.pdf-missing h3 { margin-top: 0; }
    .tab-pdf .pdf iframe { height: calc(100dvh - 14rem); min-height: 20rem; }
    /* Scratchpad tab: editor gets the screen */
    .tab-scratchpad .paper { display: none; }
    .tab-scratchpad .scratchpad { height: calc(100dvh - 10rem); min-height: 20rem; }
  }
  @media (max-width: 639px) {
    .rels { grid-template-columns: minmax(0, 1fr); gap: 0.5rem; }
    .meta-row { grid-template-columns: minmax(0, 1fr); }
  }
  header h1 { margin: 0 0 0.25rem; }
  .meta { color: var(--ink-2); margin: 0.25rem 0; }
  .ids { display: flex; gap: 1rem; flex-wrap: wrap; color: var(--muted); font-size: 0.85rem; margin: 0.25rem 0 1rem; }
  .ids span { white-space: nowrap; }
  .doi-edit { display: grid; gap: 0.5rem; max-width: 620px; margin: 0.75rem 0; padding: 0.75rem; border: 1px solid var(--line); border-radius: 0.5rem; background: var(--surface-2); }
  .doi-edit label { display: grid; gap: 0.25rem; font-size: 0.85rem; color: var(--ink-2); }
  .doi-edit .check { display: flex; align-items: center; gap: 0.4rem; }
  .doi-actions { display: flex; gap: 0.5rem; }
  .ok { color: var(--ok); font-size: 0.85rem; }
  .paper-actions { display: flex; align-items: center; gap: 0.5rem; font-size: 0.85rem; margin: 0.25rem 0 0.5rem; }
  .meta-edit { display: grid; gap: 0.6rem; max-width: 620px; margin: 0.75rem 0; padding: 0.75rem; border: 1px solid var(--line); border-radius: 0.5rem; background: var(--surface-2); }
  .meta-edit label { display: grid; gap: 0.25rem; font-size: 0.85rem; color: var(--ink-2); }
  .meta-edit textarea { resize: vertical; }
  .meta-row { display: grid; grid-template-columns: 8rem 1fr; gap: 0.6rem; }
  .authors-edit { display: grid; gap: 0.35rem; }
  .authors-label { font-size: 0.85rem; color: var(--ink-2); }
  .author-row { display: flex; gap: 0.5rem; align-items: center; }
  .author-row input { flex: 1; }
  .add-author { justify-self: start; border: 0; background: none; color: var(--accent-ink); padding: 0; font: inherit; cursor: pointer; }
  .meta-actions { display: flex; gap: 0.5rem; }
  .modal-backdrop { position: fixed; inset: 0; background: var(--scrim); display: flex; align-items: center; justify-content: center; z-index: 50; }
  .modal { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-lg); padding: 1.25rem 1.5rem; max-width: min(30rem, calc(100vw - 2rem)); box-shadow: var(--shadow-lg); }
  .modal h3 { margin: 0 0 0.5rem; }
  .rekey-keys { font-size: 0.95rem; }
  .rekey-keys code { background: var(--surface-2); padding: 0.1rem 0.3rem; border-radius: 3px; }
  .modal-actions { display: flex; gap: 0.5rem; margin-top: 1rem; }
  .abstract p { line-height: 1.6; max-width: var(--measure); }
  .pdf iframe { width: 100%; height: 70vh; border: 1px solid var(--line); }
  .dl { font-size: 0.85rem; display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap; }
  .dl .sep { color: var(--border); }
  .pdf-missing { margin: 1rem 0; padding: 0.75rem 1rem; border: 1px dashed var(--border); border-radius: 0.5rem; background: var(--surface-2); }
  .pdf-missing button { padding: 0.35rem 0.75rem; font-size: 0.85rem; }
  .pdf-missing .muted { margin: 0 0 0.5rem; }
  .pdf-actions { display: flex; gap: 0.5rem; }
  .provenance { margin: 0 0 0.4rem; color: var(--muted); font-size: 0.8rem; }
  .fetch-log { margin-top: 0.5rem; font-size: 0.8rem; color: var(--ink-2); }
  .fetch-log ul { margin: 0.3rem 0 0 1rem; padding: 0; }
  .fetch-log code { background: var(--surface-2); padding: 0 0.25rem; border-radius: 3px; }
  .rels { display: grid; grid-template-columns: 1fr 1fr; gap: 1.5rem; margin-top: 1rem; }
  .rels ul { list-style: none; padding: 0; }
  .rels li { padding: 0.2rem 0; border-bottom: 1px solid var(--surface-2); }
  h3 { margin: 1rem 0 0.5rem; font-size: 1rem; }
  .enrich { display: flex; gap: 0.75rem; align-items: center; margin: 0.5rem 0; }
  .enrich button { padding: 0.25rem 0.6rem; font-size: 0.85rem; }
  .similar ul { list-style: none; padding: 0; }
  .similar li { padding: 0.2rem 0; display: flex; gap: 0.75rem; }
  .similar .score { color: var(--muted); font-size: 0.8rem; }
  .err { color: var(--danger); }
</style>
