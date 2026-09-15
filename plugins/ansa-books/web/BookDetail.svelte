<script>
  import { api } from '$lib/api.js';
  import BookAttachmentsPanel from './BookAttachmentsPanel.svelte';

  export let node;
  export let neighbors = [];

  let pdfInput;
  let coverInput;
  let busy = '';
  let message = '';
  let error = '';
  let similar = [];
  let query = '';
  let textHits = [];
  let citationTarget = '';
  let citationContext = '';
  let editing = false;
  let form = {};
  let authors = '';

  $: props = node?.properties || {};
  $: contributors = (neighbors || [])
    .filter((item) => item.edge.type === 'contributed_by')
    .sort((a, b) => (a.edge.properties?.position ?? 0) - (b.edge.properties?.position ?? 0));
  $: outgoing = (neighbors || []).filter((item) => item.edge.type === 'cites' && item.edge.source === node.id);
  $: incoming = (neighbors || []).filter((item) => item.edge.type === 'cites' && item.edge.target === node.id);
  $: coverUrl = props.cover?.path ? `/api/storage/${props.cover.path}?v=${props.cover.content_hash || ''}` : null;
  $: activePdf = props.searchable_pdf || props.pdf;
  $: pdfUrl = activePdf?.path ? `/api/storage/${activePdf.path}?v=${activePdf.content_hash || ''}` : null;

  async function refresh() {
    [node, neighbors] = await Promise.all([api.getNode(node.id), api.neighbors(node.id)]);
  }

  async function upload(endpoint, file) {
    if (!file) return;
    busy = endpoint; error = ''; message = '';
    try {
      const body = new FormData();
      body.append('file', file, file.name);
      const response = await fetch(`/api/books/${node.id}/${endpoint}`, { method: 'POST', body });
      if (!response.ok) throw new Error(await response.text());
      await refresh();
      message = `${endpoint === 'pdf' ? 'PDF' : 'Cover'} updated.`;
    } catch (e) { error = String(e.message || e); }
    finally { busy = ''; }
  }

  async function enrich(kind) {
    busy = kind; error = ''; message = '';
    try {
      const response = await fetch(`/api/books/${node.id}/enrich`, {
        method: 'POST', headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ [kind]: true }),
      });
      if (!response.ok) throw new Error(await response.text());
      const result = await response.json();
      await refresh();
      message = `${kind === 'ocr' ? 'Text' : 'Embedding'} status: ${result.status}.`;
    } catch (e) { error = String(e.message || e); }
    finally { busy = ''; }
  }

  async function findSimilar() {
    busy = 'similar'; error = '';
    try {
      const hits = await api.similar({ node_id: node.id, type: 'book', limit: 10 });
      const records = await Promise.all(hits.map((hit) => api.getNode(hit.node_id)));
      similar = hits.map((hit, index) => ({ ...hit, node: records[index] }));
    } catch (e) { error = String(e.message || e); }
    finally { busy = ''; }
  }

  async function searchText() {
    if (!query.trim()) return;
    busy = 'search'; error = '';
    try {
      const response = await fetch(`/api/books/${node.id}/text/search?q=${encodeURIComponent(query)}`);
      if (!response.ok) throw new Error(await response.text());
      textHits = await response.json();
    } catch (e) { error = String(e.message || e); }
    finally { busy = ''; }
  }

  function beginEdit() {
    form = {
      title: props.title || '', subtitle: props.subtitle || '', year: props.year || '',
      edition: props.edition || '', publisher: props.publisher || '',
      description: props.description || '',
    };
    authors = contributors
      .filter((item) => (item.edge.properties?.role || 'author') === 'author')
      .map((item) => item.node.properties?.name || '').join('; ');
    editing = true;
  }

  async function saveMetadata() {
    busy = 'metadata'; error = '';
    try {
      const payload = { ...form, authors: authors.split(';').map((name) => name.trim()).filter(Boolean) };
      payload.year = payload.year === '' ? null : Number(payload.year);
      const response = await fetch(`/api/books/${node.id}/metadata`, {
        method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(payload),
      });
      if (!response.ok) throw new Error(await response.text());
      editing = false;
      await refresh();
      message = 'Metadata updated.';
    } catch (e) { error = String(e.message || e); }
    finally { busy = ''; }
  }

  async function addCitation() {
    busy = 'citation'; error = '';
    try {
      const response = await fetch(`/api/books/${node.id}/citations`, {
        method: 'POST', headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ target_id: citationTarget.trim(), context: citationContext.trim() || null }),
      });
      if (!response.ok) throw new Error(await response.text());
      citationTarget = ''; citationContext = '';
      await refresh();
    } catch (e) { error = String(e.message || e); }
    finally { busy = ''; }
  }
