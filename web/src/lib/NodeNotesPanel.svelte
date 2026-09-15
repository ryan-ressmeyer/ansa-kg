<script>
  // Generic "notes attached to this node" panel. Mounted on every node
  // detail page regardless of type; fails soft if the notes plugin isn't
  // installed on the daemon (api.listNotesFor returns []).
  import { onMount } from 'svelte';
  import { api } from '$lib/api.js';

  export let nodeId;

  let notes = [];
  let loading = true;
  let error = null;

  onMount(refresh);

  async function refresh() {
    loading = true;
    error = null;
    try {
      notes = await api.listNotesFor(nodeId);
    } catch (e) {
      error = String(e.message || e);
    } finally {
      loading = false;
    }
  }

  $: notes;  // re-render trigger after refresh
</script>

<section class="panel">
  <header>
    <h3>Notes ({notes.length})</h3>
    <a class="add" href="/notes/new?target={nodeId}">+ Add note</a>
  </header>

  {#if error}
    <p class="err">{error}</p>
  {:else if loading}
    <p class="muted">Loading…</p>
  {:else if notes.length === 0}
    <p class="muted">No notes attached.</p>
  {:else}
    <ul>
      {#each notes as n}
        <li>
          <a href="/notes/{n.id}"><strong>{n.title || n.id.slice(0, 8)}</strong></a>
          {#each (n.tags ?? []) as t}<span class="tag">{t}</span>{/each}
          {#if n.body_preview}
            <p class="preview">{n.body_preview}</p>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
</section>

<style>
  .panel { margin-top: 2rem; padding: 0.75rem 1rem; background: var(--surface-2); border: 1px solid var(--line); border-radius: 4px; }
  header { display: flex; justify-content: space-between; align-items: baseline; }
  h3 { margin: 0; font-size: 1rem; }
  .add { font-size: 0.85rem; color: var(--ink); text-decoration: none; }
  .add:hover { text-decoration: underline; }
  ul { list-style: none; padding: 0; margin: 0.5rem 0 0; }
  li { padding: 0.5rem 0; border-bottom: 1px solid var(--line); }
  li:last-child { border-bottom: none; }
  .tag { background: var(--line); padding: 0.05rem 0.4rem; border-radius: 3px; margin-left: 0.3rem; font-size: 0.75rem; }
  .preview { color: var(--ink-2); font-size: 0.85rem; margin: 0.25rem 0 0; white-space: pre-wrap; }
  .muted { color: var(--muted); font-size: 0.9rem; }
  .err { color: var(--danger); }
</style>
