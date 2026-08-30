<script>
  import { onMount } from 'svelte';
  import { api } from '$lib/api.js';
  import { loadSlot, getOrphanRule } from '$lib/slots.js';
  import RowActions from '$lib/RowActions.svelte';

  let typeFilter = '';
  let search = '';
  let nodes = [];
  let nodeTypes = [];
  let transientTypes = new Set();
  let showTransient = false;
  let selected = new Set();
  let busy = false;
  let orphanMode = false;       // when true, the list shows only orphan results

  let ColumnsComponent = null;
  let FiltersComponent = null;
  let ActionsComponent = null;
  let filterState = {};   // controlled by the active filters component

  async function refreshSlots() {
    if (typeFilter) {
      ColumnsComponent = await loadSlot('list-columns', typeFilter);
      FiltersComponent = await loadSlot('list-filters', typeFilter);
      ActionsComponent = await loadSlot('page-actions', typeFilter);
    } else {
      ColumnsComponent = null;
      FiltersComponent = null;
      ActionsComponent = null;
    }
    filterState = {};
  }

  // Types that have FTS coverage server-side.
  const FTS_TYPES = new Set(['paper', 'book', 'note']);

  async function refresh() {
    const types = await api.listTypes();
    transientTypes = new Set(types.transient_nodes ?? []);
    nodeTypes = showTransient
      ? types.nodes
      : types.nodes.filter((t) => !transientTypes.has(t));

    let list;
    if (orphanMode && typeFilter && getOrphanRule(typeFilter)) {
      const rule = getOrphanRule(typeFilter);
      list = await api.findOrphans({
        type: typeFilter, edge: rule.edge, direction: rule.direction,
      });
    } else {
      const useFts = search && typeFilter && FTS_TYPES.has(typeFilter);
      if (useFts) {
        const hits = await api.search({ q: search, type: typeFilter, limit: 200 });
        // Hydrate hits to full node records, preserving rank order.
        list = await Promise.all(hits.map((h) => api.getNode(h.node_id)));
      } else {
        list = await api.listNodes(typeFilter ? { type: typeFilter } : {});
      }
    }

    let filtered = list;
    if (!typeFilter && !showTransient) {
      filtered = filtered.filter((n) => !transientTypes.has(n.type));
    }
    if (search && !useFts) {
      const s = search.toLowerCase();
      filtered = filtered.filter((n) =>
        JSON.stringify(n.properties || {}).toLowerCase().includes(s)
      );
    }
    if (FiltersComponent && filterState && typeof filterState.predicate === 'function') {
      filtered = filtered.filter(filterState.predicate);
    }
    nodes = filtered;
    // Drop selections for rows that vanished.
    const visible = new Set(nodes.map((n) => n.id));
    const pruned = new Set([...selected].filter((id) => visible.has(id)));
    if (pruned.size !== selected.size) selected = pruned;
  }

  async function onTypeChange() {
    selected = new Set();
    orphanMode = false;
    await refreshSlots();
    await refresh();
  }

  async function findOrphans() {
    orphanMode = true;
    selected = new Set();
    await refresh();
  }

  async function exitOrphanMode() {
    orphanMode = false;
    selected = new Set();
    await refresh();
  }

  async function pruneAllOrphans() {
    const ids = nodes.map((n) => n.id);
    if (!ids.length) return;
    if (!confirm(`Delete all ${ids.length} orphan ${typeFilter}(s)? This cannot be undone.`)) return;
    await deleteNodes(ids);
    // After prune, stay in orphan mode so the user sees the cleared list.
  }

  function toggleSelected(id) {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id); else next.add(id);
    selected = next;
  }

  function toggleAll(e) {
    if (e.target.checked) {
      selected = new Set(nodes.map((n) => n.id));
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
    if (!confirm(`Delete ${ids.length} node(s)? This cannot be undone.`)) return;
    await deleteNodes(ids);
  }

  function rowActions(n) {
    return [
      {
        label: 'Delete',
        danger: true,
        run: async () => {
          if (!confirm(`Delete node ${n.id.slice(0, 8)}? This cannot be undone.`)) return;
          await deleteNodes([n.id]);
        },
      },
    ];
  }

  // Re-run filtering when the plugin filter component changes its state.
  $: if (filterState) refresh();
  $: allSelected = nodes.length > 0 && nodes.every((n) => selected.has(n.id));
  $: orphanRule = typeFilter ? getOrphanRule(typeFilter) : null;

  onMount(refresh);
</script>

<h2>Nodes</h2>
<div class="toolbar">
  <label>Type:
    <select bind:value={typeFilter} on:change={onTypeChange}>
      <option value="">all</option>
      {#each nodeTypes as t}<option value={t}>{t}</option>{/each}
    </select>
  </label>
  <input
    placeholder="search properties..."
    bind:value={search}
    on:input={refresh}
    disabled={orphanMode}
  />
  {#if orphanRule && !orphanMode}
    <button type="button" class="orphan-trigger" on:click={findOrphans}>
      Find orphans
    </button>
  {/if}
  {#if ActionsComponent}
    <span class="page-actions"><svelte:component this={ActionsComponent} /></span>
  {/if}
  {#if transientTypes.size > 0}
    <label class="transient-toggle" title="Show plugin-internal placeholder types (e.g. cite_candidate)">
      <input type="checkbox" bind:checked={showTransient} on:change={refresh} />
      Show transient
    </label>
  {/if}
</div>

{#if orphanMode && orphanRule}
  <div class="orphan-bar">
    <span>
      {nodes.length} orphan {typeFilter}{nodes.length === 1 ? '' : 's'}
      <span class="muted">— {orphanRule.label}</span>
    </span>
    <button type="button" class="danger" on:click={pruneAllOrphans} disabled={busy || nodes.length === 0}>
      Prune all
    </button>
    <button type="button" on:click={exitOrphanMode}>Cancel</button>
  </div>
{/if}

{#if FiltersComponent}
  <div class="plugin-filters">
    <svelte:component this={FiltersComponent} bind:state={filterState} />
  </div>
{/if}

{#if selected.size > 0}
  <div class="bulk-bar">
    <span>{selected.size} selected</span>
    <button type="button" class="danger" on:click={deleteSelected} disabled={busy}>
      Delete selected
    </button>
    <button type="button" on:click={() => (selected = new Set())}>Clear</button>
  </div>
{/if}

{#if ColumnsComponent}
  <svelte:component
    this={ColumnsComponent}
    {nodes}
    {selected}
    {toggleSelected}
    {toggleAll}
    {allSelected}
    {rowActions}
  />
{:else}
  <table>
    <thead>
      <tr>
        <th class="select-col">
          <input type="checkbox" checked={allSelected} on:change={toggleAll} />
        </th>
        <th>type</th>
        <th>id</th>
        <th>summary</th>
        <th>provenance</th>
        <th class="actions-col"></th>
      </tr>
    </thead>
    <tbody>
      {#each nodes as n}
        <tr>
          <td class="select-col">
            <input
              type="checkbox"
              checked={selected.has(n.id)}
              on:change={() => toggleSelected(n.id)}
            />
          </td>
          <td>{n.type}</td>
          <td><a href="/nodes/{n.id}"><code>{n.id.slice(0, 8)}</code></a></td>
          <td>{n.properties?.title || n.properties?.name || ''}</td>
          <td>{n.provenance}</td>
          <td class="actions-col"><RowActions actions={rowActions(n)} /></td>
        </tr>
      {/each}
    </tbody>
  </table>
{/if}

<style>
  .toolbar { display: flex; gap: 1rem; margin-bottom: 1rem; align-items: center; }
  .page-actions { margin-left: auto; }
  .plugin-filters { margin-bottom: 1rem; padding: 0.5rem 0.75rem; background: #f9fafb; border: 1px solid #e4e4e7; border-radius: 4px; }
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
  .orphan-trigger {
    padding: 0.25rem 0.6rem; border: 1px solid #d4d4d8;
    background: white; border-radius: 3px; cursor: pointer;
  }
  .orphan-bar {
    display: flex; gap: 0.75rem; align-items: center;
    margin-bottom: 0.75rem; padding: 0.5rem 0.75rem;
    background: #fef9c3; border: 1px solid #fde68a; border-radius: 4px;
    font-size: 0.9rem;
  }
  .orphan-bar .muted { color: #71717a; }
  .orphan-bar button {
    padding: 0.25rem 0.6rem; border: 1px solid #d4d4d8;
    background: white; border-radius: 3px; cursor: pointer;
  }
  .orphan-bar button.danger { color: #b91c1c; border-color: #fca5a5; }
  .orphan-bar button:disabled { opacity: 0.5; cursor: not-allowed; }
  input, select { padding: 0.25rem 0.5rem; }
  table { width: 100%; border-collapse: collapse; }
  th, td { text-align: left; padding: 0.4rem 0.6rem; border-bottom: 1px solid #e4e4e7; font-size: 0.9rem; }
  th { background: #f4f4f5; }
  code { font-size: 0.85rem; }
  .select-col { width: 1.5rem; }
  .actions-col { width: 2rem; text-align: right; }
</style>
