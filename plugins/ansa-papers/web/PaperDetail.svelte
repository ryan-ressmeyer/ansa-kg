<script>
  export let node;       // paper node from /nodes/{id}
  export let neighbors;  // result of /nodes/{id}/neighbors

  $: props = node?.properties ?? {};

  $: pdfUrl = props.pdf?.path ? '/storage/' + props.pdf.path : null;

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
</style>
