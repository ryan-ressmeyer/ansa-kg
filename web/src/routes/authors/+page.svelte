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
  <div class="bulk-bar">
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
  <table>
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
          <td><a href="/nodes/{n.id}">{n.properties?.name ?? n.id.slice(0, 8)}</a></td>
          <td><code>{n.id.slice(0, 8)}</code></td>
          <td>{n.provenance}</td>
          <td class="actions-col"><RowActions actions={rowActions(n)} /></td>
        </tr>
      {/each}
    </tbody>
  </table>
{/if}

<style>
  .toolbar { display: flex; gap: 1rem; margin-bottom: 1rem; align-items: center; }
  .count { margin-left: auto; font-size: 0.85rem; }
  .bulk-bar {
    display: flex; gap: 0.75rem; align-items: center;
    margin-bottom: 0.75rem; padding: 0.5rem 0.75rem;
    background: #eff6ff; border: 1px solid #bfdbfe; border-radius: 4px;
    font-size: 0.9rem;
  }
  .bulk-bar button {
    padding: 0.25rem 0.6rem; border: 1px solid #d4d4d8;
    background: white; border-radius: 3px; cursor: pointer;
  }
  .bulk-bar button.danger { color: #b91c1c; border-color: #fca5a5; }
  .bulk-bar button:disabled { opacity: 0.5; cursor: not-allowed; }
  input { padding: 0.25rem 0.5rem; }
  table { width: 100%; border-collapse: collapse; }
  th, td { text-align: left; padding: 0.4rem 0.6rem; border-bottom: 1px solid #e4e4e7; font-size: 0.9rem; }
  th { background: #f4f4f5; }
  code { font-size: 0.85rem; }
  .select-col { width: 1.5rem; }
  .actions-col { width: 2rem; text-align: right; }
  .muted { color: #71717a; }
  .err { color: #dc2626; }
</style>
