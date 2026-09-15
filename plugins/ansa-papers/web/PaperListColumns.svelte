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

<table class="rows">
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
        <td class="primary">
          <a href="/nodes/{n.id}">{n.properties?.title ?? n.id.slice(0, 8)}</a>
          <div class="sub">
            {#if n.properties?.citekey}<code>{n.properties.citekey}</code>{/if}
            {#if n.properties?.year}<span>{n.properties.year}</span>{/if}
            {#if n.properties?.pdf}<span>PDF ✓</span>{/if}
          </div>
        </td>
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
  .select-col { width: 1.5rem; }
  .actions-col { width: 2rem; text-align: right; }
</style>
