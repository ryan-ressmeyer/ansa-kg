import { it, expect, vi } from 'vitest';
import Graph from 'graphology';
import * as graphView from './graph-view.js';
import { loadGraph, reconcileGraph as reconcile, snapshotGraph, visibleCounts, startGraphLayout, restoreGraphState, saveGraphState, searchGraphNodes, revealGraphNode, emphasizeNeighborhood, selectionViewport, enterGraphFocus, leaveGraphFocus, applyGraphVisibility, showOnlyType, showAllTypes, scrollActiveResult, toSigma, fromSigma, fitGraph, centerGraphNode } from './graph-view.js';

const node = (id, type = 'paper') => ({ id: String(id), type, properties: { title: `N${id}` } });
const edge = (id, source, target) => ({ id: String(id), source: String(source), target: String(target), type: 'link' });
const create = () => new Graph.MultiDirectedGraph();
const reconcileGraph = (g, nodes, edges, _attrs, edgeAttrs, restore) => reconcile(g, nodes, edges, (n) => ({ type: n.type }), edgeAttrs, restore);
const camera = () => ({ state: { x: .5, y: .5, ratio: 1, angle: 0 }, getState() { return { ...this.state }; }, setState(s) { Object.assign(this.state, s); } });
const renderer = (g) => { const cam = camera(); return { getCamera: () => cam, getGraph: () => g, refresh: vi.fn(), graphToFramedGraph: ({ x, y }) => ({ x: x / 100, y: y / 100 }), framedGraphToViewport: (p, { cameraState: c }) => ({ x: 500 + (p.x - c.x) * 800 / c.ratio, y: 400 - (p.y - c.y) * 800 / c.ratio }), viewportToFramedGraph: ({ x, y }) => ({ x: x / 1000, y: y / 1000 }), graphToViewport: ({ x, y }) => ({ x: x * 10, y: y * 10 }), getDimensions: () => ({ width: 1000, height: 800 }), graph: g }; };

it('loads the full nontransient induced multigraph even for focus links', async () => {
  const nodes = Array.from({ length: 601 }, (_, i) => node(i)); nodes.push(node('hidden', 'cite_candidate'));
  const edges = Array.from({ length: 1601 }, (_, i) => edge(i, i % 600, (i + 1) % 600)); edges.push(edge('excluded', 'hidden', '0'));
  const api = { listTypes: vi.fn().mockResolvedValue({ nodes: ['paper', 'cite_candidate'], transient_nodes: ['cite_candidate'] }), listNodes: vi.fn().mockResolvedValue(nodes), listEdges: vi.fn().mockResolvedValue(edges) };
  const result = await loadGraph(api);
  expect(result.nodes).toHaveLength(601); expect(result.edges).toHaveLength(1601);
  expect(api.listNodes).toHaveBeenCalledWith({ summary: true }); expect(api.listEdges).toHaveBeenCalledTimes(1);
});

it('keeps coordinates consistent across worker, cache and Sigma Y-up space; rejects legacy camera', () => {
  const g = create(), s = renderer(g);
  reconcileGraph(g, [node('a'), node('b')], [edge('ab', 'a', 'b')], () => ({}), () => ({}));
  g.setNodeAttribute('a', 'y', -88); g.setNodeAttribute('a', 'x', 77);
  expect(fromSigma(toSigma({ x: 77, y: 88 }))).toEqual({ x: 77, y: 88 });
  const storage = { data: null, getItem() { return this.data; }, setItem(k, v) { this.data = v; } };
  saveGraphState(storage, 'browse:', snapshotGraph(g, s));
  expect(restoreGraphState(storage, 'browse:', [node('a'), node('b')])).toMatchObject({ complete: true, view: { positions: { a: { x: 77, y: 88 } }, camera: { ratio: 1 } } });
  storage.data = JSON.stringify({ key: 'browse:', view: { positions: { a: { x: 77, y: 88 } }, zoom: 2, pan: { x: 0, y: 0 } } });
  expect(restoreGraphState(storage, 'browse:', [node('a'), node('b')])).toMatchObject({ complete: false, view: { positions: { a: { x: 77, y: 88 } }, camera: null } });
  storage.data = JSON.stringify({ key: 'browse:', view: { positions: { a: { x: 77, y: 88 }, b: { x: 21, y: 34 } }, zoom: 2, pan: { x: 0, y: 0 } } });
  expect(restoreGraphState(storage, 'browse:', [node('a'), node('b')])).toMatchObject({ complete: true, view: { positions: { a: { x: 77, y: 88 } }, camera: null } });
  reconcileGraph(g, [node('a'), node('c')], [], () => ({}), () => ({}), { positions: { a: { x: 77, y: 88 } } });
  expect(g.getNodeAttributes('a')).toMatchObject({ x: 77, y: -88 });
  expect(g.hasNode('b')).toBe(false); expect(g.getNodeAttribute('c', 'x')).not.toBe(0);
});

