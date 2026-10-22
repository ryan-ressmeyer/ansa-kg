const text = (value) => typeof value === 'string' ? value.trim() : '';
export function readableLabel(node, labelProp) {
  const p = node.properties ?? {};
  return [...new Set([labelProp, 'title', 'name', 'filename', 'citekey'])]
    .map((key) => text(p[key])).find(Boolean) || node.type || 'Untitled';
}

export function graphPreview(node, neighbors = []) {
  const p = node.properties ?? {};
  const paper = node.type === 'paper';
  const description = text(paper ? p.abstract : p.description || p.body);
  const pdf = p.pdf;
  const path = pdf?.path;
  const validPath = paper && typeof path === 'string' && /^papers\/pdfs\/[^/?#]+\.pdf$/i.test(path) &&
    !path.split('/').includes('..');
  return {
    title: readableLabel(node),
    authors: paper ? [...new Map(neighbors.filter((n) => n.edge.type === 'authored_by' && n.edge.source === node.id)
      .sort((a, b) => (Number(a.edge.properties?.position) || 0) - (Number(b.edge.properties?.position) || 0))
      .map((n) => [n.node.id, text(n.node.properties?.name)])).values()].filter(Boolean) : [],
    year: paper && (typeof p.year === 'number' || typeof p.year === 'string') ? String(p.year).trim() : '',
    venue: paper ? text(p.journal) : '',
    description: description.length > 320 ? description.slice(0, 320).replace(/\s+\S*$/, '') + '…' : description,
    pdfUrl: validPath ? `/api/storage/${path.split('/').map(encodeURIComponent).join('/')}${text(pdf.content_hash) ? `?v=${encodeURIComponent(pdf.content_hash)}` : ''}` : null,
  };
}

export function connectionGroups(neighbors, id, limit = 30, type = 'paper') {
  const groups = new Map();
  for (const { edge, node } of neighbors) {
    if (type === 'paper' && edge.type === 'authored_by' && edge.source === id) continue;
    const outgoing = edge.source === id;
    const label = edge.type === 'cites' ? (outgoing ? 'Cites' : 'Cited by')
      : `${edge.type.replaceAll('_', ' ')} · ${outgoing ? 'outgoing' : 'incoming'}`;
    const key = `${edge.type}:${outgoing}`;
    if (!groups.has(key)) groups.set(key, { label: label[0].toUpperCase() + label.slice(1), count: 0, edges: 0, entries: [], seen: new Map() });
    const group = groups.get(key);
    group.edges++;
    if (group.seen.has(node.id)) group.seen.get(node.id).edges++;
    else {
      const entry = { node, edges: 1 };
      group.seen.set(node.id, entry);
      group.entries.push(entry);
      group.count++;
    }
  }
  let remainingLimit = limit;
  let total = 0;
  const visible = [...groups.values()].map(({ seen, ...group }) => {
    total += group.count;
    const entries = group.entries.slice(0, remainingLimit);
    remainingLimit -= entries.length;
    return { ...group, entries };
  });
  return { groups: visible, total, remaining: Math.max(0, total - limit) };
}
