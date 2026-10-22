import { expect, it } from 'vitest';
import { graphPreview, connectionGroups, readableLabel } from './graph-preview.js';

const paper = { id: 'p', type: 'paper', properties: {
  title: 'Seeing the world', year: 2024, journal: 'Vision Research',
  abstract: 'A long account of the visual system. '.repeat(30),
  pdf: { kind: 'file_ref', path: 'papers/pdfs/seeing 2024.pdf', content_hash: 'abc' },
} };
const pair = (id, type, source, target, name, position) => ({
  edge: { id, type, source, target, properties: { position } },
  node: { id: source === 'p' ? target : source, type: type === 'authored_by' ? 'author' : 'paper', properties: { name, title: name } },
});

it('previews paper metadata, ordered authors, a bounded excerpt and its local PDF', () => {
  const neighbors = [pair('a2', 'authored_by', 'p', 'b', 'B. Author', 1), pair('a1', 'authored_by', 'p', 'a', 'A. Author', 0)];
  const preview = graphPreview(paper, neighbors);
  expect(preview).toMatchObject({ title: 'Seeing the world', authors: ['A. Author', 'B. Author'],
    year: '2024', venue: 'Vision Research', pdfUrl: '/api/storage/papers/pdfs/seeing%202024.pdf?v=abc' });
  expect(preview.description.length).toBeLessThan(400);
  expect(preview.description.endsWith('…')).toBe(true);
  expect(graphPreview(paper, [...neighbors, pair('a3', 'authored_by', 'p', 'a', 'A. Author', 0)]).authors).toEqual(['A. Author', 'B. Author']);
});

it('omits missing or non-text metadata and never fabricates a PDF link', () => {
  expect(graphPreview({ id: 'p', type: 'paper', properties: { title: 'Partial', abstract: { unexpected: true }, pdf: { path: '../elsewhere' } } }, [])).toEqual({
    title: 'Partial', authors: [], year: '', venue: '', description: '', pdfUrl: null,
  });
  expect(graphPreview({ id: 'x', type: 'unexpected', properties: { name: 'Signal', description: 'Readable context', year: { bad: 1 } } }, [])).toMatchObject({
    title: 'Signal', description: 'Readable context', year: '', authors: [], pdfUrl: null,
  });
  expect(graphPreview({ id: 'x', type: 'other', properties: { title: { bad: 1 }, description: ['not prose'] } }, []).title).toBe('other');
  expect(readableLabel({ type: 'other', properties: { name: { bad: 1 }, title: 'Readable' } }, 'name')).toBe('Readable');
});

it('groups directed relationships, deduplicates parallel edges and keeps truthful counts with reveal-more', () => {
  const neighbors = [
    pair('a1', 'authored_by', 'p', 'a', 'A', 0),
    pair('c1', 'cites', 'p', 'q', 'Quoted'), pair('c2', 'cites', 'p', 'q', 'Quoted'),
    pair('c3', 'cites', 'r', 'p', 'Citing'), pair('c4', 'cites', 'p', 's', 'Another'),
    pair('n1', 'note_of', 'note', 'p', 'Note'),
  ];
  const first = connectionGroups(neighbors, 'p', 1);
  expect(first.total).toBe(4); // distinct neighbors, not edge instances; authors appear above
  expect(first.remaining).toBe(3);
  expect(first.groups.map(({ label, count, edges }) => [label, count, edges])).toEqual([
    ['Cites', 2, 3], ['Cited by', 1, 1], ['Note of · incoming', 1, 1],
  ]);
  expect(first.groups.flatMap((g) => g.entries).map((entry) => [entry.node.id, entry.edges])).toEqual([['q', 2]]);
  expect(connectionGroups(neighbors, 'p', 10).groups.flatMap((g) => g.entries).map((e) => e.node.id)).toEqual(['q', 's', 'r', 'note']);
});
