<script>
  import { onMount } from 'svelte';
  import { api } from '$lib/api.js';

  export let node;

  $: props = node?.properties ?? {};

  let detail = null;
  let members = [];
  let loading = true;
  let error = null;

  // Inline-edit state for metadata
  let editing = false;
  let name = '';
  let description = '';
  let status = '';
  let kind = '';
  let saving = false;

  // Add-member state
  let addNodeId = '';
  let addRole = '';
  let addRelevance = '';
  let addNotes = '';
  let adding = false;

  onMount(() => load());

  async function load() {
    loading = true;
    error = null;
    try {
      detail = await api.getCollection(node.id);
      members = await api.listCollectionMembers(node.id);
      name = detail.properties?.name ?? '';
      description = detail.properties?.description ?? '';
      status = detail.properties?.status ?? '';
      kind = detail.properties?.kind ?? '';
    } catch (e) {
      error = String(e.message || e);
    } finally {
      loading = false;
    }
  }

  $: byType = members.reduce((acc, m) => {
    (acc[m.type] = acc[m.type] || []).push(m);
    return acc;
  }, {});

  async function save() {
    if (saving) return;
    saving = true;
    error = null;
    try {
      await api.updateCollection(node.id, {
        name: name.trim(),
        description,
        status,
        kind,
      });
      editing = false;
      await load();
    } catch (e) {
      error = String(e.message || e);
    } finally {
      saving = false;
    }
  }

  function startEdit() {
    name = detail.properties?.name ?? '';
    description = detail.properties?.description ?? '';
    status = detail.properties?.status ?? '';
    kind = detail.properties?.kind ?? '';
    editing = true;
  }

  async function addMember() {
    if (!addNodeId.trim() || adding) return;
    adding = true;
    error = null;
    try {
      await api.addCollectionMember(node.id, {
        node_id: addNodeId.trim(),
        role: addRole || undefined,
        relevance: addRelevance === '' ? undefined : Number(addRelevance),
        notes: addNotes || undefined,
      });
      addNodeId = '';
      addRole = '';
      addRelevance = '';
      addNotes = '';
      await load();
    } catch (e) {
      error = String(e.message || e);
    } finally {
      adding = false;
    }
  }

  async function removeMember(m) {
    if (!confirm(`Remove ${m.type} from this collection?`)) return;
    try {
      await api.removeCollectionMember(node.id, m.id);
      await load();
    } catch (e) {
      error = String(e.message || e);
    }
  }

  async function removeCollection() {
    if (!confirm('Delete this collection? Memberships will be removed too.')) return;
    try {
      await api.deleteCollection(node.id);
      window.location.href = '/collections';
    } catch (e) {
      error = String(e.message || e);
    }
  }

  function memberLabel(m) {
    const props = m.properties ?? {};
    return props.title || props.name || props.citekey || m.id.slice(0, 8);
  }
</script>

