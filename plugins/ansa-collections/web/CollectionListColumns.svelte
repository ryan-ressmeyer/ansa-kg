<script>
  export let nodes = [];
</script>

<table class="rows">
  <thead>
    <tr>
      <th>name</th>
      <th>kind</th>
      <th>status</th>
      <th>updated</th>
    </tr>
  </thead>
  <tbody>
    {#each nodes as n}
      <tr>
        <td class="primary">
          <a href="/collections/{n.id}">{n.properties?.name ?? n.id.slice(0, 8)}</a>
          <div class="sub">
            {#if n.properties?.kind}<span class="chip">{n.properties.kind}</span>{/if}
            {#if n.properties?.status}<span>{n.properties.status}</span>{/if}
          </div>
        </td>
        <td>{#if n.properties?.kind}<span class="chip">{n.properties.kind}</span>{/if}</td>
        <td>{n.properties?.status ?? ''}</td>
        <td>{n.updated_at ? new Date(n.updated_at).toLocaleString() : ''}</td>
      </tr>
    {/each}
  </tbody>
</table>

<style>
  .chip { background: var(--line); padding: 0.05rem 0.4rem; border-radius: 3px; font-size: 0.75rem; }
</style>
