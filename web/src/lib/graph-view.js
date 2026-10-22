// Layout/cache coordinates are Y-down; Sigma's graph coordinates are Y-up.
export const toSigma = ({ x, y }) => ({ x, y: -y });
export const fromSigma = ({ x, y }) => ({ x, y: -y });

export function selectionViewport(canvas, panel) {
  const r = canvas.getBoundingClientRect();
  let visible = r;
  if (panel) {
    const p = panel.getBoundingClientRect();
    if (p.left < r.right && p.right > r.left && p.top < r.bottom && p.bottom > r.top) {
      const regions = [
        { left: r.left, right: Math.min(r.right, p.left), top: r.top, bottom: r.bottom },
        { left: Math.max(r.left, p.right), right: r.right, top: r.top, bottom: r.bottom },
        { left: r.left, right: r.right, top: r.top, bottom: Math.min(r.bottom, p.top) },
        { left: r.left, right: r.right, top: Math.max(r.top, p.bottom), bottom: r.bottom },
      ];
      const area = (v) => Math.max(0, v.right - v.left) * Math.max(0, v.bottom - v.top);
      visible = regions.reduce((a, b) => area(b) > area(a) ? b : a);
      if (!area(visible)) visible = r;
    }
  }
  return { x: (visible.left + visible.right) / 2 - r.left, y: (visible.top + visible.bottom) / 2 - r.top };
}

export function centerGraphNode(sigma, id, target, ratio) {
  const graph = sigma.getGraph();
  if (!graph.hasNode(id)) return;
  const camera = sigma.getCamera();
  if (ratio) camera.setState({ ratio });
  const node = graph.getNodeAttributes(id);
  const here = sigma.graphToViewport(node);
  const from = sigma.viewportToFramedGraph(here), to = sigma.viewportToFramedGraph(target);
  const state = camera.getState();
  camera.setState({ x: state.x + from.x - to.x, y: state.y + from.y - to.y });
}

export function fitGraph(graph, sigma, ids = graph.filterNodes((id, a) => !a.hidden), padding = 40) {
  if (!ids.length) return;
  const points = ids.map((id) => sigma.graphToFramedGraph(graph.getNodeAttributes(id)));
  const xs = points.map((p) => p.x), ys = points.map((p) => p.y);
  const x = (Math.min(...xs) + Math.max(...xs)) / 2, y = (Math.min(...ys) + Math.max(...ys)) / 2;
  const { width, height } = sigma.getDimensions();
  const cameraState = { ...sigma.getCamera().getState(), x, y, ratio: 1 };
  const projected = points.map((p) => sigma.framedGraphToViewport(p, { cameraState }));
  const ratio = Math.max(.001, ...projected.map((p) => Math.max(
    Math.abs(p.x - width / 2) / Math.max(1, width / 2 - padding),
    Math.abs(p.y - height / 2) / Math.max(1, height / 2 - padding))));
  sigma.getCamera().setState({ x, y, ratio });
  return sigma.getCamera().getState();
}

export function scrollActiveResult(box, option) {
  if (!box || !option) return;
  const bounds = box.getBoundingClientRect(), active = option.getBoundingClientRect();
  if (active.bottom > bounds.bottom) box.scrollTop += active.bottom - bounds.bottom;
  else if (active.top < bounds.top) box.scrollTop += active.top - bounds.top;
}

export function searchGraphNodes(nodes, query) {
  const needle = query.trim().toLocaleLowerCase();
  if (!needle) return [];
  return nodes.filter((n) => ['title', 'name', 'citekey', 'filename'].some((key) =>
    String(n.properties?.[key] ?? '').toLocaleLowerCase().includes(needle)));
}

export function applyGraphVisibility(graph, typeVisible, focusId = '') {
  const focused = focusId && graph.hasNode(focusId) ? new Set([focusId, ...graph.neighbors(focusId)]) : null;
  graph.updateEachNodeAttributes((id, a) => ({ ...a, hidden: !!((focused && !focused.has(id)) || typeVisible[a.type] === false || a.hiddenManual) }), { attributes: ['hidden'] });
  graph.updateEachEdgeAttributes((id, a, source, target, sa, ta) => ({ ...a, hidden: !!(sa.hidden || ta.hidden) }), { attributes: ['hidden'] });
}

