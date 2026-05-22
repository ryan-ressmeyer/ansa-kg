<script>
  import { page } from '$app/stores';
  import { api } from '$lib/api.js';
  import { loadNavEntries } from '$lib/slots.js';
  import { onMount } from 'svelte';

  // Host-owned built-ins. `kind` controls the leading glyph (◉ graph / ☰ list).
  const builtins = [
    { path: '/',      label: 'Graph', kind: 'graph', order: 10 },
    { path: '/nodes', label: 'List',  kind: 'list',  order: 20 },
  ];

  const entries = [...builtins, ...loadNavEntries()].sort((a, b) => a.order - b.order);

  function isActive(path, current) {
    if (path === '/') return current === '/';
    return current === path || current.startsWith(path + '/');
  }

  let views = [];
  onMount(async () => {
    views = await api.listViews();
  });
</script>

<div class="app">
  <aside>
    <h1>
      <img src="/ansa-logo.svg" alt="" />
      <span>ansa-kg</span>
    </h1>
    <nav>
      {#each entries as e}
        <a href={e.path} class:active={isActive(e.path, $page.url.pathname)}>
          <span class="kind" class:graph={e.kind === 'graph'} class:list={e.kind === 'list'}>
            {e.kind === 'graph' ? '◉' : '☰'}
          </span>
          {e.label}
        </a>
      {/each}
    </nav>
    <h2>Saved views</h2>
    {#if views.length === 0}
      <p class="muted">No saved views yet.</p>
    {:else}
      <ul>
        {#each views as v}
          <li>{v.name}</li>
        {/each}
      </ul>
    {/if}
  </aside>
  <main>
    <slot />
  </main>
</div>

<style>
  :global(body) { margin: 0; font-family: ui-sans-serif, system-ui, sans-serif; }
  .app { display: grid; grid-template-columns: 220px 1fr; height: 100vh; }
  aside { overflow: auto; background: #f4f4f5; border-right: 1px solid #e4e4e7; padding: 1rem; }
  aside h1 { font-size: 1.1rem; margin: 0 0 1rem; display: flex; align-items: center; gap: 0.5rem; }
  aside h1 img { height: 1.6rem; width: auto; display: block; }
  aside h2 { font-size: 0.85rem; text-transform: uppercase; color: #71717a; margin: 1.5rem 0 0.5rem; }
  nav { display: flex; flex-direction: column; gap: 0.25rem; }
  nav a {
    color: #18181b; text-decoration: none;
    padding: 0.25rem 0.5rem; border-radius: 4px;
    display: flex; align-items: center; gap: 0.5rem;
  }
  nav a.active { background: #e4e4e7; }
  .kind { font-size: 0.85rem; width: 1rem; text-align: center; display: inline-block; }
  .kind.graph { color: #2563eb; }
  .kind.list  { color: #71717a; }
  .muted { color: #71717a; font-size: 0.85rem; }
  ul { padding-left: 1.25rem; margin: 0.5rem 0; }
  main { padding: 1.5rem; overflow: auto; }
</style>