</script>

<input hidden type="file" accept="application/pdf" bind:this={pdfInput} on:change={(event) => upload('pdf', event.target.files?.[0])} />
<input hidden type="file" accept="image/*" bind:this={coverInput} on:change={(event) => upload('cover', event.target.files?.[0])} />

<article>
  <header class="book-header">
    {#if coverUrl}<img class="cover" src={coverUrl} alt="Cover of {props.title || 'book'}" />{/if}
    <div>
      <h1>{props.title || '(untitled book)'}</h1>
      {#if props.subtitle}<h2>{props.subtitle}</h2>{/if}
      <p>
        {#each contributors as item, index}
          {#if index > 0}, {/if}<a href="/nodes/{item.node.id}">{item.node.properties?.name}</a>{#if item.edge.properties?.role && item.edge.properties.role !== 'author'} <small>({item.edge.properties.role})</small>{/if}
        {/each}
      </p>
      <p class="meta">
        {props.publisher || ''}{props.year ? ` · ${props.year}` : ''}{props.edition ? ` · ${props.edition}` : ''}
      </p>
      <p class="ids">
        {#if props.isbn_13}<span>ISBN-13 <code>{props.isbn_13}</code></span>{/if}
        {#if props.isbn_10}<span>ISBN-10 <code>{props.isbn_10}</code></span>{/if}
        {#if props.citekey}<span>citekey <code>{props.citekey}</code></span>{/if}
        {#if props.page_count}<span>{props.page_count} printed pages</span>{/if}
        {#if props.pdf_page_count}<span>{props.pdf_page_count} PDF pages</span>{/if}
        {#if props.text_status}<span>text: {props.text_status}</span>{/if}
      </p>
      <div class="actions">
        <button on:click={beginEdit}>Edit metadata</button>
        <button on:click={() => pdfInput.click()} disabled={busy === 'pdf'}>{props.pdf ? 'Replace PDF' : 'Upload PDF'}</button>
        <button on:click={() => coverInput.click()} disabled={busy === 'cover'}>{props.cover ? 'Replace cover' : 'Upload cover'}</button>
        {#if props.pdf}<button on:click={() => enrich('ocr')} disabled={busy === 'ocr'}>{busy === 'ocr' ? 'Extracting…' : 'Extract text'}</button>{/if}
        <button on:click={() => enrich('embed')} disabled={busy === 'embed'}>{busy === 'embed' ? 'Embedding…' : 'Embed metadata'}</button>
        {#if props.embedding}<button on:click={findSimilar} disabled={busy === 'similar'}>Find similar</button>{/if}
      </div>
    </div>
  </header>

  {#if message}<p class="ok">{message}</p>{/if}
  {#if error}<p class="err">{error}</p>{/if}

  {#if editing}
    <form class="editor" on:submit|preventDefault={saveMetadata}>
      <label>Title <input bind:value={form.title} required /></label>
      <label>Subtitle <input bind:value={form.subtitle} /></label>
      <label>Authors <input bind:value={authors} placeholder="semicolon-separated" /></label>
      <div><label>Year <input type="number" bind:value={form.year} /></label><label>Edition <input bind:value={form.edition} /></label><label>Publisher <input bind:value={form.publisher} /></label></div>
      <label>Description <textarea rows="5" bind:value={form.description}></textarea></label>
      <button disabled={busy === 'metadata'}>Save</button> <button type="button" on:click={() => editing = false}>Cancel</button>
    </form>
  {/if}

  {#if props.description}<section><h3>Description</h3><p>{props.description}</p></section>{/if}
  {#if props.subjects?.length}<p class="subjects">{props.subjects.join(' · ')}</p>{/if}

  {#if pdfUrl}
    <section><h3>PDF</h3><iframe src={pdfUrl} title="Book PDF"></iframe><p><a href={pdfUrl} target="_blank" rel="noopener">Open PDF in a new tab</a></p></section>
  {/if}

  {#if props.text}
    <section>
      <h3>Search book text</h3>
      <form class="search" on:submit|preventDefault={searchText}><input bind:value={query} placeholder="Search OCR text…" /><button disabled={busy === 'search'}>Search</button><a href="/api/books/{node.id}/text" target="_blank" rel="noopener">Full text</a></form>
      {#if textHits.length}<ul>{#each textHits as hit}<li><strong>PDF page {hit.pdf_page}</strong> — {hit.snippet}</li>{/each}</ul>{/if}
    </section>
  {/if}

  {#if similar.length}<section><h3>Similar books</h3><ul>{#each similar as item}<li><a href="/nodes/{item.node_id}">{item.node.properties?.title}</a> ({item.score.toFixed(3)})</li>{/each}</ul></section>{/if}

  <section>
    <h3>Citations</h3>
    <form class="citation" on:submit|preventDefault={addCitation}><input bind:value={citationTarget} placeholder="Paper or book UUID" required /><input bind:value={citationContext} placeholder="Context or page" /><button disabled={busy === 'citation'}>Add citation</button></form>
    {#if outgoing.length}<h4>Cites</h4><ul>{#each outgoing as item}<li><a href="/nodes/{item.node.id}">{item.node.properties?.title || item.node.id}</a>{#if item.edge.properties?.context} — {item.edge.properties.context}{/if}</li>{/each}</ul>{/if}
    {#if incoming.length}<h4>Cited by</h4><ul>{#each incoming as item}<li><a href="/nodes/{item.node.id}">{item.node.properties?.title || item.node.id}</a></li>{/each}</ul>{/if}
  </section>

  <BookAttachmentsPanel bookId={node.id} />
</article>

<style>
  article { max-width: 1100px; margin: 0 auto; }
  .book-header { display: flex; gap: 1.4rem; align-items: flex-start; }
  .cover { width: 180px; max-height: 270px; object-fit: contain; border: 1px solid var(--line); }
  h1 { margin: 0; } h2 { color: var(--ink-2); font-size: 1.2rem; font-weight: 400; }
  .meta, .ids, .subjects { color: var(--ink-2); }
  .ids { display: flex; flex-wrap: wrap; gap: .8rem; font-size: .85rem; }
  .actions, .search, .citation { display: flex; flex-wrap: wrap; gap: .5rem; align-items: center; }
  section { margin-top: 1.5rem; }
  iframe { width: 100%; height: 72vh; border: 1px solid var(--border); }
  .editor { padding: 1rem; background: var(--surface-2); display: grid; gap: .6rem; }
  .editor label { display: grid; gap: .2rem; }
  .editor div { display: flex; gap: .6rem; flex-wrap: wrap; }
  input, textarea { min-width: 0; }
  .editor input { flex: 1 1 8rem; }
  textarea { width: 100%; box-sizing: border-box; }
  .search input, .citation input { flex: 1; }
  .ok { color: var(--ok); } .err { color: var(--danger); }
  @media (max-width: 650px) {
    .book-header { display: block; }
    .cover { width: 120px; float: right; margin-left: 1rem; }
    iframe { height: calc(100dvh - 12rem); min-height: 20rem; }
  }
</style>
