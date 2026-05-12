<script>
  export let nodes = [];
</script>

<table>
  <thead>
    <tr>
      <th>title</th>
      <th>tags</th>
      <th>updated</th>
    </tr>
  </thead>
  <tbody>
    {#each nodes as n}
      <tr>
        <td><a href="/notes/{n.id}">{n.properties?.title ?? n.id.slice(0, 8)}</a></td>
        <td>
          {#each (n.properties?.tags ?? []) as t}
            <span class="tag">{t}</span>
          {/each}
        </td>
        <td>{n.updated_at ? new Date(n.updated_at).toLocaleString() : ''}</td>
      </tr>
    {/each}
  </tbody>
</table>

<style>
  table { width: 100%; border-collapse: collapse; }
  th, td { text-align: left; padding: 0.4rem 0.6rem; border-bottom: 1px solid #e4e4e7; font-size: 0.9rem; vertical-align: top; }
  th { background: #f4f4f5; }
  .tag { display: inline-block; background: #e4e4e7; padding: 0.05rem 0.4rem; border-radius: 3px; margin-right: 0.25rem; font-size: 0.8rem; }
</style>
