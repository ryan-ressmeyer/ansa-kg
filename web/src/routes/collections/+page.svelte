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
  <table>
    <thead>
      <tr><th>name</th><th>kind</th><th>status</th><th>members</th><th>updated</th></tr>
    </thead>
    <tbody>
      {#each collections as c}
        <tr>
          <td><a href="/collections/{c.id}">{c.properties?.name ?? c.id.slice(0, 8)}</a></td>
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
  .btn { background: #18181b; color: #fafafa; padding: 0.35rem 0.75rem; border-radius: 4px; text-decoration: none; font-size: 0.9rem; }
  .controls { display: flex; gap: 0.75rem; margin: 1rem 0; }
  input { padding: 0.3rem 0.5rem; border: 1px solid #d4d4d8; border-radius: 4px; }
  table { width: 100%; border-collapse: collapse; }
  th, td { text-align: left; padding: 0.4rem 0.6rem; border-bottom: 1px solid #e4e4e7; font-size: 0.9rem; vertical-align: top; }
  th { background: #f4f4f5; }
  .chip { background: #e4e4e7; padding: 0.05rem 0.4rem; border-radius: 3px; font-size: 0.75rem; }
  .err { color: #dc2626; }
  .muted { color: #71717a; }
</style>
