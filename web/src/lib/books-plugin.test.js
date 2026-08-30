import { describe, expect, it } from 'vitest';

import { nodeStyles, pages, slots } from '../../../plugins/ansa-books/web/manifest.js';


describe('books web plugin', () => {
  it('registers book list, detail, filters, and import slots', () => {
    expect(slots.detail.book).toBeTypeOf('function');
    expect(slots['list-columns'].book).toBeTypeOf('function');
    expect(slots['list-filters'].book).toBeTypeOf('function');
    expect(slots['page-actions'].book).toBeTypeOf('function');
  });

  it('adds books navigation and graph styling', () => {
    expect(pages).toContainEqual({ path: '/books', label: 'Books', kind: 'list', order: 27 });
    expect(nodeStyles.book.labelProp).toBe('title');
  });
});
