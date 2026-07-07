// Central markdown → sanitized-HTML pipeline shared by every rendering surface
// (notes, paper scratchpads). Kept as a plain module so it is unit-testable
// without a Svelte/DOM harness.
//
// Pipeline: marked (gfm + breaks) with a KaTeX extension for $…$/$$…$$ math,
// then DOMPurify. The KaTeX extension registers its tokenizers ahead of
// marked's emphasis pass, so `_` inside math stays a subscript instead of
// colliding with markdown emphasis.
//
// KaTeX runs in `output: 'html'` mode (no MathML) to keep the sanitizer surface
// small: the output is plain <span> with class/style, which DOMPurify's default
// allowlist preserves. Internal links like [x](/nodes/<uuid>) survive as-is.
//
// `nonStandard: true` matches Obsidian/auto-render behavior: a closing `$`
// bounded by punctuation or an adjacent math span (e.g. `$x$;`, `$a$–$b$`,
// `$y$)`) is still a delimiter. The standard rule rejects those and swallows
// the next span — which broke 7 equations in real notes. Tradeoff: a bare `$`
// in prose (currency) would parse as math, but these notes carry math, not
// prices.

import { marked } from 'marked';
import markedKatex from 'marked-katex-extension';
import DOMPurify from 'dompurify';

marked.setOptions({ gfm: true, breaks: true });
marked.use(markedKatex({ throwOnError: false, output: 'html', nonStandard: true }));

export function renderMarkdown(source = '') {
  if (!source) return '';
  return DOMPurify.sanitize(marked.parse(source));
}
