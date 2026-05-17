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