export function showOnlyType(typeVisible, types, type) { for (const t of types) typeVisible[t] = t === type; }
export function showAllTypes(typeVisible, types) { for (const t of types) typeVisible[t] = true; }

export function enterGraphFocus(graph, sigma, id, typeVisible, browseCamera) {
  const camera = browseCamera ?? { camera: sigma.getCamera().getState(), visibility: { ...typeVisible } };
  applyGraphVisibility(graph, typeVisible, id);
  return camera;
}

export function leaveGraphFocus(graph, sigma, typeVisible, browseCamera) {
  if (browseCamera?.visibility) Object.assign(typeVisible, browseCamera.visibility);
  applyGraphVisibility(graph, typeVisible);
  if (browseCamera?.camera) sigma.getCamera().setState(browseCamera.camera);
}

export function revealGraphNode(graph, id, typeVisible) {
  if (!graph.hasNode(id)) return false;
  typeVisible[graph.getNodeAttribute(id, 'type')] = true;
  graph.setNodeAttribute(id, 'hiddenManual', false);
  applyGraphVisibility(graph, typeVisible);
  return true;
}

export function emphasizeNeighborhood(graph, id, edgeId = '') {
  const near = id && graph.hasNode(id) ? new Set([id, ...graph.neighbors(id)]) : null;
  const edges = near ? new Set(graph.edges(id)) : new Set(edgeId ? [edgeId] : []);
  graph.updateEachNodeAttributes((key, a) => ({ ...a, dim: !!(near && !near.has(key)), highlighted: key === id }), { attributes: ['dim', 'highlighted'] });
  graph.updateEachEdgeAttributes((key, a) => ({ ...a, dim: !!(near && !edges.has(key)), highlighted: edges.has(key) }), { attributes: ['dim', 'highlighted'] });
}

export function startGraphLayout(graph, sigma, onDone, randomize = true,
  makeWorker = () => new Worker(new URL('./graph-layout.worker.js', import.meta.url), { type: 'module' })) {
  const camera = sigma.getCamera().getState();
  const nodes = graph.mapNodes((id, a) => ({ id, ...fromSigma(a) }));
  const edges = graph.mapEdges((id, a, source, target) => ({ source, target }));
  const worker = makeWorker();
  const moved = new Set();
  const initial = new Map(nodes.map(({ id, x, y }) => [id, { x, y: -y }]));
  const mark = ({ key, attributes }) => {
    const p = initial.get(key);
    if (p && (attributes.x !== p.x || attributes.y !== p.y)) moved.add(key);
  };
  graph.on('nodeAttributesUpdated', mark);
  let active = true;
  const stop = () => { active = false; graph.off('nodeAttributesUpdated', mark); worker.terminate(); };
  worker.onmessage = ({ data }) => {
    if (!active) return;
    stop();
    if (data.error) { onDone(false, data.error); return; }
    for (const [id, p] of Object.entries(data.positions)) {
      if (!graph.hasNode(id) || moved.has(id) || graph.getNodeAttribute(id, 'pinned') || graph.getNodeAttribute(id, 'dragging')) continue;
      graph.mergeNodeAttributes(id, toSigma(p));
    }
    const now = sigma.getCamera().getState();
    const fitted = !moved.size && now.x === camera.x && now.y === camera.y && now.ratio === camera.ratio;
    if (fitted) fitGraph(graph, sigma);
    onDone(fitted);
  };
  worker.onerror = (event) => { if (!active) return; stop(); onDone(false, event.message || 'Graph layout failed'); };
  worker.postMessage({ nodes, edges, randomize });
  return { stop };
}

export function restoreGraphState(storage, key, nodes) {
  const empty = { view: null, complete: false };
  try {
    const saved = JSON.parse(storage.getItem('ansa.graph.view'));
    if (saved?.key !== key || !saved.view?.positions || typeof saved.view.positions !== 'object' || Array.isArray(saved.view.positions)) return empty;
    const positions = {};
    for (const node of nodes) {
      if (!Object.hasOwn(saved.view.positions, node.id)) continue;
      const pos = saved.view.positions[node.id];
      if (!Number.isFinite(pos?.x) || !Number.isFinite(pos?.y)) return empty;
      Object.defineProperty(positions, node.id, { value: { x: pos.x, y: pos.y }, enumerable: true });
    }
    // Old Cytoscape camera is in pixel-pan coordinates, not Sigma framed space.
    const c = saved.version === 2 ? saved.view.camera : null;
    const camera = c && [c.x, c.y, c.ratio].every(Number.isFinite) && c.ratio > 0 ? c : null;
    return { view: { positions, camera }, complete: Object.keys(positions).length === nodes.length };
  } catch { return empty; }
}

