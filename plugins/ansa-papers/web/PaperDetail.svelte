<script>
  import { api } from '$lib/api.js';

  export let node;       // paper node from /nodes/{id}
  export let neighbors;  // result of /nodes/{id}/neighbors

  $: props = node?.properties ?? {};

  $: pdfUrl = props.pdf?.path ? '/api/storage/' + props.pdf.path : null;
  $: textUrl = props.text?.path ? '/api/storage/' + props.text.path : null;
  $: hasEmbedding = Array.isArray(props.embedding) && props.embedding.length > 0;

  let similar = [];
  let similarLoading = false;
  let similarError = null;

  async function loadSimilar() {
    similarLoading = true;
    similarError = null;
    try {
      const hits = await api.similar({ node_id: node.id, type: 'paper', limit: 10 });
      const records = await Promise.all(hits.map((h) => api.getNode(h.node_id)));
      similar = hits.map((h, i) => ({ ...h, node: records[i] }));
    } catch (e) {
      similarError = String(e.message || e);
    } finally {
      similarLoading = false;
    }
  }

  $: authoredEdges = (neighbors ?? [])
    .filter((n) => n.edge.type === 'authored_by')
    .sort((a, b) => (a.edge.properties?.position ?? 0) - (b.edge.properties?.position ?? 0));

  $: cites = (neighbors ?? []).filter(
    (n) => n.edge.type === 'cites' && n.edge.source === node.id
  );
  $: citedBy = (neighbors ?? []).filter(
    (n) => n.edge.type === 'cites' && n.edge.target === node.id
  );
</script>

<article class="paper">
  <header>
    <h1>{props.title || '(untitled)'}</h1>
    <p class="meta">
      {#if authoredEdges.length}
        {#each authoredEdges as a, i}{i > 0 ? ', ' : ''}<a href="/nodes/{a.node.id}">{a.node.properties?.name}</a>{/each}
      {/if}
      {#if props.year} · {props.year}{/if}
      {#if props.journal} · <em>{props.journal}</em>{/if}
    </p>
    <p class="ids">
      {#if props.doi}<span>DOI: <a href="https://doi.org/{props.doi}" target="_blank" rel="noopener">{props.doi}</a></span>{/if}
      {#if props.arxiv_id}<span>arXiv: <a href="https://arxiv.org/abs/{props.arxiv_id}" target="_blank" rel="noopener">{props.arxiv_id}</a></span>{/if}
      {#if props.citekey}<span>citekey: <code>{props.citekey}</code></span>{/if}
      <span>provenance: {node.provenance}</span>
      {#if props.text_status}<span>text: {props.text_status}</span>{/if}
      {#if hasEmbedding}<span>embed: {props.embedding_model || 'yes'} ({props.embedding.length}d)</span>{/if}
    </p>
    <p class="enrich">
      {#if textUrl}<a href={textUrl} target="_blank" rel="noopener">View plain text</a>{/if}
      {#if hasEmbedding}
        <button on:click={loadSimilar} disabled={similarLoading}>
          {similarLoading ? 'Finding…' : 'Find similar papers'}
        </button>
      {/if}
    </p>
  </header>

  {#if props.abstract}
    <section class="abstract">
      <h3>Abstract</h3>
      <p>{props.abstract}</p>
    </section>
  {/if}

  {#if pdfUrl}
    <section class="pdf">
      <h3>PDF</h3>
      <iframe src={pdfUrl} title="PDF"></iframe>
      <p class="dl"><a href={pdfUrl} target="_blank" rel="noopener">Open in new tab</a></p>
    </section>
  {/if}

  {#if similarError}<p class="err">Similar failed: {similarError}</p>{/if}
  {#if similar.length}
    <section class="similar">
      <h3>Similar papers</h3>
      <ul>
        {#each similar as s}
          <li>
            <a href="/nodes/{s.node.id}">{s.node.properties?.title || s.node_id.slice(0, 8)}</a>
            <span class="score">cos {s.score.toFixed(3)}</span>
          </li>
        {/each}
      </ul>
    </section>
  {/if}

  <section class="rels">
    <div>
      <h3>Cites ({cites.length})</h3>
      <ul>
        {#each cites as c}
          <li><a href="/nodes/{c.node.id}">{c.node.properties?.title || c.node.id.slice(0, 8)}</a></li>
        {/each}
      </ul>
    </div>
    <div>
      <h3>Cited by ({citedBy.length})</h3>
      <ul>
        {#each citedBy as c}
          <li><a href="/nodes/{c.node.id}">{c.node.properties?.title || c.node.id.slice(0, 8)}</a></li>
        {/each}
      </ul>
    </div>
  </section>
</article>

<style>
  .paper { max-width: 920px; }
  header h1 { margin: 0 0 0.25rem; }
  .meta { color: #3f3f46; margin: 0.25rem 0; }
  .ids { display: flex; gap: 1rem; flex-wrap: wrap; color: #71717a; font-size: 0.85rem; margin: 0.25rem 0 1rem; }
  .ids span { white-space: nowrap; }
  .abstract p { line-height: 1.5; }
  .pdf iframe { width: 100%; height: 70vh; border: 1px solid #e4e4e7; }
  .dl { font-size: 0.85rem; }
  .rels { display: grid; grid-template-columns: 1fr 1fr; gap: 1.5rem; margin-top: 1rem; }
  .rels ul { list-style: none; padding: 0; }
  .rels li { padding: 0.2rem 0; border-bottom: 1px solid #f4f4f5; }
  h3 { margin: 1rem 0 0.5rem; font-size: 1rem; }
  .enrich { display: flex; gap: 0.75rem; align-items: center; margin: 0.5rem 0; }
  .enrich button { padding: 0.25rem 0.6rem; font-size: 0.85rem; }
  .similar ul { list-style: none; padding: 0; }
  .similar li { padding: 0.2rem 0; display: flex; gap: 0.75rem; }
  .similar .score { color: #71717a; font-size: 0.8rem; }
  .err { color: #b91c1c; }
</style>
