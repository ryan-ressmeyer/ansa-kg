import { it, expect, vi } from 'vitest';
vi.hoisted(() => { globalThis.WebGL2RenderingContext = new Proxy({}, { get: () => 1 }); });
import { placeLabels, sigmaPrimitives, sigmaStyles, createLabelOverlay } from './sigma-view.js';
import Graph from 'graphology';
import { graphShape, graphColors } from './slots.js';

it('bounds labels using the same measured pixels as drawing, prioritizes selection, and resolves ties', () => {
  const ctx = { measureText: (t) => ({ width: [...t].length * 6 }) };
  const nodes = [
    { id: 'a', label: 'A'.repeat(50), x: 100, y: 100, size: 7, priority: 1 },
    { id: 'b', label: 'Neighbor', x: 103, y: 100, size: 5, priority: 0, neighbor: true },
    { id: 'c', label: 'Center', x: 100, y: 100, size: 7, selected: true },
  ];
  const shown = placeLabels(ctx, nodes.slice(0, 2), 300, 200);
  expect(shown).toHaveLength(1);
  expect(shown[0].id).toBe('b');
  const long = placeLabels(ctx, [nodes[0]], 300, 200)[0];
  expect(ctx.measureText(long.text).width).toBeLessThanOrEqual(160);
  expect(long.text.endsWith('…')).toBe(true);
  expect(placeLabels(ctx, nodes, 300, 200, true).map((l) => l.id)).toEqual(['c']);
  expect(placeLabels(ctx, [nodes[1], nodes[0]], 300, 200)).toEqual(placeLabels(ctx, nodes.slice(0, 2), 300, 200));
});

it('maps plugin shape names and reads graph chrome from theme tokens', () => {
  expect(['ellipse', 'diamond', 'rectangle', 'roundrectangle', 'round-rectangle', 'triangle'].map(graphShape))
    .toEqual(['circle', 'diamond', 'rectangle', 'rounded', 'rounded', 'triangle']);
  document.documentElement.style.setProperty('--graph-select', 'rgb(2, 3, 4)');
  expect(graphColors().select).toBe('rgb(2, 3, 4)');
  document.documentElement.style.removeProperty('--graph-select');
});

it('keeps a pinned node visibly marked after selection clears', () => {
  const graph = new Graph.MultiDirectedGraph();
  graph.addNode('p', { x: 20, y: 20, size: 7, label: '', pinned: true });
  const ctx = { setTransform: vi.fn(), clearRect: vi.fn(), beginPath: vi.fn(), arc: vi.fn(), stroke: vi.fn() };
  const canvas = document.createElement('canvas');
  vi.spyOn(canvas, 'getContext').mockReturnValue(ctx);
  const original = document.createElement.bind(document);
  const element = vi.spyOn(document, 'createElement').mockImplementation((name) => name === 'canvas' ? canvas : original(name));
  const sigma = { getDimensions: () => ({ width: 100, height: 100 }), graphToViewport: (p) => p, on: vi.fn(), off: vi.fn() };
  const colors = { pin: '#aa8844', select: '#000000' };
  try {
    const overlay = createLabelOverlay(document.createElement('div'), sigma, graph, () => ({ selected: '', hovered: '', edge: '' }), colors);
    expect(ctx.stroke).toHaveBeenCalledOnce();
    expect(ctx.strokeStyle).toBe(colors.pin);
    overlay.destroy();
  } finally { element.mockRestore(); }
});

it('pins Sigma 4.0.3 geometry: all shape shaders, source clamp, target arrow, fixed-screen parallel bend and loop radius', () => {
  const p = sigmaPrimitives(), styles = sigmaStyles();
  expect(p.nodes.shapes.map((s) => s.name)).toEqual(expect.arrayContaining(['circle', 'diamond', 'rectangle', 'rounded', 'triangle']));
  expect(p.nodes.shapes.find((s) => s.name === 'rounded').glsl).toContain('sdf_rounded');
  expect(p.edges.paths.find((s) => s.name === 'curved').glsl).toContain('curvature * (128.0 * u_correctionRatio)');
  expect(p.edges.extremities.map((s) => s.name)).toContain('gap');
  expect(styles.edges.at(-1)).toMatchObject({ parallelPath: 'curved', selfLoopPath: 'loop', depth: { whenState: 'isHighlighted', then: 'topEdges' } });
});