export function saveGraphState(storage, key, view) {
  try { storage.setItem('ansa.graph.view', JSON.stringify({ version: 2, key, view })); return true; }
  catch { return false; }
}

export async function loadGraph(api) {
  const types = await api.listTypes();
  const transient = new Set(types.transient_nodes ?? []);
  let [nodes, edges] = await Promise.all([api.listNodes({ summary: true }), api.listEdges()]);
  nodes = [...new Map(nodes.filter((n) => !transient.has(n.type)).map((n) => [n.id, n])).values()];
  const ids = new Set(nodes.map((n) => n.id));
  edges = [...new Map(edges.filter((e) => ids.has(e.source) && ids.has(e.target)).map((e) => [e.id, e])).values()];
  return { nodes, edges, transient, types: [...new Set([...types.nodes, ...nodes.map((n) => n.type)])].filter((t) => !transient.has(t)) };
}

export function snapshotGraph(graph, sigma, maxNodes = 5000) {
  return { positions: Object.fromEntries(graph.nodes().slice(0, maxNodes).map((id) => [id, fromSigma(graph.getNodeAttributes(id))])), camera: sigma.getCamera().getState() };
}

export function reconcileGraph(graph, nodes, edges, nodeAttributes, edgeAttributes, restore = null) {
  const ids = new Set(nodes.map((n) => n.id)), edgeIds = new Set(edges.map((e) => e.id));
  graph.forEachEdge((id) => { if (!edgeIds.has(id)) graph.dropEdge(id); });
  graph.forEachNode((id) => { if (!ids.has(id)) graph.dropNode(id); });
  const anchor = graph.order ? graph.getNodeAttributes(graph.nodes()[0]) : { x: 0, y: 0 };
  nodes.forEach((n, i) => {
    const attrs = nodeAttributes(n);
    const p = restore?.positions?.[n.id];
    if (!graph.hasNode(n.id)) graph.addNode(n.id, { ...attrs, ...(p ? toSigma(p) : { x: anchor.x + 120 * Math.cos(2 * Math.PI * i / nodes.length), y: anchor.y + 120 * Math.sin(2 * Math.PI * i / nodes.length) }) });
    else graph.mergeNodeAttributes(n.id, attrs);
    if (p) graph.mergeNodeAttributes(n.id, toSigma(p));
  });
  for (const e of edges) {
    if (!graph.hasEdge(e.id)) graph.addDirectedEdgeWithKey(e.id, e.source, e.target, edgeAttributes(e));
    else graph.mergeEdgeAttributes(e.id, edgeAttributes(e));
  }
}

export function addGraphNeighbors(graph, id, pairs, transientTypes, nodeAttributes, edgeAttributes) {
  const newNodes = [...new Map(pairs.filter((p) => !transientTypes.has(p.node.type) && !graph.hasNode(p.node.id))
    .map((p) => [p.node.id, p.node])).values()];
  const newEdges = pairs.filter((p) => !transientTypes.has(p.node.type) && !graph.hasEdge(p.edge.id)).map((p) => p.edge);
  if (!newNodes.length && !newEdges.length) return { nodes: newNodes, edges: newEdges };
  const { x, y } = graph.getNodeAttributes(id);
  newNodes.forEach((n, i) => graph.addNode(n.id, { ...nodeAttributes(n),
    x: x + 120 * Math.cos(2 * Math.PI * i / newNodes.length),
    y: y + 120 * Math.sin(2 * Math.PI * i / newNodes.length) }));
  newEdges.forEach((e) => graph.addDirectedEdgeWithKey(e.id, e.source, e.target, edgeAttributes(e)));
  return { nodes: newNodes, edges: newEdges };
}

export function visibleCounts(graph) {
  return { nodes: graph.filterNodes((id, a) => !a.hidden).length, edges: graph.filterEdges((id, a) => !a.hidden).length };
}
