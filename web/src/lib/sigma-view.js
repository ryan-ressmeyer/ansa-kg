import { DEFAULT_STYLES } from 'sigma';
import { sdfCircle, sdfSquare, sdfTriangle, sdfDiamond, sdfRectangle, layerFill, pathLine, pathCurved, pathLoop, extremityArrow, layerPlain } from 'sigma/rendering';

export const LABEL_FONT = '11px "Helvetica Neue", Helvetica, sans-serif';

// Boxes and drawing use exactly the same measured, truncated lines in CSS pixels.
export function placeLabels(ctx, candidates, width, height, hasSelection = false) {
  const rows = new Map(), shown = [];
  const ordered = candidates.filter((n) => !n.hidden && n.label && (!hasSelection || n.selected || n.hovered || n.neighbor))
    .sort((a, b) => Number(!!(b.selected || b.hovered)) - Number(!!(a.selected || a.hovered)) ||
      Number(!!b.neighbor) - Number(!!a.neighbor) || (b.priority ?? 0) - (a.priority ?? 0) || a.id.localeCompare(b.id));
  for (const n of ordered) {
    if (n.x < 0 || n.x > width || n.y < 0 || n.y > height) continue;
    const lines = String(n.label).split('\n').map((line) => {
      if (ctx.measureText(line).width <= 160) return line;
      let lo = 0, hi = line.length;
      while (lo < hi) {
        const mid = Math.ceil((lo + hi) / 2);
        if (ctx.measureText(line.slice(0, mid) + '…').width <= 160) lo = mid;
        else hi = mid - 1;
      }
      return line.slice(0, lo) + '…';
    });
    const w = Math.max(...lines.map((line) => ctx.measureText(line).width));
    const y = n.y + n.size + 5, slack = 5;
    const box = { x1: n.x - w / 2 - slack, x2: n.x + w / 2 + slack,
      y1: y - slack, y2: y + 11 * lines.length + slack };
    if (box.x1 < 0 || box.x2 > width || box.y2 > height) continue;
    const first = Math.floor(box.y1 / 32), last = Math.floor(box.y2 / 32);
    let blocked = false;
    for (let bin = first; bin <= last && !blocked; bin++) blocked = (rows.get(bin) ?? []).some((r) => box.x1 < r.x2 && box.x2 > r.x1 && box.y1 < r.y2 && box.y2 > r.y1);
    if (blocked) continue;
    shown.push({ id: n.id, text: lines[0], lines, x: n.x, y, box });
    for (let bin = first; bin <= last; bin++) {
      if (!rows.has(bin)) rows.set(bin, []);
      rows.get(bin).push(box);
    }
  }
  return shown;
}

function replaceShader(source, oldText, newText) {
  if (source.split(oldText).length !== 2) throw new Error(`Sigma 4.0.3 shader changed: ${oldText}`);
  return source.replace(oldText, newText);
}

export function sigmaPrimitives() {
  const rounded = sdfRectangle({ aspectRatio: 1, cornerRadius: .22 });
  rounded.name = 'rounded';
  rounded.glsl = rounded.glsl.replaceAll('sdf_rectangle', 'sdf_rounded');
  if (!rounded.glsl.includes('sdf_rounded')) throw new Error('Sigma 4.0.3 rounded rectangle shader changed');
  const curved = pathCurved();
  curved.glsl = replaceShader(curved.glsl, 'curvature * len', 'curvature * (128.0 * u_correctionRatio)');
  const gap = extremityArrow({ lengthRatio: .001, widthRatio: .001 });
  gap.name = 'gap';
  gap.glsl = gap.glsl.replaceAll('extremity_arrow', 'extremity_gap');
  if (!gap.glsl.includes('extremity_gap')) throw new Error('Sigma 4.0.3 extremity shader changed');
  return { depthLayers: ['edges', 'nodes', 'topEdges', 'topNodes'],
    nodes: { shapes: [sdfCircle(), sdfSquare(), sdfTriangle(), sdfDiamond(), sdfRectangle({ aspectRatio: 1 }), rounded], layers: [layerFill()] },
    edges: { paths: [pathLine(), curved, pathLoop()], extremities: [extremityArrow({ lengthRatio: 12, widthRatio: 8 }), gap], layers: [layerPlain()] } };
}

