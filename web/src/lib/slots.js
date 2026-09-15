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

export const DEFAULT_NODE_STYLE = {
  color: '#6366f1',
  shape: 'ellipse',
  size: 16,
  labelProp: 'name',
  labelPriority: 4,
};

// Merge plugin `nodeStyles` exports into { type → style }. Later plugins
// win on conflict (registry key order).
export function loadNodeStyles() {
  const out = {};
  for (const plugin of Object.values(plugins)) {
    if (!plugin?.nodeStyles) continue;
    for (const [type, style] of Object.entries(plugin.nodeStyles)) {
      out[type] = { ...DEFAULT_NODE_STYLE, ...style };
    }
  }
  return out;
}

// Read a design token off :root so the canvas follows the active theme
// (light/dark) without duplicating the palette in JS.
function token(name, fallback) {
  if (typeof getComputedStyle === 'undefined') return fallback;
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}

// Cytoscape stylesheet from a { type → style } map. Labels are gated by a
// `.show-label` class the graph page toggles on zoom changes. Chrome colors
// come from app.css tokens; per-type node colors come from plugin manifests.
export function compileCytoscapeStyle(styleMap) {
  const edge = token('--graph-edge', '#cfcac1');
  const label = token('--graph-label', '#1c1b19');
  const labelBg = token('--graph-label-bg', '#faf9f7');
  const select = token('--graph-select', '#1c1b19');
  const pin = token('--graph-pin', '#b7791f');
  const sheet = [
    { selector: 'node', style: {
      'background-color': DEFAULT_NODE_STYLE.color,
      'shape': DEFAULT_NODE_STYLE.shape,
      'width': DEFAULT_NODE_STYLE.size,
      'height': DEFAULT_NODE_STYLE.size,
      'label': '',
      'font-size': 10,
      'color': label,
      'text-valign': 'bottom',
      'text-margin-y': 4,
      'text-background-color': labelBg,
      'text-background-opacity': 0.85,
      'text-background-padding': 2,
      'border-width': 0,
    }},
    { selector: 'node.show-label', style: { 'label': 'data(label)' } },
    { selector: 'node:selected', style: {
      'border-width': 3,
      'border-color': select,
      'label': 'data(label)',
    }},
    { selector: 'node.hidden', style: { 'display': 'none' } },
    { selector: 'node.pinned', style: { 'border-width': 2, 'border-color': pin } },
    { selector: 'edge', style: {
      'line-color': edge,
      'target-arrow-color': edge,
      'target-arrow-shape': 'triangle',
      'curve-style': 'bezier',
      'width': 1,
      'label': '',
      'font-size': 8,
      'color': label,
    }},
    { selector: 'edge.show-label', style: { 'label': 'data(label)' } },
    { selector: 'edge:selected', style: {
      'line-color': select,
      'target-arrow-color': select,
      'width': 2,
      'label': 'data(label)',
    }},
  ];
  for (const [type, style] of Object.entries(styleMap)) {
    sheet.push({
      selector: `node[type = "${type}"]`,
      style: {
        'background-color': style.color,
        'shape': style.shape,
        'width': style.size,
        'height': style.size,
      },
    });
  }
  return sheet;
}

// Plugin-contributed sidebar entries. Host built-ins are merged in by the
// layout; sort by `order` ascending.
export function loadNavEntries() {
  const out = [];
  for (const [pluginKey, plugin] of Object.entries(plugins)) {
    if (!Array.isArray(plugin?.pages)) continue;
    for (const page of plugin.pages) {
      if (!page?.path || !page?.label) continue;
      out.push({
        path: page.path,
        label: page.label,
        kind: page.kind === 'graph' ? 'graph' : 'list',
        order: typeof page.order === 'number' ? page.order : 100,
        source: pluginKey,
      });
    }
  }
  return out;
}
