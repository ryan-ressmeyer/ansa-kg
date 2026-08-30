<script>
  import RowActions from '../../../web/src/lib/RowActions.svelte';

  export let nodes = [];
  export let selected = new Set();
  export let toggleSelected = () => {};
  export let toggleAll = () => {};
  export let allSelected = false;
  export let rowActions = () => [];
</script>

<table>
  <thead><tr>
    <th class="select"><input type="checkbox" checked={allSelected} on:change={toggleAll} /></th>
    <th>year</th><th>title</th><th>edition</th><th>publisher</th><th>ISBN</th><th>text</th><th></th>
  </tr></thead>
  <tbody>
    {#each nodes as node}
      {@const p = node.properties || {}}
      <tr>
        <td class="select"><input type="checkbox" checked={selected.has(node.id)} on:change={() => toggleSelected(node.id)} /></td>
        <td>{p.year ?? ''}</td>
        <td><a href="/nodes/{node.id}">{p.title || node.id.slice(0, 8)}</a></td>
        <td>{p.edition || ''}</td>
        <td>{p.publisher || ''}</td>
        <td><code>{p.isbn_13 || p.isbn_10 || ''}</code></td>
        <td>{p.text_status || (p.pdf ? 'pending' : '')}</td>
        <td><RowActions actions={rowActions(node)} /></td>
      </tr>
    {/each}
  </tbody>
</table>

<style>
  table { width: 100%; border-collapse: collapse; }
  th, td { text-align: left; padding: .4rem .6rem; border-bottom: 1px solid #e4e4e7; font-size: .9rem; }
  th { background: #f4f4f5; }
  .select { width: 1.5rem; }
  code { font-size: .8rem; }
</style>
