<script>
  import 'katex/dist/katex.min.css';
  import { renderMarkdown } from './markdown.js';

  export let source = '';

  $: html = renderMarkdown(source);
</script>

{#if source}
  <div class="prose">{@html html}</div>
{:else}
  <div class="prose empty">(empty)</div>
{/if}

<style>
  .prose {
    line-height: 1.55;
    color: #18181b;
    word-wrap: break-word;
  }
  .prose.empty { color: #a1a1aa; font-style: italic; }
  .prose :global(h1),
  .prose :global(h2),
  .prose :global(h3),
  .prose :global(h4) {
    margin: 1.1em 0 0.4em;
    line-height: 1.25;
  }
  .prose :global(h1) { font-size: 1.4rem; }
  .prose :global(h2) { font-size: 1.2rem; }
  .prose :global(h3) { font-size: 1.05rem; }
  .prose :global(h4) { font-size: 0.95rem; }
  .prose :global(p) { margin: 0.5em 0; }
  .prose :global(ul),
  .prose :global(ol) { margin: 0.4em 0; padding-left: 1.5em; }
  .prose :global(li) { margin: 0.15em 0; }
  .prose :global(a) { color: #2563eb; }
  .prose :global(code) {
    background: #f4f4f5;
    padding: 0.05em 0.3em;
    border-radius: 3px;
    font-size: 0.9em;
  }
  .prose :global(pre) {
    background: #f4f4f5;
    padding: 0.7em 0.9em;
    border-radius: 4px;
    overflow-x: auto;
    font-size: 0.85rem;
    line-height: 1.45;
  }
  .prose :global(pre code) {
    background: none;
    padding: 0;
  }
  .prose :global(blockquote) {
    border-left: 3px solid #d4d4d8;
    margin: 0.6em 0;
    padding: 0.1em 0.9em;
    color: #52525b;
  }
  .prose :global(table) {
    border-collapse: collapse;
    margin: 0.6em 0;
    font-size: 0.9rem;
  }
  .prose :global(th),
  .prose :global(td) {
    border: 1px solid #e4e4e7;
    padding: 0.3em 0.55em;
    text-align: left;
  }
  .prose :global(th) { background: #fafafa; }
  .prose :global(hr) {
    border: 0;
    border-top: 1px solid #e4e4e7;
    margin: 1em 0;
  }
  .prose :global(img) { max-width: 100%; }
  /* Wide display equations scroll inside their own box rather than
     overflowing the page. */
  .prose :global(.katex-display) {
    overflow-x: auto;
    overflow-y: hidden;
    padding: 0.2em 0;
  }
</style>
