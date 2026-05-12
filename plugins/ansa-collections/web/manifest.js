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