export function sigmaStyles() {
  const visibility = { whenData: 'hidden', then: 'hidden', else: 'visible' };
  const opacity = { whenData: 'dim', then: .13, else: 1 };
  return { nodes: [DEFAULT_STYLES.nodes, { shape: { attribute: 'shape' }, color: { attribute: 'color' }, size: { attribute: 'size' },
    label: { attribute: 'label' }, visibility, opacity, labelVisibility: 'hidden' }],
  edges: [DEFAULT_STYLES.edges, { color: { whenData: 'highlighted', then: { attribute: 'selectColor' }, else: { attribute: 'color' } },
    size: { whenData: 'highlighted', then: 2, else: 1 },
    head: { whenData: 'highlighted', then: 'arrow', else: 'none' },
    tail: { whenData: 'highlighted', then: 'gap', else: 'none' },
    visibility, opacity, parallelPath: 'curved', selfLoopPath: 'loop',
    depth: { whenState: 'isHighlighted', then: 'topEdges', else: 'edges' } }] };
}

export function createLabelOverlay(container, sigma, graph, selection, colors) {
  const canvas = document.createElement('canvas');
  canvas.className = 'graph-labels';
  canvas.style.cssText = 'position:absolute;inset:0;pointer-events:none;';
  container.append(canvas);
  const ctx = canvas.getContext('2d');
  let shown = [];
  const draw = () => {
    const { width, height } = sigma.getDimensions(), dpr = devicePixelRatio || 1;
    if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
      canvas.width = Math.round(width * dpr); canvas.height = Math.round(height * dpr);
      canvas.style.width = `${width}px`; canvas.style.height = `${height}px`;
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, width, height);
    ctx.font = LABEL_FONT;
    const { selected, hovered, edge } = selection();
    const neighbors = selected && graph.hasNode(selected) ? new Set(graph.neighbors(selected)) : new Set();
    const candidates = graph.mapNodes((id, n) => {
      const p = sigma.graphToViewport(n);
      return { id, x: p.x, y: p.y, label: n.label, size: n.size, priority: n.priority,
        hidden: n.hidden, pinned: n.pinned, selected: id === selected, hovered: id === hovered, neighbor: neighbors.has(id) };
    });
    shown = edge ? [] : placeLabels(ctx, candidates, width, height, !!selected);
    for (const l of shown) {
      const b = l.box;
      ctx.fillStyle = colors.background;
      ctx.fillRect(b.x1 + 3, b.y1 + 3, b.x2 - b.x1 - 6, b.y2 - b.y1 - 6);
      ctx.fillStyle = colors.label;
      ctx.textAlign = 'center'; ctx.textBaseline = 'top';
      l.lines.forEach((line, i) => ctx.fillText(line, l.x, l.y + i * 11));
    }
    for (const id of new Set([...candidates.filter((n) => n.pinned && !n.hidden).map((n) => n.id), selected, hovered]
      .filter((id) => id && graph.hasNode(id) && !graph.getNodeAttribute(id, 'hidden')))) {
      const n = graph.getNodeAttributes(id), p = sigma.graphToViewport(n);
      ctx.beginPath(); ctx.arc(p.x, p.y, n.size + 2, 0, Math.PI * 2);
      ctx.strokeStyle = n.pinned ? colors.pin : colors.select; ctx.lineWidth = 2; ctx.stroke();
    }
  };
  sigma.on('afterRender', draw);
  draw();
  return { draw, labels: () => shown, destroy: () => { sigma.off('afterRender', draw); canvas.remove(); } };
}
