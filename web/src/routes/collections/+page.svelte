<script>
  import { onMount } from 'svelte';
  import { api } from '$lib/api.js';

  let collections = [];
  let kindFilter = '';
  let statusFilter = '';
  let loading = true;
  let error = null;

  onMount(refresh);

  async function refresh() {
    loading = true;
    error = null;
    try {
      collections = await api.listCollections({
        kind: kindFilter || undefined,
        status: statusFilter || undefined,
      });
    } catch (e) {
      error = String(e.message || e);
    } finally {
      loading = false;
    }
  }
</script>

<header>
  <h2>Collections</h2>
  <a class="btn" href="/collections/new">+ New collection</a>
</header>

<div class="controls">
  <input type="text" placeholder="Kind (e.g. project, theme)" bind:value={kindFilter} on:change={refresh} />
  <input type="text" placeholder="Status (e.g. active, archived)" bind:value={statusFilter} on:change={refresh} />
</div>

{#if error}<p class="err">{error}</p>{/if}

{#if loading}
  <p>Loading…</p>
{:else if collections.length === 0}
  <p class="muted">No collections.</p>
{:else}
  <table class="rows">
    <thead>
      <tr><th>name</th><th>kind</th><th>status</th><th>members</th><th>updated</th></tr>
    </thead>
    <tbody>
      {#each collections as c}
        <tr>
          <td class="primary">
            <a href="/collections/{c.id}">{c.properties?.name ?? c.id.slice(0, 8)}</a>
            <div class="sub">
              {#if c.properties?.kind}<span class="chip">{c.properties.kind}</span>{/if}
              {#if c.properties?.status}<span>{c.properties.status}</span>{/if}
              <span>{c.member_count ?? 0} member{(c.member_count ?? 0) === 1 ? '' : 's'}</span>
            </div>
          </td>
          <td>{#if c.properties?.kind}<span class="chip">{c.properties.kind}</span>{/if}</td>
          <td>{c.properties?.status ?? ''}</td>
          <td>{c.member_count ?? 0}</td>
          <td>{c.updated_at ? new Date(c.updated_at).toLocaleString() : ''}</td>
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
  .chip { background: var(--line); padding: 0.05rem 0.4rem; border-radius: 3px; font-size: 0.75rem; }
  .err { color: var(--danger); }
  .muted { color: var(--muted); }
</style>