{#if error}<p class="err">{error}</p>{/if}

{#if loading || !detail}
  <p>Loading…</p>
{:else}
  <header>
    {#if editing}
      <input class="name-edit" type="text" bind:value={name} />
    {:else}
      <h2>{props.name || node.id.slice(0, 8)}</h2>
    {/if}
    <div class="meta">
      {#if props.kind}<span class="chip">{props.kind}</span>{/if}
      {#if props.status}<span class="status">{props.status}</span>{/if}
      <span class="id"><code>{node.id}</code></span>
    </div>
  </header>

  {#if editing}
    <div class="edit-grid">
      <label>Kind <input type="text" bind:value={kind} placeholder="project | theme | reading-list" /></label>
      <label>Status <input type="text" bind:value={status} placeholder="active | archived" /></label>
      <label class="full">Description <textarea bind:value={description}></textarea></label>
    </div>
    <div class="actions">
      <button on:click={save} disabled={saving}>{saving ? 'Saving…' : 'Save'}</button>
      <button on:click={() => (editing = false)}>Cancel</button>
    </div>
  {:else}
    {#if props.description}
      <p class="description">{props.description}</p>
    {/if}
    <div class="actions">
      <button on:click={startEdit}>Edit</button>
      <button class="danger" on:click={removeCollection}>Delete collection</button>
      <a class="back" href="/collections">← All collections</a>
    </div>
  {/if}

  <h3>Members ({members.length})</h3>

  <details class="add" open={members.length === 0}>
    <summary>+ Add member</summary>
    <div class="add-grid">
      <label>Node id <input type="text" bind:value={addNodeId} placeholder="uuid" /></label>
      <label>Role <input type="text" bind:value={addRole} placeholder="primary, supporting…" /></label>
      <label>Relevance <input type="number" step="0.01" bind:value={addRelevance} /></label>
      <label class="full">Notes <input type="text" bind:value={addNotes} /></label>
    </div>
    <button on:click={addMember} disabled={!addNodeId.trim() || adding}>{adding ? 'Adding…' : 'Add'}</button>
  </details>

  {#if members.length === 0}
    <p class="muted">No members yet. Add nodes by id above, or use the "Add to collection" panel on any node page.</p>
  {:else}
    {#each Object.entries(byType) as [type, rows]}
      <section class="type-group">
        <h4>{type} ({rows.length})</h4>
        <ul>
          {#each rows as m}
            <li>
              <a href="/nodes/{m.id}">{memberLabel(m)}</a>
              {#if m.edge_properties?.role}<span class="role">role: {m.edge_properties.role}</span>{/if}
              {#if m.edge_properties?.relevance != null}<span class="rel">relevance: {m.edge_properties.relevance}</span>{/if}
              {#if m.edge_properties?.notes}<span class="notes">"{m.edge_properties.notes}"</span>{/if}
              <button class="rm" on:click={() => removeMember(m)}>×</button>
            </li>
          {/each}
        </ul>
      </section>
    {/each}
  {/if}
{/if}

<style>
  header { display: flex; justify-content: space-between; align-items: baseline; gap: 1rem; flex-wrap: wrap; }
  h2 { margin: 0; }
  .name-edit { font-size: 1.5rem; padding: 0.2rem 0.4rem; border: 1px solid #d4d4d8; border-radius: 4px; }
  .meta { font-size: 0.85rem; color: #71717a; display: flex; gap: 0.5rem; align-items: center; flex-wrap: wrap; }
  .chip { background: #e4e4e7; padding: 0.05rem 0.4rem; border-radius: 3px; font-size: 0.75rem; }
  .status { color: #52525b; }
  .id code { font-size: 0.75rem; }
  .description { color: #27272a; margin: 0.75rem 0; white-space: pre-wrap; }
  .edit-grid, .add-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 0.5rem 1rem; margin: 0.75rem 0; }
  .edit-grid label.full, .add-grid label.full { grid-column: 1 / -1; }
  label { display: block; font-size: 0.85rem; color: #52525b; }
  label input, label textarea { display: block; width: 100%; padding: 0.3rem 0.5rem; border: 1px solid #d4d4d8; border-radius: 4px; margin-top: 0.2rem; box-sizing: border-box; }
  textarea { min-height: 5rem; font-family: ui-monospace, monospace; }
  .actions { display: flex; gap: 0.5rem; align-items: center; margin: 0.75rem 0 1.5rem; }
  button { padding: 0.35rem 0.75rem; border: 1px solid #d4d4d8; background: #fff; border-radius: 4px; cursor: pointer; }
  button:disabled { opacity: 0.5; cursor: not-allowed; }
  button.danger { color: #dc2626; border-color: #fecaca; }
  .back { margin-left: auto; font-size: 0.85rem; color: #52525b; text-decoration: none; }
  details.add { margin: 0.75rem 0; padding: 0.5rem 0.75rem; background: #fafafa; border: 1px solid #e4e4e7; border-radius: 4px; }
  details.add summary { cursor: pointer; font-size: 0.9rem; }
  h3 { margin: 1.5rem 0 0.5rem; }
  h4 { margin: 0.75rem 0 0.25rem; font-size: 0.9rem; text-transform: uppercase; color: #71717a; letter-spacing: 0.05em; }
  .type-group ul { list-style: none; padding: 0; margin: 0; }
  .type-group li { display: flex; gap: 0.5rem; align-items: center; padding: 0.35rem 0; border-bottom: 1px solid #e4e4e7; font-size: 0.9rem; flex-wrap: wrap; }
  .role, .rel { color: #52525b; font-size: 0.8rem; }
  .notes { color: #27272a; font-style: italic; font-size: 0.85rem; }
  .rm { margin-left: auto; background: none; border: none; color: #dc2626; cursor: pointer; font-size: 1rem; }
  .muted { color: #71717a; }
  .err { color: #dc2626; }
</style>
