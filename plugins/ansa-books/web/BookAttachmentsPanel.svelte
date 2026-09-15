<script>
  import { onMount } from 'svelte';
  import { api } from '$lib/api.js';

  export let bookId;
  let rows = [];
  let fileInput;
  let kind = 'dataset';
  let title = '';
  let description = '';
  let busy = false;
  let error = '';

  onMount(refresh);

  async function refresh() {
    const response = await fetch(`/api/books/${bookId}/attachments`);
    if (!response.ok) throw new Error(await response.text());
    rows = await response.json();
  }

  async function upload() {
    const file = fileInput?.files?.[0];
    if (!file) return;
    busy = true; error = '';
    try {
      const form = new FormData();
      form.append('file', file, file.name);
      form.append('kind', kind);
      if (title) form.append('title', title);
      if (description) form.append('description', description);
      const response = await fetch(`/api/books/${bookId}/attachments`, { method: 'POST', body: form });
      if (!response.ok) throw new Error(await response.text());
      fileInput.value = ''; title = ''; description = '';
      await refresh();
    } catch (e) { error = String(e.message || e); }
    finally { busy = false; }
  }

  async function remove(id) {
    if (!confirm('Delete this attachment and its file?')) return;
    await api.deleteAttachment(id);
    await refresh();
  }
</script>

<section>
  <h3>Attachments ({rows.length})</h3>
  <form on:submit|preventDefault={upload}>
    <input bind:this={fileInput} type="file" required />
    <select bind:value={kind}><option>dataset</option><option>errata</option><option>supplementary-pdf</option><option>figure</option><option>code</option><option>other</option></select>
    <input bind:value={title} placeholder="Title" />
    <input bind:value={description} placeholder="Description" />
    <button disabled={busy}>{busy ? 'Uploading…' : 'Upload'}</button>
  </form>
  {#if error}<p class="err">{error}</p>{/if}
  <ul>
    {#each rows as row}
      <li><a href="/api/attachments/{row.id}/content" download={row.filename}>{row.title || row.filename}</a> <small>{row.kind}</small> <button on:click={() => remove(row.id)}>Delete</button></li>
    {/each}
  </ul>
</section>

<style>
  section { margin-top: 1.5rem; padding: .8rem; border: 1px solid var(--line); background: var(--surface-2); }
  form { display: flex; flex-wrap: wrap; gap: .5rem; }
  ul { padding-left: 1.2rem; }
  li { margin: .35rem 0; }
  small { color: var(--muted); margin: 0 .5rem; }
  .err { color: var(--danger); }
</style>
