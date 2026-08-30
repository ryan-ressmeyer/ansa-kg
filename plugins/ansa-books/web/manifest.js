export const slots = {
  detail: {
    book: () => import('./BookDetail.svelte'),
  },
  'list-columns': {
    book: () => import('./BookListColumns.svelte'),
  },
  'list-filters': {
    book: () => import('./BookListFilters.svelte'),
  },
  'page-actions': {
    book: () => import('./BookImport.svelte'),
  },
};

export const nodeStyles = {
  book: {
    color: '#8b5cf6',
    shape: 'round-rectangle',
    size: 26,
    labelProp: 'title',
    labelPriority: 10,
  },
};

export const pages = [
  { path: '/books', label: 'Books', kind: 'list', order: 27 },
];
