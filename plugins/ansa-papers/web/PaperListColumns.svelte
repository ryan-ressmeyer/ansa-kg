<script>
  import RowActions from '../../../web/src/lib/RowActions.svelte';

  export let nodes = [];
  // Provided by the host nodes/+page.svelte. Optional so the slot still
  // renders if invoked elsewhere.
  export let selected = new Set();
  export let toggleSelected = () => {};
  export let toggleAll = () => {};
  export let allSelected = false;
  export let rowActions = () => [];
</script>

<table>
  <thead>
    <tr>
      <th class="select-col">
        <input type="checkbox" checked={allSelected} on:change={toggleAll} />
      </th>
      <th>year</th>
      <th>title</th>
      <th>doi</th>
      <th>pdf</th>
      <th class="actions-col"></th>
    </tr>
  </thead>
  <tbody>
    {#each nodes as n}
      <tr>
        <td class="select-col">
          <input
            type="checkbox"
            checked={selected.has(n.id)}
            on:change={() => toggleSelected(n.id)}
          />
        </td>
        <td>{n.properties?.year ?? ''}</td>
        <td><a href="/nodes/{n.id}">{n.properties?.title ?? n.id.slice(0, 8)}</a></td>
        <td>
          {#if n.properties?.doi}
            <a href="https://doi.org/{n.properties.doi}" target="_blank" rel="noopener">{n.properties.doi}</a>
          {/if}
        </td>
        <td>{n.properties?.pdf ? '✓' : ''}</td>
        <td class="actions-col"><RowActions actions={rowActions(n)} /></td>
      </tr>
    {/each}
  </tbody>
</table>

<style>
  table { width: 100%; border-collapse: collapse; }
  th, td { text-align: left; padding: 0.4rem 0.6rem; border-bottom: 1px solid #e4e4e7; font-size: 0.9rem; vertical-align: top; }
  th { background: #f4f4f5; }
  .select-col { width: 1.5rem; }
  .actions-col { width: 2rem; text-align: right; }
</style>
