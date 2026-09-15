<script>
  export let nodes = [];
</script>

<table class="rows">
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
        <td class="primary">
          <a href="/notes/{n.id}">{n.properties?.title ?? n.id.slice(0, 8)}</a>
          <div class="sub">
            {#if (n.properties?.tags ?? []).length}<span>{#each (n.properties?.tags ?? []) as t}<span class="tag">{t}</span>{/each}</span>{/if}
            {#if n.updated_at}<span>{new Date(n.updated_at).toLocaleDateString()}</span>{/if}
          </div>
        </td>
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
  .tag { display: inline-block; background: var(--line); padding: 0.05rem 0.4rem; border-radius: 3px; margin-right: 0.25rem; font-size: 0.8rem; }
</style>
