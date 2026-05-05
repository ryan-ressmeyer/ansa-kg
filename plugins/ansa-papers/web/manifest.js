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
