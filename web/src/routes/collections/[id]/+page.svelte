<script>
  import { page } from '$app/stores';
  import { api } from '$lib/api.js';
  import { loadSlot } from '$lib/slots.js';
  import NodeNotesPanel from '$lib/NodeNotesPanel.svelte';

  let node = null;
  let neighbors = [];
  let error = null;
  let DetailComponent = null;

  async function load(id) {
    error = null;
    try {
      [node, neighbors] = await Promise.all([
        api.getNode(id),
        api.neighbors(id),
      ]);
      DetailComponent = node ? await loadSlot('detail', node.type) : null;
    } catch (e) {
      error = String(e.message || e);
    }
  }

  $: if ($page.params.id) load($page.params.id);
</script>

{#if error}
  <p class="err">{error}</p>
{:else if !node}
  <p>Loading…</p>
{:else if DetailComponent}
  <svelte:component this={DetailComponent} {node} {neighbors} />
{:else}
  <p>No detail renderer for type {node.type}.</p>
{/if}

{#if node}
  <NodeNotesPanel nodeId={node.id} />
{/if}

<style>
  .err { color: var(--danger); }
</style>
