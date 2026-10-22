<script>
  import { onMount, onDestroy, tick } from 'svelte';
  import { goto, afterNavigate } from '$app/navigation';
  import { page } from '$app/stores';
  import Graph from 'graphology';
  import Sigma from 'sigma';
  import { sigmaPrimitives, sigmaStyles, createLabelOverlay } from '$lib/sigma-view.js';
  import { api } from '$lib/api.js';
  import { graphPreview, connectionGroups, readableLabel } from '$lib/graph-preview.js';
  import { loadGraph, reconcileGraph, snapshotGraph, visibleCounts, startGraphLayout,
    restoreGraphState, saveGraphState, searchGraphNodes, revealGraphNode, applyGraphVisibility,
    enterGraphFocus, leaveGraphFocus, showOnlyType, showAllTypes, emphasizeNeighborhood,
    scrollActiveResult, selectionViewport, centerGraphNode, fitGraph as fitVisibleGraph, addGraphNeighbors } from '$lib/graph-view.js';
  import { loadNodeStyles, DEFAULT_NODE_STYLE, graphColors, graphShape } from '$lib/slots.js';

  let container;
  let detailPanel;
  let cameraRequest = 0;
  let graph;
  let sigma;
  let overlay;
  let selectedEdge = '';
  let hoveredId = '';
  let highlightedEdges = new Set();
  let initialRatio = 1;
  let nodeTypes = [];
  let transientTypes = new Set();
  let nodeCount = 0;
  let edgeCount = 0;
  let visibleNodeCount = 0;
  let visibleEdgeCount = 0;
  let graphError = null;
  let generation = 0;
  let detailGeneration = 0;
  let graphKey = '';
  let laidOutKey = '';
  let layoutRun = null;
  let settledView = null;
  let cameraTimer = null;
  let arranging = false;
  let graphNodes = [];
  let searchQuery = '';
  let searchOpen = false;
  let activeResult = 0;
  let selectedId = '';
  let pendingCenterId = '';
  $: searchMatches = searchGraphNodes(graphNodes, searchQuery);

  let mode = 'browse';      // 'browse' | 'focus'
  let focusId = '';
  let browseCamera = null;
  let legacyType = '';
  let loading = false;

  let styleMap = loadNodeStyles();
  let typeColor = (t) => (styleMap[t]?.color ?? DEFAULT_NODE_STYLE.color);

  // Detail panel + selection
  let selectedNode = null;     // raw Node from API
  let selectedNeighbors = [];  // raw NeighborItem[] from API
  let selectedLoading = false;
  let detailOpen = false;
  let rawOpen = false;
  let visibleConnectionCount = 30;
  $: preview = selectedNode ? graphPreview(selectedNode, selectedNeighbors) : null;
  $: connections = selectedNode ? connectionGroups(selectedNeighbors, selectedNode.id, visibleConnectionCount, selectedNode.type) : null;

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
    focusId = url.searchParams.get('focus') ?? '';
    mode = url.searchParams.get('mode') === 'focus' && focusId ? 'focus' : 'browse';
    legacyType = url.searchParams.get('type') ?? '';
  }

  function writeUrl() {
    const params = new URLSearchParams();
    if (mode !== 'browse') params.set('mode', mode);
    if (mode === 'focus' && focusId) params.set('focus', focusId);
    const qs = params.toString();
    const next = qs ? `/?${qs}` : '/';
    if (next !== window.location.pathname + window.location.search) {
      goto(next, { keepFocus: true, noScroll: true, replaceState: true });
    }
  }

  function labelFor(node) {
    const style = styleMap[node.type] ?? DEFAULT_NODE_STYLE;
    return readableLabel(node, style.labelProp);
  }

  function shortLabel(s, n = 60) {
    if (!s) return '';
    return s.length > n ? s.slice(0, n - 1) + '…' : s;
  }

  function elementFromNode(n) {
    const style = styleMap[n.type] ?? DEFAULT_NODE_STYLE;
    return { type: n.type, label: shortLabel(labelFor(n), 60), priority: style.labelPriority,
      color: style.color, size: Math.min(14, Math.max(7, style.size)) / 2, shape: graphShape(style.shape) };
  }

  function elementFromEdge(e) {
    const colors = graphColors();
    return { label: e.type, type: e.type, color: colors.edge, selectColor: colors.select,
      loopRadius: e.source === e.target ? 8 : undefined };
  }

  function updateCounts() {
    if (!graph) return;
    nodeCount = graph.order;
    edgeCount = graph.size;
    const counts = visibleCounts(graph);
    visibleNodeCount = counts.nodes;
    visibleEdgeCount = counts.edges;
    graph = graph; // Graphology mutates in place; refresh the reactive legend counts.
  }

  function fitGraph() { if (graph?.order) fitVisibleGraph(graph, sigma); }
  function zoomToSelection() {
    if (selectedId && graph?.hasNode(selectedId)) centerOnNode(selectedId, true, .8);
  }
  function saveSettledView() {
    if (!graph || !sigma || !graphKey) return;
    settledView = snapshotGraph(graph, sigma);
    if (browseCamera?.camera) settledView.camera = browseCamera.camera;
    try { saveGraphState(sessionStorage, graphKey, settledView); } catch { /* storage unavailable */ }
  }

  function queueCameraSave() {
    if (!settledView || arranging || mode === 'focus') return;
    clearTimeout(cameraTimer);
    cameraTimer = setTimeout(() => {
      cameraTimer = null;
      if (!settledView || arranging || !sigma || mode === 'focus') return;
      settledView.camera = sigma.getCamera().getState();
      try { saveGraphState(sessionStorage, graphKey, settledView); } catch { /* storage unavailable */ }
    }, 250);
  }

  function stopLayout() {
    if (layoutRun) layoutRun.stop();
    layoutRun = null;
    arranging = false;
    clearTimeout(cameraTimer);
    cameraTimer = null;
  }

  function relayout(randomize = true) {
    if (!graph?.order || !sigma) return;
    stopLayout();
    const request = generation;
    const key = graphKey;
    laidOutKey = '';
    settledView = null;
    arranging = true;
    const running = startGraphLayout(graph, sigma, (fitted, error) => {
      if (request !== generation || graphKey !== key) return;
      layoutRun = null;
      arranging = false;
      if (error) { graphError = error; return; }
      laidOutKey = key;
      if (mode === 'focus' && browseCamera && !browseCamera.camera) {
        const current = sigma.getCamera().getState();
        browseCamera.camera = fitVisibleGraph(graph, sigma, graph.filterNodes((id, a) =>
          browseCamera.visibility[a.type] !== false && !a.hiddenManual)) ?? current;
        sigma.getCamera().setState(current);
      }
      applyLabelVisibility();
      const node = pendingCenterId === selectedId && graph.hasNode(pendingCenterId) ? pendingCenterId : '';
      pendingCenterId = '';
      if (node) {
        centerOnNode(node, true).then(() => {
          if (request === generation && graphKey === key) saveSettledView();
        });
      } else saveSettledView();
    }, randomize);
    layoutRun = arranging ? running : null;
  }

  async function refresh() {
    if (!container) return;
    const request = ++generation;
    cameraRequest++;
    stopLayout();
    const key = 'browse:';
    loading = true;
    pendingCenterId = '';
    graphNodes = [];
    searchOpen = false;
    graphError = null;
    try {
      const result = await loadGraph(api);
      if (request !== generation) return;
      transientTypes = result.transient;
      nodeTypes = result.types;
      graphNodes = result.nodes;
      activeResult = 0;
      for (const t of nodeTypes) if (!(t in typeVisible)) typeVisible[t] = true;
      if (legacyType && nodeTypes.includes(legacyType)) showOnlyType(typeVisible, nodeTypes, legacyType);
      legacyType = '';
      typeVisible = typeVisible;
      let restored = { view: null, complete: false };
      if (!graphKey) {
        try { restored = restoreGraphState(sessionStorage, key, result.nodes); }
        catch { /* storage unavailable */ }
      }
      const changed = !graph || graph.order !== result.nodes.length || graph.size !== result.edges.length ||
        result.nodes.some((n) => !graph.hasNode(n.id)) || result.edges.some((e) => !graph.hasEdge(e.id));
      if (!graph) graph = new Graph.MultiDirectedGraph();
      reconcileGraph(graph, result.nodes, result.edges, elementFromNode, elementFromEdge, restored.view);
      if (!sigma) {
        sigma = new Sigma(graph, container, { primitives: sigmaPrimitives(), styles: sigmaStyles(),
          settings: { itemSizesReference: 'screen', zoomToSizeRatioFunction: () => 1,
            autoRescale: false, zoomingRatio: 1.08, hideEdgesOnMove: false, hideLabelsOnMove: false, renderLabels: false,
            minEdgeThickness: 0, enableEdgeEvents: true, edgePickingPadding: 3, nodePickingPadding: 3,
            enableNodeDrag: true, getDraggedNodes: (id) => graph.getNodeAttribute(id, 'pinned') ? [] : [id] } });
        initialRatio = sigma.getCamera().getState().ratio;
        overlay = createLabelOverlay(container, sigma, graph,
          () => ({ selected: selectedId, hovered: hoveredId, edge: selectedEdge }), graphColors());
        sigma.on('clickNode', onTapNode);
        sigma.on('clickEdge', ({ edge }) => {
          ctxOpen = false; clearSelected(); detailOpen = false; selectedNode = null;
          selectedEdge = edge; highlightGraph('', edge);
        });
        sigma.on('enterNode', ({ node }) => { hoveredId = node; highlightGraph(node); });
        sigma.on('leaveNode', () => { hoveredId = ''; highlightGraph(selectedId, selectedEdge); });
        sigma.on('doubleClickNode', onDblClickNode);
        sigma.on('rightClickNode', onCxtNode);
        sigma.on('clickStage', () => { ctxOpen = false; clearSelected(); });
        sigma.on('nodeDragStart', ({ node }) => graph.setNodeAttribute(node, 'dragging', true));
        sigma.on('nodeDragEnd', ({ node }) => {
          graph.setNodeAttribute(node, 'dragging', false);
          if (!arranging && laidOutKey === graphKey) saveSettledView();
        });
        sigma.getCamera().on('updated', () => { queueCameraSave(); });
      }
      if (restored.view?.camera) sigma.getCamera().setState(restored.view.camera);
      graphKey = key;
      if (mode === 'focus' && graph.hasNode(focusId)) {
        selectedId = focusId;
        browseCamera = { visibility: { ...typeVisible }, camera: restored.view?.camera ?? null };
        pendingCenterId = focusId;
      } else if (mode === 'focus') {
        mode = 'browse'; focusId = '';
      } else if (selectedId && !graph.hasNode(selectedId)) selectedId = '';
      highlightGraph(selectedId);
      applyTypeVisibility();
      if (restored.complete) {
        laidOutKey = key;
        if (!restored.view.camera) {
          const camera = fitVisibleGraph(graph, sigma, graph.filterNodes((id, a) =>
            typeVisible[a.type] !== false && !a.hiddenManual));
          if (browseCamera) browseCamera.camera = camera;
        }
        if (mode === 'focus') { pendingCenterId = ''; centerOnNode(focusId, true); }
        saveSettledView();
      } else if (changed || laidOutKey !== key) relayout(!restored.view);
    } catch (e) {
      if (request === generation) {
        graphError = e.message;
      }
    } finally {
      if (request === generation) { loading = false; writeUrl(); }
    }
  }

  function applyLabelVisibility() { overlay?.draw(); }

  function highlightGraph(id = '', edge = '') {
    if (!graph || !sigma) return;
    const next = id && graph.hasNode(id) ? new Set(graph.edges(id)) : new Set(edge ? [edge] : []);
    for (const old of highlightedEdges) if (!next.has(old) && graph.hasEdge(old)) sigma.setEdgeState(old, { isHighlighted: false });
    for (const active of next) if (!highlightedEdges.has(active)) sigma.setEdgeState(active, { isHighlighted: true });
    highlightedEdges = next;
    emphasizeNeighborhood(graph, id, edge);
    applyLabelVisibility();
  }

  function applyTypeVisibility() {
    if (!graph) return;
    applyGraphVisibility(graph, typeVisible, mode === 'focus' ? focusId : '');
    applyLabelVisibility(); updateCounts();
  }

  function toggleType(t) {
    typeVisible[t] = typeVisible[t] === false;
    typeVisible = typeVisible;
    applyTypeVisibility();
  }

  function onlyType(t) {
    showOnlyType(typeVisible, nodeTypes, t);
    typeVisible = typeVisible;
    applyTypeVisibility();
  }

  function allTypes() {
    showAllTypes(typeVisible, nodeTypes);
    typeVisible = typeVisible;
    applyTypeVisibility();
  }

  async function loadDetail(id) {
    const request = ++detailGeneration;
    selectedLoading = true;
    try {
      const [n, ns] = await Promise.all([api.getNode(id), api.neighbors(id)]);
      if (request !== detailGeneration) return;
      selectedNode = n;
      selectedNeighbors = ns;
    } catch (e) {
      if (request !== detailGeneration) return;
      selectedNode = null;
      selectedNeighbors = [];
    } finally {
      if (request === detailGeneration) selectedLoading = false;
    }
  }

  function clearSelected() {
    cameraRequest++;
    detailGeneration++;
    selectedLoading = false;
    selectedId = ''; selectedEdge = ''; pendingCenterId = '';
    highlightGraph(hoveredId);
  }

  async function centerOnNode(id, immediate = false, targetRatio) {
    const request = ++cameraRequest;
    await tick(); // detail sheet geometry is available after it mounts
    if (request !== cameraRequest || !sigma || !graph?.hasNode(id) || selectedId !== id) return;
    const target = selectionViewport(container, detailOpen ? detailPanel : null);
    const camera = sigma.getCamera();
    const before = camera.getState();
    centerGraphNode(sigma, id, target, targetRatio ?? Math.min(before.ratio, initialRatio / 1.1));
    const after = camera.getState();
    if (!immediate && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      camera.setState(before);
      camera.animate(after, { duration: 180 });
    }
  }

  async function selectGraphNode(id, center = false) {
    const request = ++cameraRequest;
    if (!graph?.hasNode(id)) return;
    selectedId = id; selectedEdge = ''; pendingCenterId = '';
    rawOpen = false; visibleConnectionCount = 30;
    highlightGraph(id);
    detailOpen = true;
    await loadDetail(id);
    if (center && request === cameraRequest && selectedId === id && detailOpen) {
      if (arranging) pendingCenterId = id;
      else centerOnNode(id);
    }
  }

  function revealAndSelect(id) {
    if (!graph?.hasNode(id)) return;
    if (mode === 'focus' && focusId !== id && !graph.areNeighbors(focusId, id)) clearFocus();
    if (!revealGraphNode(graph, id, typeVisible)) return;
    typeVisible = typeVisible;
    applyTypeVisibility();
    selectGraphNode(id, true);
  }

  function chooseSearchResult(n) {
    revealAndSelect(n.id);
    searchOpen = false;
    searchQuery = '';
  }

  async function onSearchKeydown(event) {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      if (searchOpen && searchQuery.trim()) {
        searchOpen = false;
        searchQuery = '';
      } else {
        searchOpen = false;
        clearSelected();
      }
    } else if (searchOpen && searchMatches.length && (event.key === 'ArrowDown' || event.key === 'ArrowUp')) {
      event.preventDefault();
      activeResult = (activeResult + (event.key === 'ArrowDown' ? 1 : -1) + Math.min(searchMatches.length, 12)) % Math.min(searchMatches.length, 12);
      const index = activeResult;
      await tick();
      if (searchOpen && index === activeResult) {
        scrollActiveResult(document.querySelector('.search-results'), document.getElementById(`graph-result-${index}`));
      }
    } else if (searchOpen && event.key === 'Enter' && searchMatches.length) {
      event.preventDefault();
      chooseSearchResult(searchMatches[activeResult] ?? searchMatches[0]);
    }
  }

  function onGraphKeydown(event) {
    if (event.key !== 'Escape' || event.defaultPrevented) return;
    if (searchOpen) searchOpen = false;
    else if (ctxOpen) ctxOpen = false;
    else clearSelected();
  }

  function onTapNode({ node, event }) {
    ctxOpen = false;
    if (event?.original?.ctrlKey || event?.original?.metaKey) { goto(`/nodes/${node}`); return; }
    selectGraphNode(node, true);
  }

  async function onDblClickNode({ node }) { await expandNode(node); }

  function onCxtNode({ node, event }) {
    event.preventSigmaDefault();
    ctxNodeId = node;
    const pos = event;
    const w = container?.clientWidth ?? Infinity, h = container?.clientHeight ?? Infinity;
    ctxX = Math.max(0, Math.min(pos.x, w - 180));
    ctxY = Math.max(0, Math.min(pos.y, h - 200));
    ctxOpen = true;
  }

  async function expandNode(id) {
    if (!graph?.hasNode(id)) return;
    try {
      const request = generation, pairs = await api.neighbors(id);
      if (request !== generation || !graph.hasNode(id)) return;
      const { nodes: newNodes, edges: newEdges } = addGraphNeighbors(graph, id, pairs, transientTypes, elementFromNode, elementFromEdge);
      if (!newNodes.length && !newEdges.length) return;
      graphNodes = [...new Map([...graphNodes, ...newNodes].map((n) => [n.id, n])).values()];
      nodeTypes = [...new Set([...nodeTypes, ...newNodes.map((n) => n.type)])];
      highlightGraph(selectedId); applyTypeVisibility();
      if (!arranging) saveSettledView();
    } catch (e) { console.warn('expand failed', e); }
  }

  function hideSelected(id) {
    if (graph?.hasNode(id)) graph.setNodeAttribute(id, 'hiddenManual', true);
    if (selectedId === id) clearSelected();
    applyTypeVisibility(); ctxOpen = false;
  }

  function pinSelected(id) {
    if (!graph?.hasNode(id)) return;
    graph.setNodeAttribute(id, 'pinned', !graph.getNodeAttribute(id, 'pinned'));
    applyLabelVisibility(); ctxOpen = false;
  }

  function setAsFocus(id) {
    if (!graph?.hasNode(id)) return;
    cameraRequest++; detailGeneration++;
    browseCamera = enterGraphFocus(graph, sigma, id, typeVisible, browseCamera);
    mode = 'focus'; focusId = id; selectedId = id; selectedEdge = '';
    highlightGraph(id); ctxOpen = false; detailOpen = false;
    updateCounts(); writeUrl();
    if (arranging) pendingCenterId = id;
    else centerOnNode(id, true);
  }

  function clearFocus() {
    if (mode !== 'focus') return;
    clearSelected(); mode = 'browse'; focusId = '';
    leaveGraphFocus(graph, sigma, typeVisible, browseCamera);
    applyLabelVisibility(); browseCamera = null;
    typeVisible = typeVisible; updateCounts(); writeUrl();
    if (!arranging) saveSettledView();
  }

  // Legend rows derived from current styleMap + node counts on canvas.
  $: legendRows = (() => {
    const counts = {};
    if (graph) {
      graph.forEachNode((id, n) => { counts[n.type] = (counts[n.type] ?? 0) + 1; });
    }
    const types = new Set([...Object.keys(styleMap), ...Object.keys(counts)]);
    return [...types].filter((t) => !transientTypes.has(t)).sort().map((t) => ({
      type: t,
      style: styleMap[t] ?? DEFAULT_NODE_STYLE,
      count: counts[t] ?? 0,
      visible: typeVisible[t] !== false,
    }));
  })();

  afterNavigate(({ to }) => {
    if (!container || !to?.url || to.url.pathname !== '/') return;
    const nextId = to.url.searchParams.get('focus');
    const nextMode = to.url.searchParams.get('mode') === 'focus' && nextId ? 'focus' : 'browse';
    if (nextMode === 'focus' && (mode !== 'focus' || focusId !== nextId)) setAsFocus(nextId);
    else if (nextMode === 'browse' && mode === 'focus') clearFocus();
    const type = to.url.searchParams.get('type');
    if (type && nodeTypes.includes(type)) { onlyType(type); writeUrl(); }
  });

  onMount(() => {
    readUrl($page.url);
    refresh();
  });

  onDestroy(() => {
    cameraRequest++;
    generation++;
    detailGeneration++;
    if (sigma) {
      if (!arranging && laidOutKey === graphKey) saveSettledView();
      stopLayout(); overlay?.destroy(); sigma.kill();
    }
  });

  function clickOutsideCtx(event) {
    ctxOpen = false;
    if (!event.target.closest?.('.search-box')) searchOpen = false;
  }
