<script>
  export let nodes = [];
</script>

<table>
  <thead>
    <tr>
      <th>year</th>
      <th>title</th>
      <th>doi</th>
      <th>pdf</th>
    </tr>
  </thead>
  <tbody>
    {#each nodes as n}
      <tr>
        <td>{n.properties?.year ?? ''}</td>
        <td><a href="/nodes/{n.id}">{n.properties?.title ?? n.id.slice(0, 8)}</a></td>
        <td>
          {#if n.properties?.doi}
            <a href="https://doi.org/{n.properties.doi}" target="_blank" rel="noopener">{n.properties.doi}</a>
          {/if}
        </td>
        <td>{n.properties?.pdf ? '✓' : ''}</td>
      </tr>
    {/each}
  </tbody>
</table>

<style>
  table { width: 100%; border-collapse: collapse; }
  th, td { text-align: left; padding: 0.4rem 0.6rem; border-bottom: 1px solid #e4e4e7; font-size: 0.9rem; vertical-align: top; }
  th { background: #f4f4f5; }
</style>
