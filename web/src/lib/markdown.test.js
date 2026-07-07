import { describe, it, expect } from 'vitest';
import { renderMarkdown } from './markdown.js';

describe('renderMarkdown — LaTeX', () => {
  it('renders inline $…$ math as KaTeX, not literal dollar source', () => {
    const html = renderMarkdown('The mean rate is $\\bar r$ over the window.');
    expect(html).toContain('katex');
    expect(html).not.toContain('$');
    expect(html).toContain('The mean rate is');
  });

  it('renders display $$…$$ math as a KaTeX display block', () => {
    const src = '$$I_{\\text{spike}} = \\left\\langle \\frac{r}{\\bar r}\\log_2\\frac{r}{\\bar r}\\right\\rangle$$';
    const html = renderMarkdown(src);
    expect(html).toContain('katex-display');
    expect(html).not.toContain('$$');
  });

  it('preserves underscores inside math as subscripts (no emphasis collision)', () => {
    // Outside math, `r_t_x` would tempt marked into an <em>. Inside $…$ it must
    // stay a subscript rendered by KaTeX.
    const html = renderMarkdown('rate $r_t$ at time t');
    expect(html).toContain('katex');
    expect(html).not.toContain('<em>');
  });

  it('still renders ordinary markdown emphasis outside math', () => {
    const html = renderMarkdown('this is *important* text');
    expect(html).toContain('<em>important</em>');
  });

  it('handles a closing $ bounded by punctuation without swallowing the next span', () => {
    // Real fixture patterns: `$x$;`, `$a$–$b$`, `$y$)`. The closing delimiter is
    // adjacent to punctuation and must not run on to the following math span.
    const html = renderMarkdown('here $p(t)=1/T$; and range $0.89$–$0.91$ done');
    expect(html).not.toContain('katex-error');
    expect(html).toContain('katex');
  });
});

describe('renderMarkdown — node links & sanitizing', () => {
  it('keeps internal node links as working anchors', () => {
    const html = renderMarkdown('see [Brenner & Bialek 2000](/nodes/019f3df3-4042-71b1-8def-6ee398d8f136)');
    expect(html).toContain('href="/nodes/019f3df3-4042-71b1-8def-6ee398d8f136"');
    expect(html).toContain('Brenner');
  });

  it('strips script tags (XSS) while leaving prose intact', () => {
    const html = renderMarkdown('hello <script>alert(1)</script> world');
    expect(html).not.toContain('<script>');
    expect(html).toContain('hello');
    expect(html).toContain('world');
  });
});