it('focus restores browse camera and types without altering positions, fetching or layout', () => {
  const g = create(), s = renderer(g), types = { paper: true, author: true };
  reconcileGraph(g, [node('a'), node('b', 'author'), node('c')], [edge('ab', 'a', 'b')], () => ({}), () => ({}));
  g.setNodeAttribute('c', 'x', 91); s.getCamera().setState({ x: .4, ratio: 2 });
  const before = snapshotGraph(g, s);
  const browse = enterGraphFocus(g, s, 'a', types);
  expect(visibleCounts(g)).toEqual({ nodes: 2, edges: 1 });
  s.getCamera().setState({ x: .8, ratio: 3 }); types.paper = false;
  applyGraphVisibility(g, types, 'a'); expect(visibleCounts(g)).toEqual({ nodes: 1, edges: 0 });
  leaveGraphFocus(g, s, types, browse);
  expect(types).toEqual({ paper: true, author: true });
  expect(snapshotGraph(g, s)).toEqual(before);
});

it('combines Only, manual hide and hidden-node search without re-layout', () => {
  const g = create(), types = { paper: true, author: true };
  reconcileGraph(g, [node('a'), node('b', 'author'), node('c')], [edge('ab', 'a', 'b')], () => ({}), () => ({}));
  g.setNodeAttribute('c', 'hiddenManual', true);
  showOnlyType(types, ['paper', 'author'], 'author'); applyGraphVisibility(g, types);
  expect(visibleCounts(g)).toEqual({ nodes: 1, edges: 0 });
  showAllTypes(types, ['paper', 'author']); applyGraphVisibility(g, types);
  expect(visibleCounts(g)).toEqual({ nodes: 2, edges: 1 });
  expect(searchGraphNodes([node('c')], 'Nc')).toHaveLength(1);
  expect(revealGraphNode(g, 'c', types)).toBe(true);
  expect(visibleCounts(g)).toEqual({ nodes: 3, edges: 1 });
  expect(g.getNodeAttribute('c', 'hiddenManual')).toBe(false);
});

it('highlights directed parallel edges and immediate neighbors without mutating model positions', () => {
  const g = create(); reconcileGraph(g, [node('a'), node('b'), node('c')], [edge('ab', 'a', 'b'), edge('ab2', 'a', 'b'), edge('bc', 'b', 'c')], () => ({}), () => ({}));
  const pos = g.getNodeAttributes('a').x;
  emphasizeNeighborhood(g, 'a');
  expect(g.getEdgeAttribute('ab2', 'highlighted')).toBe(true);
  expect(g.getEdgeAttribute('bc', 'dim')).toBe(true);
  expect(g.getNodeAttribute('c', 'dim')).toBe(true);
  emphasizeNeighborhood(g, null);
  expect(g.getEdgeAttribute('ab2', 'highlighted')).toBe(false);
  expect(g.getNodeAttributes('a').x).toBe(pos);
});

const worker = () => ({ postMessage: vi.fn(), terminate: vi.fn(), onmessage: null });
it('cancels stale layout and protects dragged/pinned nodes and a moved camera at completion', () => {
  const g = create(), s = renderer(g);
  reconcileGraph(g, [node('a'), node('b'), node('c')], [], () => ({}), () => ({}));
  const w = worker(), done = vi.fn();
  const run = startGraphLayout(g, s, done, true, () => w);
  g.setNodeAttribute('a', 'dragging', true); g.setNodeAttribute('a', 'x', 700);
  g.setNodeAttribute('b', 'pinned', true); s.getCamera().setState({ x: .8 });
  w.onmessage({ data: { positions: { a: { x: 1, y: 2 }, b: { x: 3, y: 4 }, c: { x: 5, y: 6 } } } });
  expect(g.getNodeAttribute('a', 'x')).toBe(700); expect(g.getNodeAttribute('b', 'x')).not.toBe(3);
  expect(g.getNodeAttributes('c')).toMatchObject({ x: 5, y: -6 });
  expect(s.getCamera().getState().x).toBe(.8); expect(done).toHaveBeenCalledWith(false);
  const stale = worker(), callback = vi.fn(); const cancelled = startGraphLayout(g, s, callback, true, () => stale);
  cancelled.stop(); stale.onmessage({ data: { positions: { c: { x: 999, y: 999 } } } });
  expect(callback).not.toHaveBeenCalled(); expect(g.getNodeAttribute('c', 'x')).toBe(5);
  expect(stale.terminate).toHaveBeenCalledOnce(); run.stop();
});

it('revealing a node during layout preserves its final position and automatic fit', () => {
  const g = create(), s = renderer(g), done = vi.fn(), w = worker();
  g.addNode('a', { x: 1, y: 2, type: 'paper', hiddenManual: true, hidden: true });
  startGraphLayout(g, s, done, true, () => w);
  revealGraphNode(g, 'a', { paper: true });
  w.onmessage({ data: { positions: { a: { x: 100, y: 200 } } } });
  expect(g.getNodeAttributes('a')).toMatchObject({ x: 100, y: -200 });
  expect(done).toHaveBeenCalledWith(true);
});

