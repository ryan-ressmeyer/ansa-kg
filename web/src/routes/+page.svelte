<script>
  import { onMount, onDestroy } from 'svelte';
  import { goto } from '$app/navigation';
  import { page } from '$app/stores';
  import cytoscape from 'cytoscape';
  import { api } from '$lib/api.js';
  import {
    loadNodeStyles,
    compileCytoscapeStyle,
    DEFAULT_NODE_STYLE,
  } from '$lib/slots.js';

  let container;
  let cy;
  let nodeTypes = [];
  let transientTypes = new Set();
  let nodeCount = 0;
  let edgeCount = 0;

  let mode = 'browse';      // 'browse' | 'focus'
  let typeFilter = '';
  let cap = 500;
  let focusId = '';
  let focusError = null;
  let loading = false;

  let styleMap = loadNodeStyles();
  let typeColor = (t) => (styleMap[t]?.color ?? DEFAULT_NODE_STYLE.color);

  // Detail panel + selection
  let selectedNode = null;     // raw Node from API
  let selectedNeighbors = [];  // raw NeighborItem[] from API
  let selectedLoading = false;
  let detailOpen = false;

  // Right-click context menu
  let ctxOpen = false;
  let ctxX = 0;
  let ctxY = 0;
  let ctxNodeId = null;

  // Type visibility (legend toggles)
  let typeVisible = {};

  // Legend is always shown on desktop; on phones it collapses behind a
  // button so it doesn't cover the canvas.
  let legendOpen = false;

  // Init from URL params
  function readUrl(url) {
    const m = url.searchParams.get('mode');
    if (m === 'focus' || m === 'browse') mode = m;
    const t = url.searchParams.get('type');
    if (t != null) typeFilter = t;
    const c = parseInt(url.searchParams.get('cap') || '', 10);
    if (Number.isFinite(c) && c > 0) cap = c;
    const f = url.searchParams.get('focus');
    if (f) focusId = f;
  }

  function writeUrl() {
    const params = new URLSearchParams();
    if (mode !== 'browse') params.set('mode', mode);
    if (typeFilter) params.set('type', typeFilter);
    if (cap !== 500) params.set('cap', String(cap));
    if (mode === 'focus' && focusId) params.set('focus', focusId);
    const qs = params.toString();
    const next = qs ? `/?${qs}` : '/';
    if (next !== window.location.pathname + window.location.search) {
      goto(next, { keepFocus: true, noScroll: true, replaceState: true });
    }
  }

  function labelFor(node) {
    const style = styleMap[node.type] ?? DEFAULT_NODE_STYLE;
    const p = node.properties || {};
    if (style.labelProp && p[style.labelProp]) return String(p[style.labelProp]);
    return p.title || p.name || p.filename || node.type;
  }

  function shortLabel(s, n = 60) {
    if (!s) return '';
    return s.length > n ? s.slice(0, n - 1) + '…' : s;
  }

  function elementFromNode(n) {
    const style = styleMap[n.type] ?? DEFAULT_NODE_STYLE;
    return {
      data: {
        id: n.id,
        label: shortLabel(labelFor(n), 60),
        type: n.type,
        priority: style.labelPriority,
      },
    };
  }

  function elementFromEdge(e) {
    return {
      data: { id: e.id, source: e.source, target: e.target, label: e.type, type: e.type },
    };
  }

  async function refresh() {
    if (!container) return;
    loading = true;
    try {
      const types = await api.listTypes();
      transientTypes = new Set(types.transient_nodes ?? []);
      // Exclude transient types from the user-facing type dropdown.
      nodeTypes = types.nodes.filter((t) => !transientTypes.has(t));
      // Seed visibility for any new types as visible.
      for (const t of nodeTypes) if (!(t in typeVisible)) typeVisible[t] = true;
      typeVisible = typeVisible; // svelte reactivity

      let nodes = [];
      let edges = [];
      if (mode === 'focus' && focusId) {
        try {
          const center = await api.getNode(focusId);
          const ns = await api.neighbors(focusId);
          const visibleNs = ns.filter((p) => !transientTypes.has(p.node.type));
          nodes = [center, ...visibleNs.map((p) => p.node)];
          edges = visibleNs.map((p) => p.edge);
          focusError = null;
        } catch (e) {
          focusError = e.message;
          nodes = [];
          edges = [];
        }
      } else {
        const params = typeFilter
          ? { type: typeFilter, limit: cap, summary: true }
          : { limit: cap, summary: true };
        nodes = await api.listNodes(params);
        nodes = nodes.filter((n) => !transientTypes.has(n.type));
        edges = await api.listEdges({ limit: cap * 3 });
      }

      nodeCount = nodes.length;
      const nodeIds = new Set(nodes.map((n) => n.id));
      const keptEdges = edges.filter((e) => nodeIds.has(e.source) && nodeIds.has(e.target));
      edgeCount = keptEdges.length;

      if (cy) cy.destroy();
      cy = cytoscape({
        container,
        elements: [
          ...nodes.map(elementFromNode),
          ...keptEdges.map(elementFromEdge),
        ],
        style: compileCytoscapeStyle(styleMap),
        layout: { name: 'cose', animate: false, randomize: true },
        wheelSensitivity: 0.2,
      });

      cy.on('tap', 'node', onTapNode);
      cy.on('dblclick', 'node', onDblClickNode);
      cy.on('cxttap', 'node', onCxtNode);
      cy.on('tap', (evt) => {
        if (evt.target === cy) {
          // background tap clears selection + menus
          ctxOpen = false;
          cy.elements().unselect();
        }
      });
      cy.on('zoom', applyLabelVisibility);
      applyLabelVisibility();
      applyTypeVisibility();
    } finally {
      loading = false;
      writeUrl();
    }
  }

  function applyLabelVisibility() {
    if (!cy) return;
    const z = cy.zoom();
    let threshold;
    if (z < 0.6) threshold = 20;
    else if (z < 1.4) threshold = 5;
    else threshold = 0;
    cy.batch(() => {
      cy.nodes().forEach((n) => {
        const pri = n.data('priority') ?? DEFAULT_NODE_STYLE.labelPriority;
        n.toggleClass('show-label', pri >= threshold);
      });
    });
  }

  function applyTypeVisibility() {
    if (!cy) return;
    cy.batch(() => {
      cy.nodes().forEach((n) => {
        const vis = typeVisible[n.data('type')] !== false;
        n.toggleClass('hidden', !vis);
      });
    });
  }

  function toggleType(t) {
    typeVisible[t] = !(typeVisible[t] !== false);
    typeVisible = typeVisible;
    applyTypeVisibility();
  }

  async function loadDetail(id) {
    selectedLoading = true;
    try {
      const [n, ns] = await Promise.all([api.getNode(id), api.neighbors(id)]);
      selectedNode = n;
      selectedNeighbors = ns;
    } catch (e) {
      selectedNode = null;
      selectedNeighbors = [];
    } finally {
      selectedLoading = false;
    }
  }

  function onTapNode(evt) {
    ctxOpen = false;
    const id = evt.target.id();
    const orig = evt.originalEvent;
    if (orig?.ctrlKey || orig?.metaKey) {
      goto(`/nodes/${id}`);
      return;
    }
    detailOpen = true;
    loadDetail(id);
  }

  async function onDblClickNode(evt) {
    const id = evt.target.id();
    await expandNode(id);
  }

  function onCxtNode(evt) {
    evt.preventDefault?.();
    const id = evt.target.id();
    ctxNodeId = id;
    const pos = evt.renderedPosition || evt.position;
    // Cytoscape gives us rendered coords inside the container; the menu
    // is positioned in container-local space.
    // Clamp so the menu never opens past the canvas edge (matters on phones).
    const w = container?.clientWidth ?? Infinity;
    const h = container?.clientHeight ?? Infinity;
    ctxX = Math.max(0, Math.min(pos.x, w - 180));
    ctxY = Math.max(0, Math.min(pos.y, h - 200));
    ctxOpen = true;
  }

  async function expandNode(id) {
    if (!cy) return;
    try {
      const pairs = await api.neighbors(id);
      const existing = new Set(cy.nodes().map((n) => n.id()));
      const existingEdges = new Set(cy.edges().map((e) => e.id()));
      const newNodes = [];
      const newEdges = [];
      for (const p of pairs) {
        if (transientTypes.has(p.node.type)) continue;
        if (!existing.has(p.node.id)) newNodes.push(elementFromNode(p.node));
        if (!existingEdges.has(p.edge.id)) newEdges.push(elementFromEdge(p.edge));
      }
      if (!newNodes.length && !newEdges.length) return;

      const center = cy.getElementById(id);
      const cpos = center.position();
      const radius = 120;
      const added = cy.add([...newNodes, ...newEdges]);
      // Ring-place the newly added nodes around the expanded node so the
      // existing layout doesn't jump.
      const newCyNodes = added.nodes();
      const step = (2 * Math.PI) / Math.max(1, newCyNodes.length);
      newCyNodes.forEach((n, i) => {
        n.position({
          x: cpos.x + radius * Math.cos(i * step),
          y: cpos.y + radius * Math.sin(i * step),
        });
      });
      nodeCount = cy.nodes().length;
      edgeCount = cy.edges().length;
      applyLabelVisibility();
      applyTypeVisibility();
    } catch (e) {
      console.warn('expand failed', e);
    }
  }

  function hideSelected(id) {
    const n = cy?.getElementById(id);
    if (n) n.addClass('hidden');
    ctxOpen = false;
  }

  function pinSelected(id) {
    const n = cy?.getElementById(id);
    if (!n) return;
    if (n.hasClass('pinned')) {
      n.removeClass('pinned');
      n.grabify();
    } else {
      n.addClass('pinned');
      n.ungrabify();
    }
    ctxOpen = false;
  }

  function setAsFocus(id) {
    mode = 'focus';
    focusId = id;
    ctxOpen = false;
    detailOpen = false;
    refresh();
  }

  function clearFocus() {
    mode = 'browse';
    focusId = '';
    refresh();
  }

  function onModeChange() {
    if (mode === 'focus' && !focusId) {
      // need an id; do nothing until user supplies one or picks via context menu
      writeUrl();
      return;
    }
    refresh();
  }

  // Legend rows derived from current styleMap + node counts on canvas.
  $: legendRows = (() => {
    const counts = {};
    if (cy) {
      cy.nodes().forEach((n) => {
        const t = n.data('type');
        counts[t] = (counts[t] ?? 0) + 1;
      });
    }
    const types = new Set([...Object.keys(styleMap), ...Object.keys(counts)]);
    return [...types].filter((t) => !transientTypes.has(t)).sort().map((t) => ({
      type: t,
      style: styleMap[t] ?? DEFAULT_NODE_STYLE,
      count: counts[t] ?? 0,
      visible: typeVisible[t] !== false,
    }));
  })();

  onMount(() => {
    readUrl($page.url);
    refresh();
  });

  onDestroy(() => {
    if (cy) cy.destroy();
  });

  function clickOutsideCtx() {
    ctxOpen = false;
  }
