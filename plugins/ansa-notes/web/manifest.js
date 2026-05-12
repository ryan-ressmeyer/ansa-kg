// ansa-notes plugin UI manifest.
//
// Registers Svelte components for the `note` node type. The host's
// per-node detail page mounts a generic "notes panel" for every node
// (paper, author, collection, …), so cross-plugin attachment isn't
// implemented here.

export const slots = {
  detail: {
    note: () => import('./NoteDetail.svelte'),
  },
  'list-columns': {
    note: () => import('./NoteListColumns.svelte'),
  },
  'list-filters': {
    note: () => import('./NoteListFilters.svelte'),
  },
  'page-actions': {
    note: () => import('./NoteCreateAction.svelte'),
  },
};
