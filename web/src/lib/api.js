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
  // `summary: true` asks the server to strip heavy props (_raw, embedding,
  // text) — ~100x smaller payloads for list/graph views that never show them.
  listNodes: (params = {}) => {
    const q = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v != null && v !== '' && v !== false)
    );
    const qs = q.toString();
    return request('GET', '/nodes' + (qs ? '?' + qs : ''));
  },
  getNode: (id) => request('GET', `/nodes/${id}`),
  deleteNode: (id) => request('DELETE', `/nodes/${id}`),
  findOrphans: ({ type, edge, direction, limit } = {}) => {
    const q = new URLSearchParams({ type, edge, direction });
    if (limit != null) q.set('limit', String(limit));
    return request('GET', '/orphans?' + q.toString());
  },
  neighbors: (id) => request('GET', `/nodes/${id}/neighbors?direction=both`),
  setPaperDoi: (id, { doi, fetch = true, dry_run = false, rebuild_authors = true } = {}) =>
    request('POST', `/papers/${id}/doi`, { doi, fetch, dry_run, rebuild_authors }),
  editPaperMetadata: (id, { title, year, journal, abstract, authors } = {}) => {
    const payload = {};
    if (title !== undefined) payload.title = title;
    if (year !== undefined) payload.year = year;
    if (journal !== undefined) payload.journal = journal;
    if (abstract !== undefined) payload.abstract = abstract;
    if (authors !== undefined) payload.authors = authors;
    return request('POST', `/papers/${id}/metadata`, payload);
  },
  rekeyPaper: (id, { dry_run = false } = {}) =>
    request('POST', `/papers/${id}/rekey`, { dry_run }),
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
  uploadNoteAttachment: async (noteId, file) => {
    const form = new FormData();
    form.append('file', file, file.name);
    const r = await fetch(`/api/notes/${noteId}/attachments`, {
      method: 'POST',
      body: form,
    });
    if (!r.ok) {
      const txt = await r.text();
      throw new Error(`${r.status}: ${txt}`);
    }
    return r.json(); // { filename, path, url, mime_type, size_bytes }
  },
  listNotesFor: async (nodeId) => {
    try {
      return await request('GET', `/nodes/${nodeId}/notes`);
    } catch (e) {
      // Notes plugin may not be installed on this daemon.
      if (String(e.message || '').startsWith('404')) return [];
      throw e;
    }
  },
  createCollection: ({ name, description, status, kind } = {}) => {
    const payload = { name };
    if (description !== undefined) payload.description = description;
    if (status !== undefined) payload.status = status;
    if (kind !== undefined) payload.kind = kind;
    return request('POST', '/collections', payload);
  },
  listCollections: ({ kind, status, limit } = {}) => {
    const q = new URLSearchParams();
    if (kind) q.set('kind', kind);
    if (status) q.set('status', status);
    if (limit) q.set('limit', String(limit));
    const qs = q.toString();
    return request('GET', '/collections' + (qs ? '?' + qs : ''));
  },
  getCollection: (id) => request('GET', `/collections/${id}`),
  updateCollection: (id, { name, description, status, kind } = {}) => {
    const payload = {};
    if (name !== undefined) payload.name = name;
    if (description !== undefined) payload.description = description;
    if (status !== undefined) payload.status = status;
    if (kind !== undefined) payload.kind = kind;
    return request('PATCH', `/collections/${id}`, payload);
  },
  deleteCollection: (id) => request('DELETE', `/collections/${id}`),
  addCollectionMember: (collId, { node_id, role, relevance, notes } = {}) => {
    const payload = { node_id };
    if (role !== undefined) payload.role = role;
    if (relevance !== undefined) payload.relevance = relevance;
    if (notes !== undefined) payload.notes = notes;
    return request('POST', `/collections/${collId}/members`, payload);
  },
  removeCollectionMember: (collId, nodeId) =>
    request('DELETE', `/collections/${collId}/members/${nodeId}`),
  listCollectionMembers: (collId, { type } = {}) => {
    const qs = type ? `?type=${encodeURIComponent(type)}` : '';
    return request('GET', `/collections/${collId}/members${qs}`);
  },
  listCollectionsFor: async (nodeId) => {
    try {
      return await request('GET', `/nodes/${nodeId}/collections`);
    } catch (e) {
      if (String(e.message || '').startsWith('404')) return [];
      throw e;
    }
  },
  listAttachmentsFor: async (paperId) => {
    try {
      return await request('GET', `/papers/${paperId}/attachments`);
    } catch (e) {
      // Papers plugin / attachments may not be present on this daemon.
      if (String(e.message || '').startsWith('404')) return [];
      throw e;
    }
  },
  getAttachment: (id) => request('GET', `/attachments/${id}`),
  updateAttachment: (id, { title, description, kind } = {}) => {
    const payload = {};
    if (title !== undefined) payload.title = title;
    if (description !== undefined) payload.description = description;
    if (kind !== undefined) payload.kind = kind;
    return request('PATCH', `/attachments/${id}`, payload);
  },
  deleteAttachment: (id) => request('DELETE', `/attachments/${id}`),
  replacePaperPdf: async (paperId, file) => {
    const form = new FormData();
    form.append('file', file, file.name);
    const r = await fetch(`/api/papers/${paperId}/pdf`, {
      method: 'POST',
      body: form,
    });
    if (!r.ok) {
      const txt = await r.text();
      throw new Error(`${r.status}: ${txt}`);
    }
    return r.json();
  },
  uploadAttachment: async (paperId, file, { kind, title, description } = {}) => {
    const form = new FormData();
    form.append('file', file, file.name);
    form.append('kind', kind);
    if (title) form.append('title', title);
    if (description) form.append('description', description);
    const r = await fetch(`/api/papers/${paperId}/attachments`, {
      method: 'POST',
      body: form,
    });
    if (!r.ok) {
      const txt = await r.text();
      throw new Error(`${r.status}: ${txt}`);
    }
    return r.json();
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
  search: ({ q, type = null, limit = 50, authors = null } = {}) => {
    const body = { q, type, limit };
    if (authors != null) body.authors = authors;
    return request('POST', '/search', body);
  },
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