it('focus during initial layout does not mark every node as dragged or cancel the worker', () => {
  const g = create(), s = renderer(g); reconcileGraph(g, [node('a'), node('b'), node('c')], [edge('ab', 'a', 'b')], () => ({}), () => ({}));
  const w = worker(), done = vi.fn();
  startGraphLayout(g, s, done, true, () => w);
  enterGraphFocus(g, s, 'a', { paper: true });
  w.onmessage({ data: { positions: { a: { x: 12, y: 34 }, b: { x: 56, y: 78 }, c: { x: 90, y: 10 } } } });
  expect(g.getNodeAttributes('a')).toMatchObject({ x: 12, y: -34 });
  expect(g.getNodeAttributes('c')).toMatchObject({ x: 90, y: -10 });
  expect(visibleCounts(g)).toEqual({ nodes: 2, edges: 1 });
  expect(done).toHaveBeenCalledOnce();
});

it('centers selection in uncovered desktop/phone canvas and fits visible nodes only', () => {
  const g = create(), s = renderer(g); reconcileGraph(g, [node('a'), node('b')], [], () => ({}), () => ({}));
  g.setNodeAttribute('a', 'x', 20); g.setNodeAttribute('a', 'y', -30);
  const canvas = { getBoundingClientRect: () => ({ left: 16, right: 374, top: 326, bottom: 844 }) };
  const panel = { getBoundingClientRect: () => ({ left: 16, right: 374, top: 552, bottom: 844 }) };
  expect(selectionViewport(canvas, panel)).toEqual({ x: 179, y: 113 });
  centerGraphNode(s, 'a', selectionViewport(canvas, panel));
  expect(s.getCamera().getState().x).toBeCloseTo(.521);
  expect(s.getCamera().getState().y).toBeCloseTo(.087);
  g.setNodeAttribute('b', 'hidden', true);
  fitGraph(g, s); expect(s.getCamera().getState().ratio).toBeGreaterThan(0);
});

it.each([[358, 571], [1172, 828]])('fits projected visible nodes with 40px padding in %ix%i viewport', (width, height) => {
  const g = create(), s = renderer(g);
  const scale = Math.min(width, height) * Math.min(Math.max(height / width, width / height), 1.5);
  s.getDimensions = () => ({ width, height });
  s.graphToFramedGraph = ({ x, y }) => ({ x: x / 100, y: y / 100 });
  s.framedGraphToViewport = (p, { cameraState } = {}) => {
    const { x, y, ratio } = cameraState ?? s.getCamera().getState();
    return { x: width / 2 + (p.x - x) * scale / ratio, y: height / 2 - (p.y - y) * scale / ratio };
  };
  s.graphToViewport = (p) => s.framedGraphToViewport(s.graphToFramedGraph(p));
  const wide = width < height;
  g.addNode('left', { x: wide ? -100 : -20, y: wide ? -20 : -100 });
  g.addNode('right', { x: wide ? 100 : 20, y: wide ? 20 : 100 });
  g.addNode('hidden', { x: 10000, y: 10000, hidden: true });
  fitGraph(g, s);
  for (const id of ['left', 'right']) {
    const { x, y } = s.graphToViewport(g.getNodeAttributes(id));
    expect(x).toBeGreaterThanOrEqual(40 - 1e-6);
    expect(x).toBeLessThanOrEqual(width - 40 + 1e-6);
    expect(y).toBeGreaterThanOrEqual(40 - 1e-6);
    expect(y).toBeLessThanOrEqual(height - 40 + 1e-6);
  }
  expect(s.getCamera().getState().ratio).toBeLessThan(10);
});

it('expands parallel neighbors once per node while retaining both edges and existing positions', () => {
  const g = create(); g.addNode('a', { x: 1, y: 2 }); g.addNode('existing', { x: 9, y: 8 });
  const pairs = [edge('e1', 'a', 'new'), edge('e2', 'a', 'new'), edge('e3', 'a', 'existing')]
    .map((e) => ({ edge: e, node: node(e.target) }));
  const add = () => graphView.addGraphNeighbors(g, 'a', pairs, new Set(), (n) => ({ type: n.type }), (e) => ({ type: e.type }));
  expect(add().nodes.map((n) => n.id)).toEqual(['new']);
  expect(g.order).toBe(3); expect(g.size).toBe(3);
  expect(g.getNodeAttributes('existing')).toMatchObject({ x: 9, y: 8 });
  expect(add()).toEqual({ nodes: [], edges: [] }); expect(g.order).toBe(3); expect(g.size).toBe(3);
});

it('scrolls keyboard search results without scrolling the document', () => {
  const box = document.createElement('div'), option = document.createElement('button'); box.append(option);
  vi.spyOn(box, 'getBoundingClientRect').mockReturnValue({ top: 123, bottom: 411 });
  vi.spyOn(option, 'getBoundingClientRect').mockReturnValue({ top: 528, bottom: 562 });
  scrollActiveResult(box, option); expect(box.scrollTop).toBe(151);
});
