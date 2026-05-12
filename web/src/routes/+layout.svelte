<script>
  import { page } from '$app/stores';
  import { api } from '$lib/api.js';
  import { onMount } from 'svelte';

  let views = [];
  onMount(async () => {
    views = await api.listViews();
  });
</script>

<div class="app">
  <aside>
    <h1>ansa-kg</h1>
    <nav>
      <a href="/" class:active={$page.url.pathname === '/'}>Graph</a>
      <a href="/nodes" class:active={$page.url.pathname.startsWith('/nodes')}>List</a>
      <a href="/notes" class:active={$page.url.pathname.startsWith('/notes')}>Notes</a>
      <a href="/collections" class:active={$page.url.pathname.startsWith('/collections')}>Collections</a>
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
  aside { overflow: auto; }
  aside { background: #f4f4f5; border-right: 1px solid #e4e4e7; padding: 1rem; }
  aside h1 { font-size: 1.1rem; margin: 0 0 1rem; }
  aside h2 { font-size: 0.85rem; text-transform: uppercase; color: #71717a; margin: 1.5rem 0 0.5rem; }
  nav { display: flex; flex-direction: column; gap: 0.25rem; }
  nav a { color: #18181b; text-decoration: none; padding: 0.25rem 0.5rem; border-radius: 4px; }
  nav a.active { background: #e4e4e7; }
  .muted { color: #71717a; font-size: 0.85rem; }
  main { padding: 1.5rem; overflow: auto; }
</style>
