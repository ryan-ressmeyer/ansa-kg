// ansa-papers plugin UI manifest.
//
// Registers Svelte components for the `paper` node type under three slots:
//   - detail         (full-page renderer)
//   - list-columns   (custom list-view body)
//   - list-filters   (extra filter controls)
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
};
