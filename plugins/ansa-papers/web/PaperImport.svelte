<script>
  // Browser-side affordance for POST /api/papers/import.
  //
  // PDF mode supports a queue of files (single or bulk) with concurrency=2
  // fan-out — each file is one independent request, so we get per-file
  // progress and partial success. DOI / arXiv modes remain single-shot.
  //
  // Files dropped anywhere on the host page open the dialog with the queue
  // pre-staged; click Import to start, or auto-start if the dialog was
  // already open. enrich_crossref is left at the server default (true).

  import { onMount, onDestroy } from 'svelte';
  import { goto } from '$app/navigation';

  const CONCURRENCY = 2;

  let dialog;
  let mode = 'pdf'; // 'pdf' | 'doi' | 'arxiv'
  let queue = []; // [{ file, status, paperId, error, controller }]
  const inflight = new Set(); // active AbortControllers, for Stop
  let doi = '';
  let arxiv = '';
  // When importing by DOI/arXiv, server-side best-effort PDF fetch is on
  // by default; user can opt out per-import.
  let fetchPdf = true;
  // Last DOI/arXiv import surfaces the pdf_fetch result so users can see
  // which source supplied the PDF (or which sources failed).
  let lastFetchResult = null;
  // Single-file metadata overrides only apply when queue has exactly one
  // file AND the user opened the override panel manually.
  let title = '';
  let authors = '';
  let year = '';
  let busy = false;
  let cancelled = false;
  let error = '';
  let dragDepth = 0; // window-level drag counter
  let dragOver = false; // dialog-level drop highlight

  function open() {
    error = '';
    dialog?.showModal();
  }

  function close() {
    if (busy) return;
    dialog?.close();
  }

  function reset() {
    queue = [];
    doi = ''; arxiv = '';
    title = ''; authors = ''; year = '';
    error = '';
    cancelled = false;
  }

  function addFiles(fileList) {
    const pdfs = [...fileList].filter(
      (f) => f.type === 'application/pdf' || f.name.toLowerCase().endsWith('.pdf'),
    );
    if (!pdfs.length) return false;
    queue = [
      ...queue,
      ...pdfs.map((file) => ({ file, status: 'pending', paperId: null, error: null })),
    ];
    return true;
  }

  function onFileInput(e) {
    addFiles(e.target.files ?? []);
    e.target.value = ''; // allow re-selecting the same file
  }

  function removeAt(i) {
    if (busy) return;
    queue = queue.filter((_, idx) => idx !== i);
  }

  async function importOne(item) {
    const fd = new FormData();
    fd.append('pdf', item.file);
    if (queue.length === 1) {
      if (title) fd.append('title', title);
      if (authors) fd.append('authors', authors);
      if (year) fd.append('year', year);
    }
    const controller = new AbortController();
    item.controller = controller;
    inflight.add(controller);
    try {
      const r = await fetch('/api/papers/import', {
        method: 'POST', body: fd, signal: controller.signal,
      });
      if (!r.ok) {
        const text = await r.text();
        let msg = text;
        try { msg = JSON.parse(text).detail ?? text; } catch {}
        throw new Error(msg);
      }
      const body = await r.json();
      return { paperId: body.paper_id ?? null, skipped: body.skipped ?? [] };
    } finally {
      inflight.delete(controller);
      item.controller = null;
    }
  }

  async function runQueue() {
    busy = true;
    cancelled = false;
    error = '';
    let cursor = 0;

    async function worker() {
      while (!cancelled) {
        const i = cursor++;
        if (i >= queue.length) return;
        queue[i].status = 'uploading';
        queue = queue;
        try {
          const { paperId, skipped } = await importOne(queue[i]);
          if (paperId) {
            queue[i].status = 'done';
            queue[i].paperId = paperId;
          } else {
            queue[i].status = 'skipped';
            queue[i].error = skipped[0] ?? 'no paper imported';
          }
        } catch (e) {
          // AbortError (user pressed Stop) gets its own status so it's
          // distinguishable from a real failure.
          if (e.name === 'AbortError' || cancelled) {
            queue[i].status = 'cancelled';
            queue[i].error = null;
          } else {
            queue[i].status = 'failed';
            queue[i].error = e.message;
          }
        }
        queue = queue;
      }
      // Mark any still-pending rows as cancelled once we're bailing out.
      if (cancelled) {
        for (const item of queue) {
          if (item.status === 'pending') item.status = 'cancelled';
        }
        queue = queue;
      }
    }

    const workers = Array.from({ length: Math.min(CONCURRENCY, queue.length) }, worker);
    await Promise.all(workers);
    busy = false;

    // Single-file convenience: if exactly one file imported successfully,
    // navigate straight to it (matches old single-mode behavior).
    if (queue.length === 1 && queue[0].status === 'done') {
      const id = queue[0].paperId;
      dialog?.close();
      reset();
      goto(`/nodes/${id}`);
    }
  }

  async function submit() {
    if (mode === 'pdf') {
      if (!queue.length) { error = 'add at least one PDF'; return; }
      await runQueue();
      return;
    }
    busy = true; error = ''; lastFetchResult = null;
    try {
      const fd = new FormData();
      if (mode === 'doi') {
        if (!doi.trim()) throw new Error('enter a DOI');
        fd.append('doi', doi.trim());
      } else {
        if (!arxiv.trim()) throw new Error('enter an arXiv id');
        fd.append('arxiv', arxiv.trim());
      }
      fd.append('fetch_pdf', String(fetchPdf));
      const r = await fetch('/api/papers/import', { method: 'POST', body: fd });
      if (!r.ok) {
        const text = await r.text();
        try { throw new Error(JSON.parse(text).detail ?? text); }
        catch { throw new Error(text); }
      }
      const body = await r.json();
      lastFetchResult = body.pdf_fetch ?? null;
      if (body.paper_id) {
        dialog?.close();
        reset();
        goto(`/nodes/${body.paper_id}`);
      } else {
        error = body.skipped?.[0] ?? 'no paper imported';
      }
    } catch (e) {
      error = e.message;
    } finally {
      busy = false;
    }
  }

  function cancel() {
    if (busy) {
      cancelled = true;
      // Abort every in-flight upload so awaited fetches throw, workers
      // exit, and Promise.all resolves — busy flips false on its own.
      for (const c of inflight) {
        try { c.abort(); } catch {}
      }
    } else {
      close();
    }
  }

  // ---- drop handling ----

  function onDialogDragOver(e) {
    if (!hasFiles(e)) return;
    e.preventDefault();
    dragOver = true;
  }
  function onDialogDragLeave() { dragOver = false; }
  function onDialogDrop(e) {
    if (!hasFiles(e)) return;
    e.preventDefault();
    dragOver = false;
    addFiles(e.dataTransfer.files);
  }

  function hasFiles(e) {
    return [...(e.dataTransfer?.types ?? [])].includes('Files');
  }

  function onWindowDragEnter(e) {
    if (!hasFiles(e)) return;
    dragDepth++;
  }
  function onWindowDragOver(e) {
    if (!hasFiles(e)) return;
    e.preventDefault(); // required to allow drop
  }
  function onWindowDragLeave(e) {
    if (!hasFiles(e)) return;
    dragDepth = Math.max(0, dragDepth - 1);
  }
  async function onWindowDrop(e) {
    if (!hasFiles(e)) return;
    // A drop ends the drag, but the browser doesn't fire a final
    // dragleave — reset the overlay counter unconditionally before any
    // early returns or the overlay sticks until page reload.
    dragDepth = 0;
    // Don't double-handle drops aimed at the open dialog.
    if (dialog?.open && dialog.contains(e.target)) return;
    e.preventDefault();
    if (busy) return;
    mode = 'pdf';
    const added = addFiles(e.dataTransfer.files);
    if (!added) return;
    if (!dialog?.open) dialog?.showModal();
    await runQueue();
  }

  onMount(() => {
    window.addEventListener('dragenter', onWindowDragEnter);
    window.addEventListener('dragover', onWindowDragOver);
    window.addEventListener('dragleave', onWindowDragLeave);
    window.addEventListener('drop', onWindowDrop);
  });
  onDestroy(() => {
    window.removeEventListener('dragenter', onWindowDragEnter);
    window.removeEventListener('dragover', onWindowDragOver);
    window.removeEventListener('dragleave', onWindowDragLeave);
    window.removeEventListener('drop', onWindowDrop);
  });

  $: doneCount = queue.filter((q) => q.status === 'done').length;
  $: failedCount = queue.filter((q) => q.status === 'failed').length;
  $: skippedCount = queue.filter((q) => q.status === 'skipped').length;
  $: cancelledCount = queue.filter((q) => q.status === 'cancelled').length;
  $: settledCount = doneCount + failedCount + skippedCount + cancelledCount;
  $: allSettled = queue.length > 0 && settledCount === queue.length;
