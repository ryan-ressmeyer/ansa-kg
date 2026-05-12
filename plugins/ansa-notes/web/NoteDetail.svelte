<script>
  import { onMount } from 'svelte';
  import { api } from '$lib/api.js';

  export let node;
  export let neighbors = [];

  $: props = node?.properties ?? {};

  let body = '';
  let original = '';
  let mtime = null;
  let loading = true;
  let saving = false;
  let error = null;
  let editing = false;

  $: dirty = body !== original;
  $: targets = neighbors.filter((n) => n.edge?.type === 'note_of');

  onMount(() => load());

  async function load() {
    loading = true;
    error = null;
    try {
      const r = await api.getNote(node.id);
      body = r.body ?? '';
      original = body;
      mtime = r.mtime ?? null;
    } catch (e) {
      error = String(e.message || e);
    } finally {
      loading = false;
    }
  }

  async function save() {
    if (!dirty || saving) return;
    saving = true;
    error = null;
    try {
      const r = await api.updateNote(node.id, { body });
      original = body;
      mtime = r.mtime ?? null;
      editing = false;
    } catch (e) {
      error = String(e.message || e);
    } finally {
      saving = false;
    }
  }

  function cancel() {
    body = original;
    editing = false;
  }

  async function remove() {
    if (!confirm('Delete this note?')) return;
    await api.deleteNote(node.id);
    window.location.href = '/notes';
  }
</script>

<header>
  <h2>{props.title || node.id.slice(0, 8)}</h2>
  <div class="meta">
    {#each (props.tags ?? []) as t}
      <span class="tag">{t}</span>
    {/each}
    <span class="id"><code>{node.id}</code></span>
  </div>
</header>

{#if targets.length > 0}
  <p class="targets">
    Attached to:
    {#each targets as item, i}
      <a href="/nodes/{item.node.id}">{item.node.type}: {item.node.properties?.title || item.node.properties?.name || item.node.id.slice(0, 8)}</a>{i < targets.length - 1 ? ', ' : ''}
    {/each}
  </p>
{/if}

{#if error}
  <p class="err">{error}</p>
{/if}

{#if loading}
  <p>Loading...</p>
{:else if editing}
  <textarea bind:value={body}></textarea>
  <div class="actions">
    <button on:click={save} disabled={!dirty || saving}>{saving ? 'Saving…' : 'Save'}</button>
    <button on:click={cancel}>Cancel</button>
  </div>
{:else}
  <pre class="body">{body || '(empty)'}</pre>
  <div class="actions">
    <button on:click={() => (editing = true)}>Edit body</button>
    <button class="danger" on:click={remove}>Delete</button>
    <a class="back" href="/notes">← All notes</a>
  </div>
{/if}

<style>
  header { display: flex; justify-content: space-between; align-items: baseline; gap: 1rem; }
  h2 { margin: 0; }
  .meta { font-size: 0.85rem; color: #71717a; display: flex; gap: 0.5rem; align-items: center; flex-wrap: wrap; }
  .tag { background: #e4e4e7; padding: 0.05rem 0.4rem; border-radius: 3px; }
  .targets { font-size: 0.9rem; color: #52525b; }
  .id code { font-size: 0.75rem; }
  .err { color: #dc2626; }
  pre.body { white-space: pre-wrap; background: #fafafa; border: 1px solid #e4e4e7; padding: 1rem; border-radius: 4px; font-family: ui-monospace, monospace; font-size: 0.9rem; }
  textarea { width: 100%; min-height: 24rem; font-family: ui-monospace, monospace; font-size: 0.9rem; padding: 0.75rem; border: 1px solid #d4d4d8; border-radius: 4px; }
  .actions { display: flex; gap: 0.5rem; align-items: center; margin-top: 0.75rem; }
  button { padding: 0.35rem 0.75rem; border: 1px solid #d4d4d8; background: #fff; border-radius: 4px; cursor: pointer; }
  button:disabled { opacity: 0.5; cursor: not-allowed; }
  button.danger { color: #dc2626; border-color: #fecaca; }
  .back { margin-left: auto; font-size: 0.85rem; color: #52525b; text-decoration: none; }
</style>
