<!-- Papers tab: tailored toolbar, sort bar, in-page table. -->
<script>
  import { onMount } from 'svelte';
  import { api } from '$lib/api.js';
  import { loadSlot } from '$lib/slots.js';
  import RowActions from '$lib/RowActions.svelte';

  const typeFilter = 'paper';

  let titleSearch = '';
  let authorSearch = '';
  let nodes = [];
  let allNodes = [];      // lean cache of every paper (heavy props stripped)
  let loaded = false;
  let reqSeq = 0;         // monotonic guard against out-of-order responses
  let selected = new Set();
  let busy = false;

  let FiltersComponent = null;
  let ActionsComponent = null;
  let filterState = {};

  let sortBy = 'added';
  let sortDir = 'desc';

  // Split on ';', trim, drop empties, lowercase.
  function parseAuthorTokens(s) {
    if (!s) return [];
    return s
      .split(';')
      .map((t) => t.trim().toLowerCase())
      .filter((t) => t.length > 0);
  }

  async function loadSlots() {
    FiltersComponent = await loadSlot('list-filters', typeFilter);
    ActionsComponent = await loadSlot('page-actions', typeFilter);
  }

  // Load every paper once, lean (server strips _raw/embedding/text). Both the
  // unfiltered view and the search path resolve against this cache, so the
  // table never fans out into a per-result getNode storm.
  async function loadAll() {
    allNodes = await api.listNodes({ type: typeFilter, summary: true });
    loaded = true;
  }

  async function refresh() {
    // Each call claims a sequence number; any awaited result that isn't the
    // latest is dropped, so a slow full-list load can't clobber a newer
    // filtered one.
    const seq = ++reqSeq;
    if (!loaded) await loadAll();
    if (seq !== reqSeq) return;

    const authors = parseAuthorTokens(authorSearch);
    const q = (titleSearch || '').trim();
    let list;
    if (q || authors.length > 0) {
      const hits = await api.search({
        type: typeFilter,
        q: q || '',
        authors: authors.length > 0 ? authors : undefined,
        limit: 200,
      });
      if (seq !== reqSeq) return;
      // Map FTS hits (ranked) onto cached lean nodes, preserving rank order.
      const byId = new Map(allNodes.map((n) => [n.id, n]));
      list = hits.map((h) => byId.get(h.node_id)).filter(Boolean);
    } else {
      list = allNodes;
    }

    let filtered = list;
    if (FiltersComponent && filterState && typeof filterState.predicate === 'function') {
      filtered = filtered.filter(filterState.predicate);
    }
    nodes = filtered;
    const visible = new Set(nodes.map((n) => n.id));
    const pruned = new Set([...selected].filter((id) => visible.has(id)));
    if (pruned.size !== selected.size) selected = pruned;
  }

  // Client-side sort: empty/missing values sort last in both directions.
  function sortKey(n) {
    const p = n.properties || {};
    if (sortBy === 'added') {
      const t = n.created_at;
      return t ? Date.parse(t) : null;
    }
    if (sortBy === 'year') {
      const y = p.year;
      return typeof y === 'number' ? y : (y ? parseInt(y, 10) : null);
    }
    if (sortBy === 'title') return p.title || '';
    if (sortBy === 'citekey') return p.citekey || '';
    return '';
  }

  function isEmpty(v) {
    return v == null || v === '' || (typeof v === 'number' && Number.isNaN(v));
  }

  $: sortedNodes = (() => {
    const arr = [...nodes];
    const dir = sortDir === 'asc' ? 1 : -1;
    arr.sort((a, b) => {
      const ka = sortKey(a);
      const kb = sortKey(b);
      const ea = isEmpty(ka);
      const eb = isEmpty(kb);
      if (ea && eb) return 0;
      if (ea) return 1;  // empties last regardless of direction
      if (eb) return -1;
      if (ka < kb) return -1 * dir;
      if (ka > kb) return 1 * dir;
      return 0;
    });
    return arr;
  })();

  function toggleSelected(id) {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id); else next.add(id);
    selected = next;
  }

  function toggleAll(e) {
    if (e.target.checked) {
      selected = new Set(sortedNodes.map((n) => n.id));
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
    loaded = false;  // drop the cache so refresh() re-fetches without deleted rows
    await refresh();
  }

  async function deleteSelected() {
    const ids = [...selected];
    if (!ids.length) return;
    if (!confirm(`Delete ${ids.length} paper(s)? This cannot be undone.`)) return;
    await deleteNodes(ids);
  }

  function rowActions(n) {
    return [
      {
        label: 'Delete',
        danger: true,
        run: async () => {
          if (!confirm(`Delete paper ${n.id.slice(0, 8)}? This cannot be undone.`)) return;
          await deleteNodes([n.id]);
        },
      },
    ];
  }

  function flipDir() {
    sortDir = sortDir === 'asc' ? 'desc' : 'asc';
  }

  $: if (filterState) refresh();
  $: allSelected = sortedNodes.length > 0 && sortedNodes.every((n) => selected.has(n.id));

  onMount(async () => {
    await loadSlots();
    await refresh();
  });
</script>

<h2>Papers</h2>

<div class="toolbar">
  <input
    class="grow"
    placeholder="search title / abstract..."
    bind:value={titleSearch}
    on:input={refresh}
  />
  <input
    class="grow"
    placeholder="authors (semicolon-separated)..."
    bind:value={authorSearch}
    on:input={refresh}
  />
  {#if ActionsComponent}
    <span class="page-actions"><svelte:component this={ActionsComponent} /></span>
  {/if}
</div>

<div class="sortbar">
  <span class="sortbar-label">Sort by:</span>
  <div class="seg">
    <button
      type="button"
      class:active={sortBy === 'added'}
      on:click={() => (sortBy = 'added')}
    >Added</button>
    <button
      type="button"
      class:active={sortBy === 'year'}
      on:click={() => (sortBy = 'year')}
    >Year</button>
    <button
      type="button"
      class:active={sortBy === 'title'}
      on:click={() => (sortBy = 'title')}
    >Title</button>
    <button
      type="button"
      class:active={sortBy === 'citekey'}
      on:click={() => (sortBy = 'citekey')}
    >Citekey</button>
  </div>
  <button
    type="button"
    class="dir"
    on:click={flipDir}
    title={sortDir === 'asc' ? 'Ascending' : 'Descending'}
  >{sortDir === 'asc' ? '↑' : '↓'}</button>
  <span class="count">{sortedNodes.length} paper{sortedNodes.length === 1 ? '' : 's'}</span>
</div>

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

<table>
  <thead>
    <tr>
      <th class="select-col">
        <input type="checkbox" checked={allSelected} on:change={toggleAll} />
      </th>
      <th>citekey</th>
      <th>year</th>
      <th>title</th>
      <th>doi</th>
      <th>pdf</th>
      <th class="actions-col"></th>
    </tr>
  </thead>
  <tbody>
    {#each sortedNodes as n (n.id)}
      {@const p = n.properties || {}}
      <tr>
        <td class="select-col">
          <input
            type="checkbox"
            checked={selected.has(n.id)}
            on:change={() => toggleSelected(n.id)}
          />
        </td>
        <td><code>{p.citekey || ''}</code></td>
        <td>{p.year ?? ''}</td>
        <td><a href="/nodes/{n.id}">{p.title || n.id.slice(0, 8)}</a></td>
        <td>
          {#if p.doi}
            <a href="https://doi.org/{p.doi}" target="_blank" rel="noopener noreferrer">
              <code>{p.doi}</code>
            </a>
          {/if}
        </td>
        <td>{p.pdf ? '✓' : ''}</td>
        <td class="actions-col"><RowActions actions={rowActions(n)} /></td>
      </tr>
    {/each}
  </tbody>
</table>

<style>
  .toolbar {
    display: flex; gap: 0.75rem; margin-bottom: 0.75rem; align-items: center;
    flex-wrap: wrap;
  }
  .toolbar input.grow { flex: 1 1 220px; min-width: 180px; padding: 0.3rem 0.5rem; }
  .page-actions { margin-left: auto; }
  .sortbar {
    display: flex; gap: 0.6rem; align-items: center;
    margin-bottom: 0.75rem; font-size: 0.9rem;
  }
  .sortbar-label { color: #52525b; }
  .seg { display: inline-flex; border: 1px solid #d4d4d8; border-radius: 4px; overflow: hidden; }
  .seg button {
    padding: 0.2rem 0.6rem; border: none; background: white; cursor: pointer;
    font-size: 0.85rem; border-right: 1px solid #d4d4d8;
  }
  .seg button:last-child { border-right: none; }
  .seg button.active { background: #2563eb; color: white; }
  .dir {
    padding: 0.2rem 0.55rem; border: 1px solid #d4d4d8; background: white;
    border-radius: 4px; cursor: pointer; font-size: 1rem; line-height: 1;
  }
  .count { color: #71717a; margin-left: auto; font-size: 0.85rem; }
  .plugin-filters {
    margin-bottom: 1rem; padding: 0.5rem 0.75rem;
    background: #f9fafb; border: 1px solid #e4e4e7; border-radius: 4px;
  }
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
  table { width: 100%; border-collapse: collapse; }
  th, td {
    text-align: left; padding: 0.4rem 0.6rem;
    border-bottom: 1px solid #e4e4e7; font-size: 0.9rem;
  }
  th { background: #f4f4f5; }
  code { font-size: 0.85rem; }
  .select-col { width: 1.5rem; }
  .actions-col { width: 2rem; text-align: right; }
</style>
