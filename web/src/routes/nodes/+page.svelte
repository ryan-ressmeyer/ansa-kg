<script>
  import { onMount } from 'svelte';
  import { api } from '$lib/api.js';
  import { loadSlot } from '$lib/slots.js';

  let typeFilter = '';
  let search = '';
  let nodes = [];
  let nodeTypes = [];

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

  // Types that have FTS coverage server-side. Today: papers.
  const FTS_TYPES = new Set(['paper']);

  async function refresh() {
    const types = await api.listTypes();
    nodeTypes = types.nodes;

    let list;
    const useFts = search && typeFilter && FTS_TYPES.has(typeFilter);
    if (useFts) {
      const hits = await api.search({ q: search, type: typeFilter, limit: 200 });
      // Hydrate hits to full node records, preserving rank order.
      list = await Promise.all(hits.map((h) => api.getNode(h.node_id)));
    } else {
      list = await api.listNodes(typeFilter ? { type: typeFilter } : {});
    }

    let filtered = list;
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
  }

  async function onTypeChange() {
    await refreshSlots();
    await refresh();
  }

  // Re-run filtering when the plugin filter component changes its state.
  $: if (filterState) refresh();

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
  <input placeholder="search properties..." bind:value={search} on:input={refresh} />
  {#if ActionsComponent}
    <span class="page-actions"><svelte:component this={ActionsComponent} /></span>
  {/if}
</div>

{#if FiltersComponent}
  <div class="plugin-filters">
    <svelte:component this={FiltersComponent} bind:state={filterState} />
  </div>
{/if}

{#if ColumnsComponent}
  <svelte:component this={ColumnsComponent} {nodes} />
{:else}
  <table>
    <thead>
      <tr><th>type</th><th>id</th><th>summary</th><th>provenance</th></tr>
    </thead>
    <tbody>
      {#each nodes as n}
        <tr>
          <td>{n.type}</td>
          <td><a href="/nodes/{n.id}"><code>{n.id.slice(0, 8)}</code></a></td>
          <td>{n.properties?.title || n.properties?.name || ''}</td>
          <td>{n.provenance}</td>
        </tr>
      {/each}
    </tbody>
  </table>
{/if}

<style>
  .toolbar { display: flex; gap: 1rem; margin-bottom: 1rem; align-items: center; }
  .page-actions { margin-left: auto; }
  .plugin-filters { margin-bottom: 1rem; padding: 0.5rem 0.75rem; background: #f9fafb; border: 1px solid #e4e4e7; border-radius: 4px; }
  input, select { padding: 0.25rem 0.5rem; }
  table { width: 100%; border-collapse: collapse; }
  th, td { text-align: left; padding: 0.4rem 0.6rem; border-bottom: 1px solid #e4e4e7; font-size: 0.9rem; }
  th { background: #f4f4f5; }
  code { font-size: 0.85rem; }
</style>