</script>

<svelte:window on:click={clickOutsideCtx} on:keydown={onGraphKeydown} on:contextmenu={(e) => {
  // Sigma emits rightClickNode independently.
  if (container?.contains(e.target)) e.preventDefault();
}} />

<div class="page">
<h2>Graph</h2>

<div class="toolbar">
  <div class="seg" role="tablist">
    <button class:active={mode === 'browse'} on:click={() => { if (mode === 'focus') clearFocus(); }}>Browse</button>
    <button class:active={mode === 'focus'} disabled={!selectedId} on:click={() => setAsFocus(selectedId)}>Focus selection</button>
  </div>

  {#if mode === 'focus'}<button on:click={clearFocus}>Clear focus</button>{/if}
  <div class="search-box">
    <label for="graph-search" class="visually-hidden">Search loaded graph</label>
    <input id="graph-search" type="search" bind:value={searchQuery}
      role="combobox" aria-autocomplete="list"
      aria-controls={searchOpen && searchMatches.length ? 'graph-results' : undefined}
      aria-expanded={searchOpen && !!searchQuery.trim()}
      aria-activedescendant={searchOpen && searchMatches.length ? `graph-result-${activeResult}` : undefined}
      autocomplete="off" placeholder="Search graph…"
      on:focus={() => (searchOpen = true)}
      on:input={() => { searchOpen = true; activeResult = 0; }}
      on:keydown={onSearchKeydown} />
    {#if searchOpen && searchQuery.trim()}
      <div class="search-results">
        <small>{searchMatches.length} matches in loaded graph{searchMatches.length > 12 ? ' · first 12 shown' : ''}</small>
        {#if searchMatches.length}
          <ul id="graph-results" role="listbox" aria-label="Loaded graph matches">
            {#each searchMatches.slice(0, 12) as n, i (n.id)}
              <li role="presentation"><button type="button" role="option" id={`graph-result-${i}`}
                aria-selected={i === activeResult} class:active={i === activeResult}
                on:click={() => chooseSearchResult(n)}>
                {labelFor(n)} <span class="muted">{n.properties?.citekey || n.type}</span>
              </button></li>
            {/each}
          </ul>
        {:else}<p class="muted">No matches in loaded graph.</p>{/if}
      </div>
    {/if}
  </div>

  <button on:click={fitGraph} disabled={!nodeCount}>Fit graph</button>
  <button on:click={zoomToSelection} disabled={!nodeCount}>Zoom to selection</button>
  <button on:click={() => relayout()} disabled={!nodeCount}>Re-layout</button>
  <span class="counts">
    {visibleNodeCount} / {nodeCount} nodes · {visibleEdgeCount} / {edgeCount} edges (visible / loaded)
  </span>
  {#if loading}<span role="status" class="counts">Loading graph…</span>{/if}
  {#if graphError}<span class="err">{graphError}</span>{/if}
  {#if selectedEdge && graph?.hasEdge(selectedEdge)}
    <span class="edge-selection" role="status">
      {shortLabel(graph.getNodeAttribute(graph.source(selectedEdge), 'label'), 40)} →
      {shortLabel(graph.getNodeAttribute(graph.target(selectedEdge), 'label'), 40)} ·
      {graph.getEdgeAttribute(selectedEdge, 'type')}
    </span>
  {/if}
  {#if arranging && !loading}
    <div class="progress-line" role="progressbar" aria-label="Arranging graph"></div>
    <span class="visually-hidden" role="status">Arranging graph…</span>
  {/if}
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
    <aside bind:this={detailPanel} class="detail-panel">
      <header>
        <strong>Details</strong>
        <button type="button" class="x" aria-label="Close preview" on:click={() => { detailOpen = false; selectedNode = null; }}>×</button>
      </header>
      {#if selectedLoading}
        <p class="muted">Loading…</p>
      {:else if selectedNode}
        <div class="type-row">
          <span class="swatch" style="background: {typeColor(selectedNode.type)}"></span>
          <span class="type">{selectedNode.type}</span>
        </div>
        <h3 class="title">{preview.title}</h3>
        {#if preview.authors.length || preview.year || preview.venue}
          <p class="preview-meta">
            {[preview.authors.join(', '), preview.year, preview.venue].filter(Boolean).join(' · ')}
          </p>
        {/if}
        {#if preview.description}<p class="preview-description">{preview.description}</p>{/if}
        <div class="preview-actions">
          <a href={`/nodes/${selectedNode.id}`}>{selectedNode.type === 'paper' ? 'Open paper' : 'Open page'} →</a>
          {#if preview.pdfUrl}<a href={preview.pdfUrl} target="_blank" rel="noopener">Open PDF</a>{/if}
          <button type="button" class="linkbtn" on:click={() => setAsFocus(selectedNode.id)}>Focus</button>
        </div>
        <details bind:open={rawOpen} class="raw-details">
          <summary>UUID and properties</summary>
          {#if rawOpen}
            <p class="id"><code>{selectedNode.id}</code></p>
            <table class="props">
              {#each Object.entries(selectedNode.properties || {}) as [k, v]}
                <tr><th>{k}</th><td><code>{shortLabel(typeof v === 'string' ? v : JSON.stringify(v), 200)}</code></td></tr>
              {/each}
            </table>
          {/if}
        </details>
        <h4>Connections ({connections.total})</h4>
        {#each connections.groups as group}
          {#if group.entries.length}
            <h5>{group.label} ({group.count}{group.edges !== group.count ? ` neighbors, ${group.edges} edges` : ''})</h5>
            <ul class="neighbors">
              {#each group.entries as entry (entry.node.id)}
                <li>
                  <span class="swatch sm" style="background: {typeColor(entry.node.type)}"></span>
                  {#if graph?.hasNode(entry.node.id)}
                    <button type="button" class="linkbtn" on:click={() => revealAndSelect(entry.node.id)}>{labelFor(entry.node)}</button>
                    <a class="open-neighbor" href={`/nodes/${entry.node.id}`} aria-label={`Open page for ${labelFor(entry.node)}`}>Open page</a>
                  {:else}
                    <span>{labelFor(entry.node)}</span>
                    <a href={`/nodes/${entry.node.id}`}>Open page</a>
                  {/if}
                  {#if entry.edges > 1}<small class="edge-label">{entry.edges} edges</small>{/if}
                </li>
              {/each}
            </ul>
          {/if}
        {/each}
        {#if connections.remaining}
          <button type="button" class="linkbtn" on:click={() => (visibleConnectionCount += 30)}>Show 30 more ({connections.remaining} remaining)</button>
        {/if}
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
      <button type="button" class="show-all" on:click={allTypes}>Show all types</button>
      <button type="button" class="x" aria-label="Close legend" on:click={() => (legendOpen = false)}>×</button>
    </header>
    <ul>
      {#each legendRows as row}
        <li class:dim={!row.visible}>
          <button on:click={() => toggleType(row.type)} aria-label={`Toggle ${row.type} visibility`} aria-pressed={row.visible}>
            <span class="swatch" style="background: {row.style.color}"></span>
            <span class="type">{row.type}</span>
            <span class="count">{row.count}</span>
          </button>
          <button class="only" on:click={() => onlyType(row.type)} aria-label={`Show only ${row.type}`}>Only</button>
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
  .toolbar { position: relative; z-index: 8; display: flex; gap: 1rem; align-items: center; margin-bottom: 0.75rem; flex-wrap: wrap; }
  .counts { color: var(--muted); font-size: 0.85rem; }
  .err { color: var(--danger); font-size: 0.85rem; }
  .search-box { position: relative; flex: 1 1 15rem; max-width: 24rem; }
  .search-box input { width: 100%; box-sizing: border-box; padding: 0.35rem 0.6rem; line-height: 1.3; }
  .search-results {
    position: absolute; top: 100%; left: 0; right: 0; z-index: 12;
    max-height: 18rem; overflow: auto; padding: 0.4rem;
    background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
    box-shadow: var(--shadow);
  }
  .search-results ul { list-style: none; margin: 0; padding: 0; }
  .search-results li button { display: block; width: 100%; text-align: left; padding: 0.35rem; }
  .search-results li button.active { background: var(--surface-2); }
  .search-results .muted { margin-left: 0.35rem; }
  .search-results p { margin: 0.35rem 0; }
  .progress-line {
    position: absolute; bottom: -0.45rem; left: 0; right: 0; height: 3px;
    overflow: hidden; background: var(--surface-2);
  }
  .progress-line::after {
    content: ''; display: block; width: 35%; height: 100%; background: var(--accent);
    animation: graph-progress 1.1s linear infinite;
  }
  @keyframes graph-progress {
    from { transform: translateX(-100%); }
    to { transform: translateX(300%); }
  }
  .visually-hidden { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
  @media (prefers-reduced-motion: reduce) {
    .progress-line::after { animation: none; width: 100%; opacity: 0.7; }
  }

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
  .detail-panel .id { font-size: 0.75rem; color: var(--muted); margin: 0.5rem 0; overflow-wrap: anywhere; }
  .preview-meta { color: var(--ink-2); font-size: 0.85rem; overflow-wrap: anywhere; }
  .preview-description { font-size: 0.9rem; line-height: 1.5; overflow-wrap: anywhere; }
  .preview-actions { display: flex; flex-wrap: wrap; gap: 0.35rem 0.85rem; align-items: center; margin: 0.75rem 0; }
  .raw-details { font-size: 0.8rem; color: var(--ink-2); }
  .detail-panel h5 { margin: 0.6rem 0 0.2rem; font-size: 0.8rem; color: var(--ink-2); }
  .detail-panel h4 { margin: 0.75rem 0 0.25rem; font-size: 0.8rem; text-transform: uppercase; color: var(--ink-2); }
  .props { width: 100%; border-collapse: collapse; font-size: 0.8rem; }
  .props th { text-align: left; vertical-align: top; padding: 0.15rem 0.4rem 0.15rem 0; color: var(--ink-2); font-weight: 500; }
  .props td { vertical-align: top; padding: 0.15rem 0; word-break: break-word; }
  .props code { font-size: 0.75rem; }
  .neighbors { list-style: none; padding: 0; margin: 0; font-size: 0.85rem; }
  .neighbors li { display: flex; gap: 0.4rem; align-items: center; padding: 0.1rem 0; min-width: 0; overflow-wrap: anywhere; }
  .neighbors li .linkbtn { text-align: left; overflow-wrap: anywhere; }
  .open-neighbor { margin-left: auto; flex: none; font-size: 0.75rem; }
  .edge-label { color: var(--muted); font-size: 0.75rem; }

  .swatch { display: inline-block; width: 12px; height: 12px; border-radius: 3px; }
  .swatch.sm { width: 8px; height: 8px; }

  .legend {
    position: absolute; bottom: 0.5rem; left: 0.5rem;
    background: var(--surface); border: 1px solid var(--border); border-radius: 6px; padding: 0.5rem;
    box-shadow: var(--shadow); z-index: 4; max-width: 260px;
  }
  .legend header { display: flex; gap: 0.5rem; align-items: center; font-size: 0.75rem; color: var(--ink-2); text-transform: uppercase; margin-bottom: 0.25rem; }
  .legend header strong { margin-right: auto; }
  .legend header .show-all { font-size: 0.7rem; padding: 0.1rem 0.3rem; text-transform: none; }
  .legend header .x { display: none; border: 0; background: transparent; font-size: 1.1rem; line-height: 1; padding: 0 0.2rem; }
  .legend-toggle { display: none; position: absolute; bottom: 0.5rem; left: 0.5rem; z-index: 4; font-size: 0.8rem; box-shadow: var(--shadow); }
  .legend-toggle.hidden { display: none; }
  .legend ul { list-style: none; padding: 0; margin: 0; }
  .legend li { display: flex; align-items: center; }
  .legend li button {
    display: flex; align-items: center; gap: 0.4rem;
    background: transparent; border: 0; padding: 0.15rem 0.25rem; cursor: pointer;
    font: inherit; text-align: left; border-radius: 3px;
  }
  .legend li button:hover { background: var(--surface-2); }
  .legend li button:first-child { flex: 1; min-width: 0; }
  .legend li button.only { font-size: 0.7rem; color: var(--ink-2); }
  .legend li.dim button:first-child { opacity: 0.4; }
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
    .search-box { max-width: none; width: 100%; }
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
