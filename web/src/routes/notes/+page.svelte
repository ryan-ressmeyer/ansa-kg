<script>
  import { onMount } from 'svelte';
  import { api } from '$lib/api.js';

  let notes = [];
  let search = '';
  let tagFilter = '';
  let loading = true;
  let error = null;

  $: filtered = notes.filter((n) => {
    if (tagFilter) {
      const t = tagFilter.toLowerCase();
      const tags = (n.properties?.tags ?? []).map((x) => String(x).toLowerCase());
      if (!tags.some((x) => x.includes(t))) return false;
    }
    return true;
  });

  onMount(refresh);

  async function refresh() {
    loading = true;
    error = null;
    try {
      let list;
      if (search) {
        const hits = await api.search({ q: search, type: 'note', limit: 200 });
        const byId = new Map();
        for (const h of hits) byId.set(h.node_id, h);
        const fulls = await Promise.all(hits.map((h) => api.getNode(h.node_id).catch(() => null)));
        list = fulls.filter(Boolean);
      } else {
        list = await api.listNodes({ type: 'note', limit: 500 });
      }
      notes = list;
    } catch (e) {
      error = String(e.message || e);
    } finally {
      loading = false;
    }
  }
</script>

<header>
  <h2>Notes</h2>
  <a class="btn" href="/notes/new">+ New note</a>
</header>

<div class="controls">
  <input type="search" placeholder="Search title + body…" bind:value={search} on:change={refresh} />
  <input type="text" placeholder="Tag contains…" bind:value={tagFilter} />
</div>

{#if error}<p class="err">{error}</p>{/if}
{#if loading}
  <p>Loading…</p>
{:else if filtered.length === 0}
  <p class="muted">No notes match.</p>
{:else}
  <table class="rows">
    <thead>
      <tr><th>title</th><th>tags</th><th>updated</th></tr>
    </thead>
    <tbody>
      {#each filtered as n}
        <tr>
          <td class="primary">
            <a href="/notes/{n.id}">{n.properties?.title ?? n.id.slice(0, 8)}</a>
            <div class="sub">
              {#if (n.properties?.tags ?? []).length}<span>{#each (n.properties?.tags ?? []) as t}<span class="tag">{t}</span>{/each}</span>{/if}
              {#if n.updated_at}<span>{new Date(n.updated_at).toLocaleDateString()}</span>{/if}
            </div>
          </td>
          <td>
            {#each (n.properties?.tags ?? []) as t}<span class="tag">{t}</span>{/each}
          </td>
          <td>{n.updated_at ? new Date(n.updated_at).toLocaleString() : ''}</td>
        </tr>
      {/each}
    </tbody>
  </table>
{/if}

<style>
  header { display: flex; justify-content: space-between; align-items: baseline; }
  h2 { margin: 0; }
  .controls { display: flex; gap: 0.75rem; margin: 1rem 0; flex-wrap: wrap; }
  .controls input { flex: 1 1 12rem; }
  .tag { background: var(--line); padding: 0.05rem 0.4rem; border-radius: 3px; margin-right: 0.25rem; font-size: 0.8rem; }
  .err { color: var(--danger); }
  .muted { color: var(--muted); }
</style>
