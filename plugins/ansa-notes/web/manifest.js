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

export const nodeStyles = {
  note: { color: '#10b981', shape: 'diamond', size: 14, labelProp: 'title', labelPriority: 5 },
};

// Top-level pages contributed to the host sidebar.
// `kind` controls the leading glyph: 'graph' = ◉, 'list' = ☰.
export const pages = [
  { path: '/notes', label: 'Notes', kind: 'list', order: 30 },
];
