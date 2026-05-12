<script>
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { api } from '$lib/api.js';

  let title = '';
  let body = '';
  let tagText = '';
  let target = '';
  let targetNode = null;
  let targetError = null;
  let saving = false;
  let error = null;

  $: target = $page.url.searchParams.get('target') || '';

  $: if (target) loadTarget(target);

  async function loadTarget(id) {
    targetError = null;
    try {
      targetNode = await api.getNode(id);
    } catch (e) {
      targetNode = null;
      targetError = String(e.message || e);
    }
  }

  async function save() {
    if (!title.trim() || saving) return;
    saving = true;
    error = null;
    const tags = tagText.split(',').map((t) => t.trim()).filter(Boolean);
    try {
      const note = await api.createNote({
        title: title.trim(),
        body,
        tags: tags.length ? tags : undefined,
        attach_to: target || undefined,
      });
      await goto(`/notes/${note.id}`);
    } catch (e) {
      error = String(e.message || e);
    } finally {
      saving = false;
    }
  }
</script>

<h2>New note</h2>

{#if target}
  <p class="target">
    Will attach to:
    {#if targetNode}
      <a href="/nodes/{target}">{targetNode.type}: {targetNode.properties?.title || targetNode.properties?.name || target.slice(0, 8)}</a>
    {:else if targetError}
      <span class="err">{targetError}</span>
    {:else}
      <code>{target}</code>
    {/if}
  </p>
{/if}

<label>
  Title
  <input type="text" bind:value={title} />
</label>

<label>
  Tags (comma-separated)
  <input type="text" bind:value={tagText} placeholder="idea, todo" />
</label>

<label class="body-label">
  Body
  <textarea bind:value={body}></textarea>
</label>

{#if error}<p class="err">{error}</p>{/if}

<div class="actions">
  <button on:click={save} disabled={!title.trim() || saving}>{saving ? 'Saving…' : 'Create note'}</button>
  <a class="back" href="/notes">Cancel</a>
</div>

<style>
  h2 { margin: 0 0 1rem; }
  label { display: block; margin-bottom: 0.75rem; font-size: 0.85rem; color: #52525b; }
  input, textarea { display: block; width: 100%; padding: 0.4rem 0.6rem; border: 1px solid #d4d4d8; border-radius: 4px; font-size: 0.95rem; margin-top: 0.25rem; }
  textarea { min-height: 18rem; font-family: ui-monospace, monospace; }
  .target { font-size: 0.9rem; }
  .err { color: #dc2626; }
  .actions { display: flex; gap: 0.75rem; align-items: center; margin-top: 1rem; }
  button { padding: 0.4rem 1rem; background: #18181b; color: #fafafa; border: none; border-radius: 4px; cursor: pointer; }
  button:disabled { opacity: 0.5; cursor: not-allowed; }
  .back { font-size: 0.85rem; color: #52525b; text-decoration: none; }
</style>
