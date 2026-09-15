<script>
  // Generic "collections this node belongs to" panel. Mounted on every
  // non-collection node detail page. Fails soft when the collections
  // plugin isn't installed (api.listCollectionsFor returns []).
  import { onMount } from 'svelte';
  import { api } from '$lib/api.js';

  export let nodeId;

  let memberships = [];
  let loading = true;
  let error = null;

  let allCollections = [];
  let pickerQuery = '';
  let pickerLoading = false;
  let showPicker = false;
  let role = '';

  onMount(refresh);

  async function refresh() {
    loading = true;
    error = null;
    try {
      memberships = await api.listCollectionsFor(nodeId);
    } catch (e) {
      error = String(e.message || e);
    } finally {
      loading = false;
    }
  }

  async function openPicker() {
    showPicker = true;
    if (allCollections.length === 0) {
      pickerLoading = true;
      try {
        allCollections = await api.listCollections({});
      } catch (e) {
        error = String(e.message || e);
      } finally {
        pickerLoading = false;
      }
    }
  }

  $: filtered = pickerQuery
    ? allCollections.filter((c) => {
        const q = pickerQuery.toLowerCase();
        return (
          (c.properties?.name || '').toLowerCase().includes(q) ||
          (c.properties?.kind || '').toLowerCase().includes(q)
        );
      })
    : allCollections;

  $: existingIds = new Set(memberships.map((m) => m.id));

  async function add(coll) {
    try {
      await api.addCollectionMember(coll.id, {
        node_id: nodeId,
        role: role || undefined,
      });
      showPicker = false;
      role = '';
      pickerQuery = '';
      await refresh();
    } catch (e) {
      error = String(e.message || e);
    }
  }

  async function remove(coll) {
    if (!confirm(`Remove from "${coll.name}"?`)) return;
    try {
      await api.removeCollectionMember(coll.id, nodeId);
      await refresh();
    } catch (e) {
      error = String(e.message || e);
    }
  }
</script>

<section class="panel">
  <header>
    <h3>Collections ({memberships.length})</h3>
    {#if !showPicker}
      <button class="add" on:click={openPicker}>+ Add to collection</button>
    {/if}
  </header>

  {#if error}<p class="err">{error}</p>{/if}

  {#if showPicker}
    <div class="picker">
      <input type="search" placeholder="Filter by name or kind…" bind:value={pickerQuery} />
      <input type="text" placeholder="Role (optional)" bind:value={role} />
      {#if pickerLoading}
        <p class="muted">Loading…</p>
      {:else if filtered.length === 0}
        <p class="muted">No collections. <a href="/collections/new">Create one →</a></p>
      {:else}
        <ul class="options">
          {#each filtered as c}
            <li>
              <span class="name">{c.properties?.name}</span>
              {#if c.properties?.kind}<span class="kind">{c.properties.kind}</span>{/if}
              {#if existingIds.has(c.id)}
                <span class="muted">already a member</span>
              {:else}
                <button on:click={() => add(c)}>Add</button>
              {/if}
            </li>
          {/each}
        </ul>
      {/if}
      <button class="cancel" on:click={() => (showPicker = false)}>Cancel</button>
    </div>
  {/if}

  {#if loading}
    <p class="muted">Loading…</p>
  {:else if memberships.length === 0}
    <p class="muted">Not in any collection.</p>
  {:else}
    <ul class="members">
      {#each memberships as m}
        <li>
          <a href="/collections/{m.id}"><strong>{m.name || m.id.slice(0, 8)}</strong></a>
          {#if m.kind}<span class="kind">{m.kind}</span>{/if}
          {#if m.edge_properties?.role}<span class="role">role: {m.edge_properties.role}</span>{/if}
          <button class="rm" on:click={() => remove(m)}>×</button>
        </li>
      {/each}
    </ul>
  {/if}
</section>

<style>
  .panel { margin-top: 2rem; padding: 0.75rem 1rem; background: var(--surface-2); border: 1px solid var(--line); border-radius: 4px; }
  header { display: flex; justify-content: space-between; align-items: baseline; }
  h3 { margin: 0; font-size: 1rem; }
  .add, .cancel { font-size: 0.85rem; background: none; border: none; color: var(--ink); cursor: pointer; text-decoration: underline; padding: 0; }
  .picker { margin-top: 0.5rem; padding: 0.5rem; background: var(--surface); border: 1px solid var(--line); border-radius: 4px; }
  .picker input { display: block; width: 100%; padding: 0.3rem 0.5rem; margin-bottom: 0.4rem; border: 1px solid var(--border); border-radius: 4px; box-sizing: border-box; }
  .options { list-style: none; padding: 0; margin: 0.5rem 0; max-height: 12rem; overflow-y: auto; }
  .options li { display: flex; gap: 0.5rem; align-items: center; padding: 0.25rem 0; border-bottom: 1px solid var(--surface-2); }
  .options button { padding: 0.15rem 0.5rem; font-size: 0.8rem; cursor: pointer; }
  ul.members { list-style: none; padding: 0; margin: 0.5rem 0 0; }
  ul.members li { display: flex; gap: 0.5rem; align-items: center; padding: 0.4rem 0; border-bottom: 1px solid var(--line); font-size: 0.9rem; }
  ul.members li:last-child { border-bottom: none; }
  .name { font-weight: 500; }
  .kind { background: var(--line); padding: 0.05rem 0.4rem; border-radius: 3px; font-size: 0.75rem; }
  .role { color: var(--ink-2); font-size: 0.8rem; }
  .rm { margin-left: auto; background: none; border: none; color: var(--danger); cursor: pointer; font-size: 1rem; }
  .muted { color: var(--muted); font-size: 0.85rem; }
  .err { color: var(--danger); }
</style>
