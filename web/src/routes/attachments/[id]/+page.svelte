<script>
  import { page } from '$app/stores';
  import { api } from '$lib/api.js';

  let attachment = null;
  let paper = null;
  let error = null;
  let editing = false;
  let titleInput = '';
  let descInput = '';
  let kindInput = '';

  const KINDS = ['supplementary-pdf', 'dataset', 'video', 'code', 'figure', 'other'];

  async function load(id) {
    error = null;
    try {
      attachment = await api.getAttachment(id);
      if (attachment?.paper_id) {
        paper = await api.getNode(attachment.paper_id);
      } else {
        paper = null;
      }
    } catch (e) {
      error = String(e.message || e);
    }
  }

  $: if ($page.params.id) load($page.params.id);

  $: contentUrl = attachment ? `/api/attachments/${attachment.id}/content` : null;
  $: mime = attachment?.mime_type || '';
  $: isPdf = mime === 'application/pdf' || (attachment?.filename || '').endsWith('.pdf');
  $: isVideo = mime.startsWith('video/');
  $: isImage = mime.startsWith('image/');
  $: isText = mime.startsWith('text/') || /\.(py|js|ts|svelte|md|txt|json|yaml|yml|toml|sh|c|cpp|h|hpp|rs|go|java|sql|css|html)$/.test((attachment?.filename || '').toLowerCase());

  let textBody = null;
  let textLoading = false;
  async function loadText() {
    if (textBody !== null || textLoading) return;
    textLoading = true;
    try {
      const r = await fetch(contentUrl);
      textBody = await r.text();
    } catch (e) {
      textBody = `(failed to load: ${e.message || e})`;
    } finally {
      textLoading = false;
    }
  }
  $: if (isText && contentUrl) loadText();

  function startEdit() {
    titleInput = attachment.title || '';
    descInput = attachment.description || '';
    kindInput = attachment.kind || 'other';
    editing = true;
  }

  async function saveEdit() {
    try {
      attachment = await api.updateAttachment(attachment.id, {
        title: titleInput,
        description: descInput,
        kind: kindInput,
      });
      editing = false;
    } catch (e) {
      error = String(e.message || e);
    }
  }

  async function remove() {
    if (!confirm('Delete this attachment? The file is removed from disk.')) return;
    try {
      await api.deleteAttachment(attachment.id);
      if (attachment.paper_id) {
        window.location.href = `/nodes/${attachment.paper_id}`;
      } else {
        window.location.href = '/';
      }
    } catch (e) {
      error = String(e.message || e);
    }
  }
</script>

{#if error}
  <p class="err">{error}</p>
{:else if !attachment}
  <p>Loading…</p>
{:else}
  <article>
    <header>
      <h1>{attachment.title || attachment.filename}</h1>
      <p class="meta">
        <span class="kind">{attachment.kind}</span>
        <span>{attachment.filename}</span>
        {#if attachment.mime_type}<span>{attachment.mime_type}</span>{/if}
        {#if attachment.size_bytes != null}<span>{attachment.size_bytes} B</span>{/if}
      </p>
      <p class="links">
        {#if paper}
          <a href="/nodes/{paper.id}">← {paper.properties?.title || 'paper'}</a>
        {/if}
        <a href={contentUrl} download={attachment.filename}>Download</a>
        <button type="button" on:click={startEdit}>Edit metadata</button>
        <button type="button" class="rm" on:click={remove}>Delete</button>
      </p>
      {#if attachment.description}<p class="desc">{attachment.description}</p>{/if}
    </header>

    {#if editing}
      <form class="edit" on:submit|preventDefault={saveEdit}>
        <label>Title <input bind:value={titleInput} /></label>
        <label>Kind
          <select bind:value={kindInput}>
            {#each KINDS as k}<option value={k}>{k}</option>{/each}
          </select>
        </label>
        <label class="full">Description <textarea bind:value={descInput} rows="3"></textarea></label>
        <div class="actions">
          <button type="submit">Save</button>
          <button type="button" on:click={() => (editing = false)}>Cancel</button>
        </div>
      </form>
    {/if}

    <section class="preview">
      {#if isPdf}
        <iframe src={contentUrl} title={attachment.filename}></iframe>
      {:else if isVideo}
        <video controls src={contentUrl}></video>
      {:else if isImage}
        <img src={contentUrl} alt={attachment.filename} />
      {:else if isText}
        {#if textLoading}
          <p class="muted">Loading content…</p>
        {:else}
          <pre>{textBody}</pre>
        {/if}
      {:else}
        <p class="muted">No inline preview for this file type. Use Download.</p>
      {/if}
    </section>
  </article>
{/if}

<style>
  header h1 { margin: 0 0 0.25rem; }
  .meta { display: flex; gap: 0.75rem; flex-wrap: wrap; color: var(--muted); font-size: 0.85rem; margin: 0.25rem 0; }
  .kind { background: var(--line); color: var(--ink-2); padding: 0.05rem 0.4rem; border-radius: 3px; }
  .links { display: flex; gap: 0.75rem; align-items: center; margin: 0.5rem 0; }
  .links a { color: var(--accent); text-decoration: none; }
  .links a:hover { text-decoration: underline; }
  .rm { color: var(--danger); border: 0; background: none; cursor: pointer; padding: 0; font: inherit; }
  .rm:hover { text-decoration: underline; }
  button { padding: 0.25rem 0.6rem; font: inherit; }
  .desc { color: var(--ink-2); }
  .edit { display: grid; grid-template-columns: 1fr 1fr; gap: 0.5rem 0.75rem; max-width: 700px; padding: 0.75rem; background: var(--surface-2); border: 1px solid var(--line); border-radius: 0.375rem; margin: 0.75rem 0; }
  .edit label { display: grid; gap: 0.25rem; font-size: 0.85rem; color: var(--ink-2); }
  .edit input, .edit select, .edit textarea { padding: 0.3rem 0.4rem; border: 1px solid var(--border); border-radius: 0.25rem; font: inherit; }
  .edit .full { grid-column: 1 / -1; }
  .edit .actions { grid-column: 1 / -1; display: flex; gap: 0.5rem; }
  .preview { margin-top: 1rem; }
  .preview iframe { width: 100%; height: 75vh; border: 1px solid var(--line); }
  .preview video { max-width: 100%; max-height: 75vh; }
  .preview img { max-width: 100%; max-height: 75vh; object-fit: contain; }
  .preview pre { background: var(--surface-2); border: 1px solid var(--line); padding: 0.75rem; border-radius: 0.375rem; overflow: auto; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.85rem; max-height: 75vh; }
  .muted { color: var(--muted); }
  .err { color: var(--danger); }
</style>
