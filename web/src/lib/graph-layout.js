import { forceSimulation, forceLink, forceManyBody, forceCenter, forceCollide } from 'd3-force';

// Layout components independently so an isolated paper cannot end up inside a hub.
export function forcePositions(nodes, edges, randomize = true) {
  const parent = new Map(nodes.map((n) => [n.id, n.id]));
  function root(id) {
    while (parent.get(id) !== id) { parent.set(id, parent.get(parent.get(id))); id = parent.get(id); }
    return id;
  }
  for (const { source, target } of edges) {
    if (parent.has(source) && parent.has(target)) parent.set(root(source), root(target));
  }
  const groups = new Map();
  for (const node of nodes) {
    const id = root(node.id);
    if (!groups.has(id)) groups.set(id, []);
    groups.get(id).push({ ...node, x: randomize ? undefined : node.x, y: randomize ? undefined : node.y });
  }
  const links = new Map();
  for (const edge of edges) {
    if (!parent.has(edge.source) || !parent.has(edge.target)) continue;
    const id = root(edge.source);
    if (!links.has(id)) links.set(id, []);
    links.get(id).push({ source: edge.source, target: edge.target });
  }
  const components = [...groups].map(([id, group]) => {
    if (group.length === 1) { group[0].x = 0; group[0].y = 0; }
    else {
      const simulation = forceSimulation(group)
        .force('link', forceLink(links.get(id) ?? []).id((n) => n.id).distance(65).strength(0.6))
        .force('charge', forceManyBody().strength(-120).theta(0.9))
        .force('collision', forceCollide(15))
        .force('center', forceCenter());
      simulation.stop();
      for (let i = 0; i < 130; i++) simulation.tick();
    }
    const xs = group.map((n) => n.x), ys = group.map((n) => n.y);
    const minX = Math.min(...xs), minY = Math.min(...ys);
    return { group, minX, minY, width: Math.max(...xs) - minX + 80, height: Math.max(...ys) - minY + 80 };
  }).sort((a, b) => b.height - a.height);
  const targetWidth = Math.sqrt(components.reduce((sum, c) => sum + c.width * c.height, 0)) * 1.4;
  const positions = {};
  let x = 0, y = 0, rowHeight = 0;
  for (const c of components) {
    if (x && x + c.width > targetWidth) { x = 0; y += rowHeight; rowHeight = 0; }
    for (const n of c.group) positions[n.id] = { x: n.x - c.minX + x + 40, y: n.y - c.minY + y + 40 };
    x += c.width;
    rowHeight = Math.max(rowHeight, c.height);
  }
  return positions;
}
