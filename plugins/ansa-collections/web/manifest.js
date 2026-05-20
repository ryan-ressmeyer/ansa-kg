// ansa-collections plugin UI manifest.

export const slots = {
  detail: {
    collection: () => import('./CollectionDetail.svelte'),
  },
  'list-columns': {
    collection: () => import('./CollectionListColumns.svelte'),
  },
  'list-filters': {
    collection: () => import('./CollectionListFilters.svelte'),
  },
  'page-actions': {
    collection: () => import('./CollectionCreateAction.svelte'),
  },
};

export const nodeStyles = {
  collection: { color: '#f59e0b', shape: 'roundrectangle', size: 32, labelProp: 'name', labelPriority: 30 },
};

export const pages = [
  { path: '/collections', label: 'Collections', kind: 'list', order: 40 },
];
