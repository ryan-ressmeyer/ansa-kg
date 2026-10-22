import { it, expect } from 'vitest';
import { forcePositions } from './graph-layout.js';

it('places isolated nodes at finite, separate coordinates', () => {
  const positions = forcePositions([{ id: 'a', x: 0, y: 0 }, { id: 'b', x: 0, y: 0 }], []);
  expect(Object.values(positions).every((p) => Number.isFinite(p.x) && Number.isFinite(p.y))).toBe(true);
  expect(positions.a).not.toEqual(positions.b);
});

it('spreads linked hubs and separates disconnected components without dropping nodes', () => {
  const nodes = Array.from({ length: 50 }, (_, i) => ({ id: String(i), x: 0, y: 0 }));
  const edges = Array.from({ length: 24 }, (_, i) => ({ source: '0', target: String(i + 1) }));
  for (let i = 26; i < 50; i++) edges.push({ source: '25', target: String(i) });
  const positions = forcePositions(nodes, edges);
  expect(Object.keys(positions)).toHaveLength(50);
  expect(Math.hypot(positions['0'].x - positions['25'].x, positions['0'].y - positions['25'].y)).toBeGreaterThan(200);
  expect(new Set(Object.values(positions).map((p) => `${Math.round(p.x)},${Math.round(p.y)}`)).size).toBe(50);
});
