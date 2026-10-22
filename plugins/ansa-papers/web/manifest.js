// ansa-papers plugin UI manifest.
//
// Registers Svelte components for the `paper` node type under four slots:
//   - detail         (full-page renderer)
//   - list-columns   (custom list-view body)
//   - list-filters   (extra filter controls)
//   - page-actions   (toolbar action button on the list view)
//
// Loaders are dynamic imports so unused components are code-split out.

export const slots = {
  detail: {
    paper: () => import('./PaperDetail.svelte'),
  },
  'list-columns': {
    paper: () => import('./PaperListColumns.svelte'),
  },
  'list-filters': {
    paper: () => import('./PaperListFilters.svelte'),
  },
  'page-actions': {
    paper: () => import('./PaperImport.svelte'),
  },
};

// Orphan rules: for each node type, which edge anchors it and in which
// direction. The list view consults these to enable a "Prune orphans"
// action. Direction matches the server: `incoming` means the node would
// be the edge's target; `outgoing` means the source.
// Per-node-type visual style for the graph view. `labelProp` names a property
// to render as the node label (null = never labeled). `labelPriority` breaks
// screen-space label collision ties — higher wins when proximity is equal.
export const nodeStyles = {
  paper:          { color: '#3b82f6', shape: 'ellipse',   size: 22, labelProp: 'title',    labelPriority: 10 },
  author:         { color: '#a1a1aa', shape: 'ellipse',   size: 8,  labelProp: 'name',     labelPriority: 1 },
  attachment:     { color: '#94a3b8', shape: 'rectangle', size: 12, labelProp: 'filename', labelPriority: 3 },
  cite_candidate: { color: '#fca5a5', shape: 'triangle',  size: 10, labelProp: 'target_doi', labelPriority: 2 },
};

export const pages = [
  { path: '/papers',  label: 'Papers',  kind: 'list', order: 25 },
  { path: '/authors', label: 'Authors', kind: 'list', order: 26 },
];

export const orphanRules = {
  author: {
    edge: 'authored_by',
    direction: 'incoming',
    label: 'authors not linked to any paper',
  },
  cite_candidate: {
    edge: 'pending_cite_of',
    direction: 'outgoing',
    label: 'citation candidates not referencing any paper',
  },
};
