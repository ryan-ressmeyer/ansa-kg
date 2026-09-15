<script>
  import { onMount } from 'svelte';
  import { api } from '$lib/api.js';
  import RowActions from '$lib/RowActions.svelte';

  let search = '';
  let authors = [];
  let selected = new Set();
  let busy = false;
  let loading = true;
  let error = null;

  async function refresh() {
    loading = true;
    error = null;
    try {
      authors = await api.listNodes({ type: 'author' });
    } catch (e) {
      error = String(e.message || e);
    } finally {
      loading = false;
    }
    const visible = new Set(authors.map((n) => n.id));
    const pruned = new Set([...selected].filter((id) => visible.has(id)));
    if (pruned.size !== selected.size) selected = pruned;
  }

  function toggleSelected(id) {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id); else next.add(id);
    selected = next;
  }

  function toggleAll(e) {
    if (e.target.checked) {
      selected = new Set(filtered.map((n) => n.id));
    } else {
      selected = new Set();
    }
  }

  async function deleteNodes(ids) {
    if (ids.length === 0) return;
    busy = true;
    const errors = [];
    for (const id of ids) {
      try {
        await api.deleteNode(id);
      } catch (e) {
        errors.push(`${id.slice(0, 8)}: ${e.message}`);
      }
    }
    busy = false;
    if (errors.length) alert(`Some deletes failed:\n${errors.join('\n')}`);
    selected = new Set();
    await refresh();
  }

  async function deleteSelected() {
    const ids = [...selected];
    if (!ids.length) return;
    if (!confirm(`Delete ${ids.length} author(s)? This cannot be undone.`)) return;
    await deleteNodes(ids);
  }

  function rowActions(n) {
    return [
      {
        label: 'Delete',
        danger: true,
        run: async () => {
          if (!confirm(`Delete author ${n.id.slice(0, 8)}? This cannot be undone.`)) return;
          await deleteNodes([n.id]);
        },
      },
    ];
  }

  $: filtered = (() => {
    if (!search) return authors;
    const s = search.toLowerCase();
    return authors.filter((n) => {
      const name = n.properties?.name;
      return typeof name === 'string' && name.toLowerCase().includes(s);
    });
  })();
  $: allSelected = filtered.length > 0 && filtered.every((n) => selected.has(n.id));

  onMount(refresh);
</script>

<h2>Authors</h2>
<div class="toolbar">
  <input
    placeholder="search by name..."
    bind:value={search}
  />
  <span class="count muted">{filtered.length}{filtered.length === authors.length ? '' : ` of ${authors.length}`}</span>
</div>

{#if error}<p class="err">{error}</p>{/if}

{#if selected.size > 0}
  <div class="bar">
    <span>{selected.size} selected</span>
    <button type="button" class="danger" on:click={deleteSelected} disabled={busy}>
      Delete selected
    </button>
    <button type="button" on:click={() => (selected = new Set())}>Clear</button>
  </div>
{/if}

{#if loading}
  <p>Loading…</p>
{:else if filtered.length === 0}
  <p class="muted">No authors{search ? ' match the search' : ''}.</p>
{:else}
  <table class="rows">
    <thead>
      <tr>
        <th class="select-col">
          <input type="checkbox" checked={allSelected} on:change={toggleAll} />
        </th>
        <th>name</th>
        <th>id</th>
        <th>provenance</th>
        <th class="actions-col"></th>
      </tr>
    </thead>
    <tbody>
      {#each filtered as n}
        <tr>
          <td class="select-col">
            <input
              type="checkbox"
              checked={selected.has(n.id)}
              on:change={() => toggleSelected(n.id)}
            />
          </td>
          <td class="primary">
            <a href="/nodes/{n.id}">{n.properties?.name ?? n.id.slice(0, 8)}</a>
            <div class="sub"><code>{n.id.slice(0, 8)}</code><span>{n.provenance}</span></div>
          </td>
          <td><code>{n.id.slice(0, 8)}</code></td>
          <td class="prov">{n.provenance}</td>
          <td class="actions-col"><RowActions actions={rowActions(n)} /></td>
        </tr>
      {/each}
    </tbody>
  </table>
{/if}

<style>
  .toolbar { display: flex; gap: 1rem; margin-bottom: 1rem; align-items: center; }
  .toolbar > input { flex: 1 1 12rem; }
  .count { margin-left: auto; font-size: 0.85rem; }
  .select-col { width: 1.5rem; }
  .prov { white-space: nowrap; }
  .actions-col { width: 2rem; text-align: right; }
  .muted { color: var(--muted); }
  .err { color: var(--danger); }
</style>