</script>

<button on:click={open}>+ Import paper</button>

{#if dragDepth > 0 && !dialog?.open}
  <div class="drop-overlay">Drop PDFs to import</div>
{/if}

<dialog
  bind:this={dialog}
  on:close={reset}
  on:dragover={onDialogDragOver}
  on:dragleave={onDialogDragLeave}
  on:drop={onDialogDrop}
  class:drag-over={dragOver}
>
  <h3>Import paper{queue.length > 1 ? 's' : ''}</h3>

  <div class="modes">
    <label><input type="radio" bind:group={mode} value="pdf" disabled={busy} /> PDF</label>
    <label><input type="radio" bind:group={mode} value="doi" disabled={busy} /> DOI</label>
    <label><input type="radio" bind:group={mode} value="arxiv" disabled={busy} /> arXiv</label>
  </div>

  {#if mode === 'pdf'}
    <div class="dropzone" class:active={dragOver}>
      <input type="file" accept="application/pdf" multiple on:change={onFileInput} disabled={busy} />
      <p class="hint">or drop PDFs here (or anywhere on the page)</p>
    </div>

    {#if queue.length}
      <ul class="queue">
        {#each queue as item, i (item.file.name + i)}
          <li class="row {item.status}">
            <span class="name" title={item.file.name}>{item.file.name}</span>
            <span class="status">
              {#if item.status === 'pending'}pending
              {:else if item.status === 'uploading'}uploading…
              {:else if item.status === 'done'}
                <a href={`/nodes/${item.paperId}`}>imported</a>
              {:else if item.status === 'skipped'}skipped: {item.error}
              {:else if item.status === 'cancelled'}cancelled
              {:else if item.status === 'failed'}failed: {item.error}
              {/if}
            </span>
            {#if !busy && item.status === 'pending'}
              <button class="x" on:click={() => removeAt(i)} aria-label="Remove">×</button>
            {/if}
          </li>
        {/each}
      </ul>

      {#if queue.length === 1 && !busy && !allSettled}
        <details>
          <summary>Override metadata (optional)</summary>
          <label>Title <input bind:value={title} /></label>
          <label>Authors <input bind:value={authors} placeholder="Smith, Jane and Doe, John" /></label>
          <label>Year <input type="number" bind:value={year} /></label>
        </details>
      {/if}
    {/if}
  {:else if mode === 'doi'}
    <label>DOI
      <input bind:value={doi} placeholder="10.1038/..." />
    </label>
    <label class="inline-check">
      <input type="checkbox" bind:checked={fetchPdf} disabled={busy} />
      Try to download a public PDF (Unpaywall / OpenAlex / arXiv / bioRxiv)
    </label>
  {:else}
    <label>arXiv id
      <input bind:value={arxiv} placeholder="2106.12345" />
    </label>
    <label class="inline-check">
      <input type="checkbox" bind:checked={fetchPdf} disabled={busy} />
      Try to download the arXiv PDF
    </label>
  {/if}

  {#if error}
    <p class="error">{error}</p>
  {/if}
  {#if busy}
    <p class="busy">
      Importing… (auto-OCR + embed can take 10–60s per file)
      {#if mode === 'pdf' && queue.length}
        — {settledCount}/{queue.length} settled
      {/if}
    </p>
  {:else if mode === 'pdf' && allSettled}
    <p class="summary">
      {doneCount} imported · {skippedCount} skipped · {failedCount} failed{cancelledCount ? ` · ${cancelledCount} cancelled` : ''}
    </p>
  {/if}

  <div class="actions">
    <button on:click={cancel}>{busy ? 'Stop' : 'Close'}</button>
    {#if !allSettled}
      <button on:click={submit} disabled={busy || (mode === 'pdf' && !queue.length)}>
        Import{mode === 'pdf' && queue.length > 1 ? ` ${queue.length}` : ''}
      </button>
    {/if}
  </div>
</dialog>

<style>
  dialog { min-width: min(28rem, calc(100vw - 2rem)); max-width: min(36rem, calc(100vw - 2rem)); }
  dialog.drag-over { outline: 2px dashed var(--accent); outline-offset: -6px; }
  h3 { margin: 0 0 0.75rem 0; }
  .modes { display: flex; gap: 1rem; margin-bottom: 0.75rem; }
  label { display: block; margin: 0.4rem 0; font-size: 0.9rem; }
  input[type="text"], input[type="number"], input:not([type]) { width: 100%; padding: 0.3rem 0.5rem; box-sizing: border-box; }
  .dropzone { border: 1px dashed var(--muted-2); border-radius: 4px; padding: 0.6rem; text-align: center; }
  .dropzone.active { border-color: var(--accent); background: var(--accent-soft); }
  .hint { margin: 0.3rem 0 0 0; color: var(--muted); font-size: 0.8rem; }
  .queue { list-style: none; padding: 0; margin: 0.6rem 0 0 0; max-height: 14rem; overflow-y: auto; border: 1px solid var(--border); border-radius: 4px; }
  .row { display: flex; gap: 0.5rem; align-items: center; padding: 0.3rem 0.5rem; font-size: 0.85rem; border-bottom: 1px solid var(--line); }
  .row:last-child { border-bottom: none; }
  .row.uploading { background: var(--warn-soft); }
  .row.done { background: var(--ok-soft); }
  .row.failed { background: var(--danger-soft); }
  .row.skipped { background: var(--line); }
  .row.cancelled { background: var(--surface-2); color: var(--muted); }
  .name { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .status { color: var(--ink-2); font-size: 0.8rem; flex-shrink: 0; }
  .x { background: none; border: none; cursor: pointer; color: var(--muted); font-size: 1rem; padding: 0 0.25rem; }
  details { margin-top: 0.5rem; }
  .error { color: var(--danger); font-size: 0.85rem; }
  .busy, .summary { color: var(--ink-2); font-size: 0.85rem; }
  .actions { display: flex; justify-content: flex-end; gap: 0.5rem; margin-top: 1rem; }
  .inline-check { display: flex; align-items: center; gap: 0.4rem; font-size: 0.85rem; color: var(--ink-2); }
  .inline-check input { width: auto; }
  .drop-overlay {
    position: fixed; inset: 0; background: var(--accent-soft);
    border: 3px dashed var(--accent); display: flex; align-items: center; justify-content: center;
    font-size: 1.5rem; color: var(--accent-ink); z-index: 9999; pointer-events: none;
  }
</style>
