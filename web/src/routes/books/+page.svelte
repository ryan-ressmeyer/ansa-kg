<script>
  import { onMount } from 'svelte';
  import { api } from '$lib/api.js';
  import { loadSlot } from '$lib/slots.js';

  let all = [];
  let nodes = [];
  let search = '';
  let selected = new Set();
  let ColumnsComponent;
  let FiltersComponent;
  let ActionsComponent;
  let filterState = {};
  let sortBy = 'added';
  let sortDir = 'desc';

  async function load() {
    all = await api.listNodes({ type: 'book', summary: true });
    await refresh();
  }

  async function refresh() {
    let list = all;
    if (search.trim()) {
      const hits = await api.search({ q: search.trim(), type: 'book', limit: 200 });
      const byId = new Map(all.map((node) => [node.id, node]));
      list = hits.map((hit) => byId.get(hit.node_id)).filter(Boolean);
    }
    if (filterState?.predicate) list = list.filter(filterState.predicate);
    nodes = list;
  }

  $: sorted = [...nodes].sort((a, b) => {
    const pa = a.properties || {}; const pb = b.properties || {};
    const av = sortBy === 'added' ? a.created_at : pa[sortBy];
    const bv = sortBy === 'added' ? b.created_at : pb[sortBy];
    if (av == null) return 1; if (bv == null) return -1;
    const result = av < bv ? -1 : av > bv ? 1 : 0;
    return sortDir === 'asc' ? result : -result;
  });
  $: if (filterState) refresh();
  $: allSelected = sorted.length > 0 && sorted.every((node) => selected.has(node.id));

  function toggleSelected(id) {
    const next = new Set(selected);
    next.has(id) ? next.delete(id) : next.add(id);
    selected = next;
  }
  function toggleAll(event) { selected = event.target.checked ? new Set(sorted.map((node) => node.id)) : new Set(); }
  function rowActions(node) { return [{ label: 'Delete', danger: true, run: async () => { if (confirm(`Delete ${node.properties?.title || 'book'}?`)) { await api.deleteNode(node.id); await load(); } } }]; }

  onMount(async () => {
    [ColumnsComponent, FiltersComponent, ActionsComponent] = await Promise.all([
      loadSlot('list-columns', 'book'), loadSlot('list-filters', 'book'), loadSlot('page-actions', 'book'),
    ]);
    await load();
  });
</script>

<h2>Books</h2>
<div class="toolbar">
  <input bind:value={search} on:input={refresh} placeholder="search title, description, contributor…" />
  <select bind:value={sortBy}><option value="added">added</option><option value="year">year</option><option value="title">title</option><option value="publisher">publisher</option></select>
  <button on:click={() => sortDir = sortDir === 'asc' ? 'desc' : 'asc'}>{sortDir === 'asc' ? '↑' : '↓'}</button>
  {#if ActionsComponent}<svelte:component this={ActionsComponent} />{/if}
</div>
{#if FiltersComponent}<div class="filters"><svelte:component this={FiltersComponent} bind:state={filterState} /></div>{/if}
{#if ColumnsComponent}
  <svelte:component this={ColumnsComponent} nodes={sorted} {selected} {toggleSelected} {toggleAll} {allSelected} {rowActions} />
{:else}
  <p>Loading…</p>
{/if}

<style>
  .toolbar { display: flex; flex-wrap: wrap; gap: .6rem; margin-bottom: .8rem; }
  .toolbar > input { flex: 1; min-width: 16rem; padding: .35rem .5rem; }
  .filters { margin-bottom: 1rem; padding: .6rem; background: var(--surface-2); border: 1px solid var(--line); }
</style>
