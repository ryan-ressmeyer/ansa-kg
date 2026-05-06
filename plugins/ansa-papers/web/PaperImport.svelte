<script>
  // Browser-side affordance for POST /api/papers/import.
  // Accepts a PDF upload, a DOI, or an arXiv id; blocks on the request and
  // navigates to the new paper's detail page on success.

  import { goto } from '$app/navigation';

  let dialog;
  let mode = 'pdf'; // 'pdf' | 'doi' | 'arxiv'
  let pdf = null;
  let doi = '';
  let arxiv = '';
  let title = '';
  let authors = '';
  let year = '';
  let busy = false;
  let error = '';

  function open() {
    error = '';
    dialog?.showModal();
  }

  function close() {
    if (busy) return;
    dialog?.close();
  }

  function reset() {
    pdf = null; doi = ''; arxiv = ''; title = ''; authors = ''; year = '';
    error = '';
  }

  async function submit() {
    busy = true;
    error = '';
    try {
      const fd = new FormData();
      if (mode === 'pdf') {
        if (!pdf) throw new Error('select a PDF file');
        fd.append('pdf', pdf);
        if (title) fd.append('title', title);
        if (authors) fd.append('authors', authors);
        if (year) fd.append('year', year);
      } else if (mode === 'doi') {
        if (!doi.trim()) throw new Error('enter a DOI');
        fd.append('doi', doi.trim());
      } else {
        if (!arxiv.trim()) throw new Error('enter an arXiv id');
        fd.append('arxiv', arxiv.trim());
      }
      const r = await fetch('/api/papers/import', { method: 'POST', body: fd });
      if (!r.ok) {
        const text = await r.text();
        try { throw new Error(JSON.parse(text).detail ?? text); }
        catch { throw new Error(text); }
      }
      const body = await r.json();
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

  function onFile(e) {
    pdf = e.target.files?.[0] ?? null;
  }
</script>

<button on:click={open}>+ Import paper</button>

<dialog bind:this={dialog} on:close={reset}>
  <h3>Import paper</h3>

  <div class="modes">
    <label><input type="radio" bind:group={mode} value="pdf" /> PDF</label>
    <label><input type="radio" bind:group={mode} value="doi" /> DOI</label>
    <label><input type="radio" bind:group={mode} value="arxiv" /> arXiv</label>
  </div>

  {#if mode === 'pdf'}
    <input type="file" accept="application/pdf" on:change={onFile} />
    <details>
      <summary>Override metadata (optional)</summary>
      <label>Title <input bind:value={title} /></label>
      <label>Authors <input bind:value={authors} placeholder="Smith, Jane and Doe, John" /></label>
      <label>Year <input type="number" bind:value={year} /></label>
    </details>
  {:else if mode === 'doi'}
    <label>DOI
      <input bind:value={doi} placeholder="10.1038/..." />
    </label>
  {:else}
    <label>arXiv id
      <input bind:value={arxiv} placeholder="2106.12345" />
    </label>
  {/if}

  {#if error}
    <p class="error">{error}</p>
  {/if}
  {#if busy}
    <p class="busy">Importing… (auto-OCR + embed can take 10–60s)</p>
  {/if}

  <div class="actions">
    <button on:click={close} disabled={busy}>Cancel</button>
    <button on:click={submit} disabled={busy}>Import</button>
  </div>
</dialog>

<style>
  dialog { border: 1px solid #d4d4d8; border-radius: 6px; padding: 1rem 1.25rem; min-width: 24rem; }
  dialog::backdrop { background: rgba(0,0,0,0.3); }
  h3 { margin: 0 0 0.75rem 0; }
  .modes { display: flex; gap: 1rem; margin-bottom: 0.75rem; }
  label { display: block; margin: 0.4rem 0; font-size: 0.9rem; }
  input[type="text"], input[type="number"], input:not([type]) { width: 100%; padding: 0.3rem 0.5rem; box-sizing: border-box; }
  details { margin-top: 0.5rem; }
  .error { color: #b91c1c; font-size: 0.85rem; }
  .busy { color: #525252; font-size: 0.85rem; }
  .actions { display: flex; justify-content: flex-end; gap: 0.5rem; margin-top: 1rem; }
</style>
