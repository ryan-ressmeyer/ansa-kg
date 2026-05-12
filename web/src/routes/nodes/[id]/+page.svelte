<script>
  import { page } from '$app/stores';
  import { api } from '$lib/api.js';
  import { loadSlot } from '$lib/slots.js';
  import NodeNotesPanel from '$lib/NodeNotesPanel.svelte';
  import NodeCollectionsPanel from '$lib/NodeCollectionsPanel.svelte';

  let node = null;
  let neighbors = [];
  let error = null;
  let SlotComponent = null;

  async function load(id) {
    try {
      [node, neighbors] = await Promise.all([api.getNode(id), api.neighbors(id)]);
      SlotComponent = node ? await loadSlot('detail', node.type) : null;
    } catch (e) {
      error = e.message;
    }
  }

  $: if ($page.params.id) load($page.params.id);
</script>

{#if error}
  <p class="err">{error}</p>
{:else if !node}
  <p>Loading...</p>
{:else if SlotComponent}
  <svelte:component this={SlotComponent} {node} {neighbors} />
{:else}
  <h2>{node.type}</h2>
  <p class="id"><code>{node.id}</code> · provenance: {node.provenance}</p>
  <h3>Properties</h3>
  <table>
    {#each Object.entries(node.properties || {}) as [k, v]}
      <tr><th>{k}</th><td><code>{JSON.stringify(v)}</code></td></tr>
    {/each}
  </table>
  <h3>Neighbors ({neighbors.length})</h3>
  <ul>
    {#each neighbors as item}
      <li>
        <span class="edge">{item.edge.type}</span> →
        <a href="/nodes/{item.node.id}">{item.node.type}: {item.node.properties?.title || item.node.properties?.name || item.node.id.slice(0, 8)}</a>
      </li>
    {/each}
  </ul>
{/if}

{#if node && node.type !== 'note'}
  <NodeNotesPanel nodeId={node.id} />
{/if}

{#if node && node.type !== 'collection'}
  <NodeCollectionsPanel nodeId={node.id} />
{/if}

<style>
  .id { color: #71717a; font-size: 0.85rem; }
  .err { color: #dc2626; }
  table { border-collapse: collapse; margin-bottom: 1rem; }
  th, td { padding: 0.3rem 0.6rem; border-bottom: 1px solid #e4e4e7; text-align: left; vertical-align: top; }
  th { background: #f4f4f5; font-weight: 500; min-width: 140px; }
  .edge { color: #71717a; font-size: 0.85rem; }
  ul { list-style: none; padding: 0; }
  li { padding: 0.25rem 0; }
</style>
