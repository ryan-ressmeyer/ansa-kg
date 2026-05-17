// Plugin UI slot lookup.
//
// Plugins register Svelte components under named slots, keyed by node type:
//   slots: {
//     detail:          { paper: () => import('./PaperDetail.svelte') },
//     'list-columns':  { paper: () => import('./PaperListColumns.svelte') },
//     'list-filters':  { paper: () => import('./PaperListFilters.svelte') },
//   }
//
// `loadSlot(name, type)` resolves to a Svelte component class, or null if
// no plugin claims that (slot, type) pair. Callers decide what to render
// in the null case (typically a generic fallback).

import { plugins } from './plugin-registry.js';

export async function loadSlot(slotName, type) {
  for (const plugin of Object.values(plugins)) {
    const loader = plugin?.slots?.[slotName]?.[type];
    if (typeof loader === 'function') {
      const mod = await loader();
      return mod.default ?? mod;
    }
  }
  return null;
}

export function hasSlot(slotName, type) {
  for (const plugin of Object.values(plugins)) {
    if (typeof plugin?.slots?.[slotName]?.[type] === 'function') return true;
  }
  return false;
}

// Orphan rule lookup. Returns { edge, direction, label } if any plugin
// declared an orphan rule for the given node type, else null.
export function getOrphanRule(type) {
  for (const plugin of Object.values(plugins)) {
    const rule = plugin?.orphanRules?.[type];
    if (rule) return rule;
  }
  return null;
}
