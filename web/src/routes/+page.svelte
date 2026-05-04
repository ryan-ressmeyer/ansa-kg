<script>
  import { onMount } from 'svelte';
  import cytoscape from 'cytoscape';
  import { api } from '$lib/api.js';

  let container;
  let cy;
  let typeFilter = '';
  let nodeTypes = [];
  let nodeCount = 0;
  let edgeCount = 0;

  async function refresh() {
    if (!container) return;
    const [nodes, edges, types] = await Promise.all([
      api.listNodes(typeFilter ? { type: typeFilter, limit: 200 } : { limit: 200 }),
      api.listEdges({ limit: 500 }),
      api.listTypes(),
    ]);
    nodeTypes = types.nodes;
    nodeCount = nodes.length;
    edgeCount = edges.length;

    if (cy) cy.destroy();
    cy = cytoscape({
      container,
      elements: [
        ...nodes.map((n) => ({
          data: { id: n.id, label: n.properties?.title || n.properties?.name || n.type, type: n.type },
        })),
        ...edges
          .filter((e) => nodes.find((n) => n.id === e.source) && nodes.find((n) => n.id === e.target))
          .map((e) => ({ data: { id: e.id, source: e.source, target: e.target, label: e.type } })),
      ],
      style: [
        { selector: 'node', style: {
          'background-color': '#3b82f6',
          'label': 'data(label)',
          'font-size': 10,
          'color': '#18181b',
          'text-valign': 'bottom',
          'text-margin-y': 4,
          'width': 18, 'height': 18,
        }},
        { selector: 'edge', style: {
          'line-color': '#a1a1aa',
          'target-arrow-color': '#a1a1aa',
          'target-arrow-shape': 'triangle',
          'curve-style': 'bezier',
          'width': 1,
          'label': 'data(label)',
          'font-size': 8,
          'color': '#71717a',
        }},
      ],
      layout: { name: 'cose', animate: false },
    });
  }

  onMount(refresh);
</script>

<h2>Graph</h2>
<div class="toolbar">
  <label>
    Type filter:
    <select bind:value={typeFilter} on:change={refresh}>
      <option value="">all</option>
      {#each nodeTypes as t}<option value={t}>{t}</option>{/each}
    </select>
  </label>
  <span class="counts">{nodeCount} nodes · {edgeCount} edges</span>
</div>
<div bind:this={container} class="canvas"></div>

<style>
  .toolbar { display: flex; gap: 1rem; align-items: center; margin-bottom: 0.75rem; }
  .counts { color: #71717a; font-size: 0.85rem; }
  .canvas { height: calc(100vh - 7rem); border: 1px solid #e4e4e7; border-radius: 4px; background: #fff; }
</style>
