// Tiny API wrapper — same base URL as the page (ansa-api serves the SPA),
// no auth, no streaming.

async function request(method, path, body) {
  const r = await fetch('/api' + path, {
    method,
    headers: body ? { 'content-type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) {
    const txt = await r.text();
    throw new Error(`${r.status}: ${txt}`);
  }
  if (r.status === 204) return null;
  return r.json();
}

export const api = {
  listNodes: (params = {}) => {
    const q = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v != null && v !== '')
    );
    const qs = q.toString();
    return request('GET', '/nodes' + (qs ? '?' + qs : ''));
  },
  getNode: (id) => request('GET', `/nodes/${id}`),
  neighbors: (id) => request('GET', `/nodes/${id}/neighbors?direction=both`),
  setPaperDoi: (id, { doi, fetch = true, dry_run = false, rebuild_authors = true } = {}) =>
    request('POST', `/papers/${id}/doi`, { doi, fetch, dry_run, rebuild_authors }),
  getScratchpad: (id) => request('GET', `/papers/${id}/scratchpad`),
  putScratchpad: (id, body) => request('PUT', `/papers/${id}/scratchpad`, { body }),
  createNote: ({ title, body = '', tags, attach_to } = {}) =>
    request('POST', '/notes', { title, body, tags, attach_to }),
  getNote: (id) => request('GET', `/notes/${id}`),
  updateNote: (id, { title, body, tags } = {}) => {
    const payload = {};
    if (title !== undefined) payload.title = title;
    if (body !== undefined) payload.body = body;
    if (tags !== undefined) payload.tags = tags;
    return request('PUT', `/notes/${id}`, payload);
  },
  deleteNote: (id) => request('DELETE', `/notes/${id}`),
  listNotesFor: async (nodeId) => {
    try {
      return await request('GET', `/nodes/${nodeId}/notes`);
    } catch (e) {
      // Notes plugin may not be installed on this daemon.
      if (String(e.message || '').startsWith('404')) return [];
      throw e;
    }
  },
  listEdges: (params = {}) => {
    const q = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v != null && v !== '')
    );
    const qs = q.toString();
    return request('GET', '/edges' + (qs ? '?' + qs : ''));
  },
  listTypes: () => request('GET', '/types'),
  query: (spec) => request('POST', '/query', spec),
  search: ({ q, type = null, limit = 50 } = {}) =>
    request('POST', '/search', { q, type, limit }),
  similar: ({ node_id, limit = 10, type = null } = {}) =>
    request('POST', '/similar', { node_id, limit, type }),
  listViews: async () => {
    // Saved views aren't a real schema yet — Phase 1 ships a stub.
    try {
      return await request('GET', '/views');
    } catch {
      return [];
    }
  },
};
