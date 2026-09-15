<script>
  // Attachments panel rendered inline on the paper detail page.
  // Uploads via multipart POST, lists with download/delete affordances.
  import { onMount } from 'svelte';
  import { api } from '$lib/api.js';

  export let paperId;

  const KINDS = [
    'supplementary-pdf',
    'dataset',
    'video',
    'code',
    'figure',
    'other',
  ];

  let rows = [];
  let loading = true;
  let listError = null;

  // upload form state
  let fileInput;
  let kind = 'supplementary-pdf';
  let title = '';
  let description = '';
  let uploading = false;
  let uploadError = null;

  onMount(refresh);

  async function refresh() {
    loading = true;
    listError = null;
    try {
      rows = await api.listAttachmentsFor(paperId);
    } catch (e) {
      listError = String(e.message || e);
    } finally {
      loading = false;
    }
  }

  async function upload() {
    const file = fileInput?.files?.[0];
    if (!file) {
      uploadError = 'Pick a file first.';
      return;
    }
    uploading = true;
    uploadError = null;
    try {
      await api.uploadAttachment(paperId, file, { kind, title, description });
      // reset form
      fileInput.value = '';
      title = '';
      description = '';
      await refresh();
    } catch (e) {
      uploadError = String(e.message || e);
    } finally {
      uploading = false;
    }
  }

  async function remove(id) {
    if (!confirm('Delete this attachment? The file is removed from disk.')) return;
    try {
      await api.deleteAttachment(id);
      await refresh();
    } catch (e) {
      listError = String(e.message || e);
    }
  }

  function formatSize(n) {
    if (n == null) return '';
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
    if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
    return `${(n / 1024 / 1024 / 1024).toFixed(1)} GB`;
  }
</script>

<section class="panel">
  <header>
    <h3>Attachments ({rows.length})</h3>
  </header>

  <form class="upload" on:submit|preventDefault={upload}>
    <input type="file" bind:this={fileInput} disabled={uploading} required />
    <select bind:value={kind} disabled={uploading}>
      {#each KINDS as k}<option value={k}>{k}</option>{/each}
    </select>
    <input
      type="text"
      placeholder="Title (optional)"
      bind:value={title}
      disabled={uploading}
    />
    <input
      type="text"
      placeholder="Description (optional)"
      bind:value={description}
      disabled={uploading}
    />
    <button type="submit" disabled={uploading}>
      {uploading ? 'Uploading…' : 'Upload'}
    </button>
  </form>
  {#if uploadError}<p class="err">Upload failed: {uploadError}</p>{/if}

  {#if listError}
    <p class="err">{listError}</p>
  {:else if loading}
    <p class="muted">Loading…</p>
  {:else if rows.length === 0}
    <p class="muted">No attachments yet.</p>
  {:else}
    <ul>
      {#each rows as a}
        <li>
          <div class="row">
            <span class="filename">
              <a href="/attachments/{a.id}">{a.title || a.filename}</a>
            </span>
            <span class="kind">{a.kind}</span>
            <span class="size">{formatSize(a.size_bytes)}</span>
            <span class="actions">
              <a
                href="/api/attachments/{a.id}/content"
                download={a.filename}
                title="Download"
              >Download</a>
              <button type="button" class="rm" on:click={() => remove(a.id)}>Delete</button>
            </span>
          </div>
          {#if a.description}<p class="desc">{a.description}</p>{/if}
        </li>
      {/each}
    </ul>
  {/if}
</section>

<style>
  .panel { margin-top: 1.5rem; padding: 0.75rem 1rem; background: var(--surface-2); border: 1px solid var(--line); border-radius: 4px; }
  header { display: flex; justify-content: space-between; align-items: baseline; }
  h3 { margin: 0; font-size: 1rem; }
  .upload { display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: center; margin: 0.6rem 0; }
  .upload input[type="text"] { padding: 0.25rem 0.4rem; border: 1px solid var(--border); border-radius: 3px; min-width: 9rem; }
  .upload select { padding: 0.25rem 0.4rem; }
  .upload button { padding: 0.25rem 0.7rem; }
  ul { list-style: none; padding: 0; margin: 0.5rem 0 0; }
  li { padding: 0.4rem 0; border-bottom: 1px solid var(--line); }
  li:last-child { border-bottom: none; }
  .row { display: flex; flex-wrap: wrap; gap: 0.75rem; align-items: baseline; }
  .filename { flex: 1; min-width: 12rem; }
  .kind { color: var(--ink-2); font-size: 0.8rem; background: var(--line); padding: 0.05rem 0.4rem; border-radius: 3px; }
  .size { color: var(--muted); font-size: 0.8rem; }
  .actions { display: flex; gap: 0.5rem; font-size: 0.85rem; }
  .actions a { color: var(--accent); text-decoration: none; }
  .actions a:hover { text-decoration: underline; }
  .rm { border: 0; background: none; color: var(--danger); cursor: pointer; padding: 0; font: inherit; }
  .rm:hover { text-decoration: underline; }
  .desc { color: var(--ink-2); font-size: 0.85rem; margin: 0.25rem 0 0; }
  .muted { color: var(--muted); font-size: 0.9rem; }
  .err { color: var(--danger); font-size: 0.85rem; }
</style>