</script>

<svelte:window on:click={clickOutsideCtx} on:contextmenu={(e) => {
  // Suppress default browser context menu inside the canvas; cytoscape
  // emits cxttap independently.
  if (container?.contains(e.target)) e.preventDefault();
}} />

<div class="page">
<h2>Graph</h2>

<div class="toolbar">
  <div class="seg" role="tablist">
    <button class:active={mode === 'browse'} on:click={() => { mode = 'browse'; refresh(); }}>Browse</button>
    <button class:active={mode === 'focus'}  on:click={() => { mode = 'focus'; onModeChange(); }}>Focus</button>
  </div>

  {#if mode === 'browse'}
    <label>
      Type:
      <select bind:value={typeFilter} on:change={refresh}>
        <option value="">all</option>
        {#each nodeTypes as t}<option value={t}>{t}</option>{/each}
      </select>
    </label>
    <label>
      Cap:
      <select bind:value={cap} on:change={refresh}>
        <option value={250}>250</option>
        <option value={500}>500</option>
        <option value={1000}>1000</option>
        <option value={2000}>2000</option>
      </select>
    </label>
  {:else}
    <label class="focus-input">
      Focus id:
      <input type="text" bind:value={focusId} placeholder="node uuid" />
      <button on:click={refresh} disabled={!focusId}>Load</button>
      {#if focusId}<button on:click={clearFocus}>Clear</button>{/if}
    </label>
  {/if}

  <span class="counts">
    {nodeCount} nodes · {edgeCount} edges
    {#if loading}· loading…{/if}
  </span>
  {#if focusError}<span class="err">{focusError}</span>{/if}
</div>

<div class="canvas-wrap">
  <div bind:this={container} class="canvas"></div>

  {#if ctxOpen}
    <ul class="ctx-menu" style="left: {ctxX}px; top: {ctxY}px;" on:click|stopPropagation>
      <li><a href={`/nodes/${ctxNodeId}`}>Open page</a></li>
      <li><button on:click={() => { expandNode(ctxNodeId); ctxOpen = false; }}>Expand neighbors</button></li>
      <li><button on:click={() => pinSelected(ctxNodeId)}>Pin / unpin</button></li>
      <li><button on:click={() => hideSelected(ctxNodeId)}>Hide</button></li>
      <li><button on:click={() => setAsFocus(ctxNodeId)}>Set as focus</button></li>
    </ul>
  {/if}

  {#if detailOpen}
    <aside class="detail-panel">
      <header>
        <strong>Details</strong>
        <button class="x" on:click={() => { detailOpen = false; selectedNode = null; }}>×</button>
      </header>
      {#if selectedLoading}
        <p class="muted">Loading…</p>
      {:else if selectedNode}
        <div class="type-row">
          <span class="swatch" style="background: {typeColor(selectedNode.type)}"></span>
          <span class="type">{selectedNode.type}</span>
        </div>
        <h3 class="title">{labelFor(selectedNode)}</h3>
        <p class="id"><code>{selectedNode.id}</code></p>
        <p>
          <a href={`/nodes/${selectedNode.id}`}>Open page →</a>
        </p>
        <h4>Properties</h4>
        <table class="props">
          {#each Object.entries(selectedNode.properties || {}) as [k, v]}
            <tr>
              <th>{k}</th>
              <td><code>{shortLabel(typeof v === 'string' ? v : JSON.stringify(v), 200)}</code></td>
            </tr>
          {/each}
        </table>
        <h4>Neighbors ({selectedNeighbors.length})</h4>
        <ul class="neighbors">
          {#each selectedNeighbors.slice(0, 30) as n}
            <li>
              <span class="swatch sm" style="background: {typeColor(n.node.type)}"></span>
              <a href={`/nodes/${n.node.id}`}>{labelFor(n.node)}</a>
              <span class="edge-label">— {n.edge.type}</span>
            </li>
          {/each}
          {#if selectedNeighbors.length > 30}
            <li class="muted">… {selectedNeighbors.length - 30} more</li>
          {/if}
        </ul>
      {:else}
        <p class="muted">Nothing selected.</p>
      {/if}
    </aside>
  {/if}

  <button
    type="button"
    class="legend-toggle"
    class:hidden={legendOpen}
    on:click={() => (legendOpen = true)}
  >Legend</button>
  <aside class="legend" class:open={legendOpen}>
    <header>
      <strong>Legend</strong>
      <button type="button" class="x" aria-label="Close legend" on:click={() => (legendOpen = false)}>×</button>
    </header>
    <ul>
      {#each legendRows as row}
        <li class:dim={!row.visible}>
          <button on:click={() => toggleType(row.type)} title="Toggle visibility">
            <span class="swatch" style="background: {row.style.color}"></span>
            <span class="type">{row.type}</span>
            <span class="count">{row.count}</span>
          </button>
        </li>
      {/each}
    </ul>
  </aside>
</div>
</div>

<style>
  .page { display: flex; flex-direction: column; height: 100%; min-height: 0; }
  .page > h2 { flex: none; }
  .page > .toolbar { flex: none; }
  .toolbar { display: flex; gap: 1rem; align-items: center; margin-bottom: 0.75rem; flex-wrap: wrap; }
  .counts { color: var(--muted); font-size: 0.85rem; }
  .err { color: var(--danger); font-size: 0.85rem; }
  .focus-input { display: flex; gap: 0.35rem; align-items: center; flex: 1 1 16rem; flex-wrap: wrap; }
  .focus-input input { flex: 1 1 10rem; padding: 0.2rem 0.4rem; }

  .canvas-wrap { position: relative; flex: 1; min-height: 16rem; }
  .canvas { position: absolute; inset: 0; border: 1px solid var(--line); border-radius: var(--radius); background: var(--surface); touch-action: none; }

  .detail-panel {
    position: absolute; top: 0.5rem; right: 0.5rem; width: 360px; max-height: calc(100% - 1rem);
    overflow: auto; background: var(--surface); border: 1px solid var(--border); border-radius: 6px;
    box-shadow: var(--shadow); padding: 0.75rem; z-index: 5;
  }
  .detail-panel header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.5rem; }
  .detail-panel .x { border: 0; background: transparent; font-size: 1.2rem; cursor: pointer; }
  .detail-panel .type-row { display: flex; align-items: center; gap: 0.4rem; margin-bottom: 0.25rem; }
  .detail-panel .type { font-size: 0.8rem; color: var(--ink-2); text-transform: uppercase; letter-spacing: 0.04em; }
  .detail-panel .title { margin: 0.25rem 0 0.25rem; font-size: 1rem; }
  .detail-panel .id { font-size: 0.75rem; color: var(--muted); margin: 0 0 0.5rem; }
  .detail-panel h4 { margin: 0.75rem 0 0.25rem; font-size: 0.8rem; text-transform: uppercase; color: var(--ink-2); }
  .props { width: 100%; border-collapse: collapse; font-size: 0.8rem; }
  .props th { text-align: left; vertical-align: top; padding: 0.15rem 0.4rem 0.15rem 0; color: var(--ink-2); font-weight: 500; }
  .props td { vertical-align: top; padding: 0.15rem 0; word-break: break-word; }
  .props code { font-size: 0.75rem; }
  .neighbors { list-style: none; padding: 0; margin: 0; font-size: 0.85rem; }
  .neighbors li { display: flex; gap: 0.4rem; align-items: center; padding: 0.1rem 0; }
  .edge-label { color: var(--muted); font-size: 0.75rem; }

  .swatch { display: inline-block; width: 12px; height: 12px; border-radius: 3px; }
  .swatch.sm { width: 8px; height: 8px; }

  .legend {
    position: absolute; bottom: 0.5rem; left: 0.5rem;
    background: var(--surface); border: 1px solid var(--border); border-radius: 6px; padding: 0.5rem;
    box-shadow: var(--shadow); z-index: 4; max-width: 260px;
  }
  .legend header { display: flex; justify-content: space-between; align-items: center; font-size: 0.75rem; color: var(--ink-2); text-transform: uppercase; margin-bottom: 0.25rem; }
  .legend header .x { display: none; border: 0; background: transparent; font-size: 1.1rem; line-height: 1; padding: 0 0.2rem; }
  .legend-toggle { display: none; position: absolute; bottom: 0.5rem; left: 0.5rem; z-index: 4; font-size: 0.8rem; box-shadow: var(--shadow); }
  .legend-toggle.hidden { display: none; }
  .legend ul { list-style: none; padding: 0; margin: 0; }
  .legend li button {
    width: 100%; display: flex; align-items: center; gap: 0.4rem;
    background: transparent; border: 0; padding: 0.15rem 0.25rem; cursor: pointer;
    font: inherit; text-align: left; border-radius: 3px;
  }
  .legend li button:hover { background: var(--surface-2); }
  .legend li.dim button { opacity: 0.4; }
  .legend .type { flex: 1; font-size: 0.8rem; }
  .legend .count { font-size: 0.75rem; color: var(--muted); }

  .ctx-menu {
    position: absolute; z-index: 10; min-width: 160px;
    background: var(--surface); border: 1px solid var(--border); border-radius: 6px;
    box-shadow: var(--shadow); padding: 0.25rem 0;
    list-style: none; margin: 0;
  }
  .ctx-menu li { padding: 0; }
  .ctx-menu li a, .ctx-menu li button {
    display: block; width: 100%; text-align: left;
    background: transparent; border: 0; padding: 0.35rem 0.75rem;
    font: inherit; color: var(--ink); text-decoration: none; cursor: pointer;
  }
  .ctx-menu li a:hover, .ctx-menu li button:hover { background: var(--surface-2); }

  .muted { color: var(--muted); font-size: 0.85rem; }

  @media (max-width: 767px) {
    .toolbar { gap: 0.5rem 0.75rem; }
    .counts { width: 100%; }
    /* detail becomes a bottom sheet */
    .detail-panel {
      top: auto; right: 0; left: 0; bottom: 0;
      width: auto; max-height: 55%;
      border-radius: var(--radius-lg) var(--radius-lg) 0 0;
      border-bottom: 0;
      box-shadow: var(--shadow-lg);
      padding-bottom: calc(0.75rem + env(safe-area-inset-bottom));
    }
    /* legend collapses behind a button */
    .legend { display: none; }
    .legend.open { display: block; max-width: calc(100% - 1rem); }
    .legend header .x { display: inline-block; }
    .legend-toggle { display: inline-block; }
    .legend-toggle.hidden { display: none; }
  }
</style>
