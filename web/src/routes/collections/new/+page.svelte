<script>
  import { goto } from '$app/navigation';
  import { api } from '$lib/api.js';

  let name = '';
  let description = '';
  let kind = '';
  let status = '';
  let saving = false;
  let error = null;

  async function save() {
    if (!name.trim() || saving) return;
    saving = true;
    error = null;
    try {
      const coll = await api.createCollection({
        name: name.trim(),
        description: description || undefined,
        kind: kind || undefined,
        status: status || undefined,
      });
      await goto(`/collections/${coll.id}`);
    } catch (e) {
      error = String(e.message || e);
    } finally {
      saving = false;
    }
  }
</script>

<h2>New collection</h2>

<label>
  Name
  <input type="text" bind:value={name} />
</label>

<label>
  Kind
  <input type="text" bind:value={kind} placeholder="project | theme | reading-list | …" />
</label>

<label>
  Status
  <input type="text" bind:value={status} placeholder="active | archived | …" />
</label>

<label class="body-label">
  Description
  <textarea bind:value={description}></textarea>
</label>

{#if error}<p class="err">{error}</p>{/if}

<div class="actions">
  <button on:click={save} disabled={!name.trim() || saving}>{saving ? 'Saving…' : 'Create collection'}</button>
  <a class="back" href="/collections">Cancel</a>
</div>

<style>
  h2 { margin: 0 0 1rem; }
  label { display: block; margin-bottom: 0.75rem; font-size: 0.85rem; color: #52525b; }
  input, textarea { display: block; width: 100%; padding: 0.4rem 0.6rem; border: 1px solid #d4d4d8; border-radius: 4px; font-size: 0.95rem; margin-top: 0.25rem; box-sizing: border-box; }
  textarea { min-height: 10rem; font-family: ui-monospace, monospace; }
  .err { color: #dc2626; }
  .actions { display: flex; gap: 0.75rem; align-items: center; margin-top: 1rem; }
  button { padding: 0.4rem 1rem; background: #18181b; color: #fafafa; border: none; border-radius: 4px; cursor: pointer; }
  button:disabled { opacity: 0.5; cursor: not-allowed; }
  .back { font-size: 0.85rem; color: #52525b; text-decoration: none; }
</style>
