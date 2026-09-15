<script>
  import RowActions from '../../../web/src/lib/RowActions.svelte';

  export let nodes = [];
  export let selected = new Set();
  export let toggleSelected = () => {};
  export let toggleAll = () => {};
  export let allSelected = false;
  export let rowActions = () => [];
</script>

<table class="rows">
  <thead><tr>
    <th class="select-col"><input type="checkbox" checked={allSelected} on:change={toggleAll} /></th>
    <th>year</th><th>title</th><th>edition</th><th>publisher</th><th>ISBN</th><th>text</th><th></th>
  </tr></thead>
  <tbody>
    {#each nodes as node}
      {@const p = node.properties || {}}
      <tr>
        <td class="select-col"><input type="checkbox" checked={selected.has(node.id)} on:change={() => toggleSelected(node.id)} /></td>
        <td>{p.year ?? ''}</td>
        <td class="primary">
          <a href="/nodes/{node.id}">{p.title || node.id.slice(0, 8)}</a>
          <div class="sub">
            {#if p.year}<span>{p.year}</span>{/if}
            {#if p.publisher}<span>{p.publisher}</span>{/if}
            {#if p.text_status}<span>{p.text_status}</span>{/if}
          </div>
        </td>
        <td>{p.edition || ''}</td>
        <td>{p.publisher || ''}</td>
        <td><code>{p.isbn_13 || p.isbn_10 || ''}</code></td>
        <td>{p.text_status || (p.pdf ? 'pending' : '')}</td>
        <td class="actions-col"><RowActions actions={rowActions(node)} /></td>
      </tr>
    {/each}
  </tbody>
</table>

<style>
  .select-col { width: 1.5rem; }
  .actions-col { width: 2rem; text-align: right; }
</style>
