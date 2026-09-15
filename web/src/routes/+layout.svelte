<script>
  import { page } from '$app/stores';
  import { afterNavigate } from '$app/navigation';
  import { loadNavEntries } from '$lib/slots.js';
  import { onMount } from 'svelte';
  import '../app.css';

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

  // Two independent shell states:
  //   drawerOpen    — phone layout, sidebar slides in over the page
  //   railCollapsed — desktop layout, sidebar shrinks to an icon rail
  // The CSS breakpoint decides which one is in effect; the other is ignored.
  let drawerOpen = false;
  let railCollapsed = false;

  const RAIL_KEY = 'ansa.rail';
  onMount(() => {
    try { railCollapsed = localStorage.getItem(RAIL_KEY) === 'collapsed'; } catch {}
  });
  function toggleRail() {
    railCollapsed = !railCollapsed;
    try { localStorage.setItem(RAIL_KEY, railCollapsed ? 'collapsed' : 'open'); } catch {}
  }

  afterNavigate(() => { drawerOpen = false; });
  function onKey(e) {
    if (e.key === 'Escape') drawerOpen = false;
  }

  $: current = entries.find((e) => isActive(e.path, $page.url.pathname));
  $: currentLabel = current?.label ?? 'ansa-kg';
</script>

<svelte:window on:keydown={onKey} />

<div class="app" class:rail={railCollapsed} class:drawer-open={drawerOpen}>
  <header class="topbar">
    <button
      type="button"
      class="menu"
      aria-label="Open navigation"
      aria-expanded={drawerOpen}
      on:click={() => (drawerOpen = true)}
    >☰</button>
    <a href="/" class="brand" aria-label="Graph">
      <img src="/ansa-logo.svg" alt="" />
    </a>
    <span class="current">{currentLabel}</span>
  </header>

  {#if drawerOpen}
    <div class="backdrop" role="presentation" on:click={() => (drawerOpen = false)}></div>
  {/if}

  <aside>
    <h1>
      <img src="/ansa-logo.svg" alt="" />
      <span class="wordmark">ansa-kg</span>
      <button
        type="button"
        class="collapse"
        on:click={toggleRail}
        title={railCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
        aria-label={railCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
      >{railCollapsed ? '»' : '«'}</button>
    </h1>
    <nav aria-label="Primary">
      {#each entries as e}
        <a
          href={e.path}
          class:active={isActive(e.path, $page.url.pathname)}
          title={e.label}
        >
          <span class="kind" class:graph={e.kind === 'graph'} class:list={e.kind === 'list'}>
            {e.kind === 'graph' ? '◉' : '☰'}
          </span>
          <span class="initial" aria-hidden="true">{e.label.slice(0, 1)}</span>
          <span class="label">{e.label}</span>
        </a>
      {/each}
    </nav>
  </aside>

  <main>
    <slot />
  </main>
</div>

<style>
  /* ---- desktop: sidebar + main ------------------------------------------ */
  .app {
    display: grid;
    grid-template-columns: 220px minmax(0, 1fr);
    height: 100vh;
    height: 100dvh;
    transition: grid-template-columns 0.15s ease;
  }
  .app.rail { grid-template-columns: 3.25rem minmax(0, 1fr); }

  .topbar { display: none; }
  .backdrop { display: none; }

  aside {
    overflow: auto;
    background: var(--surface-2);
    border-right: 1px solid var(--line);
    padding: 1rem 0.75rem;
    display: flex;
    flex-direction: column;
    gap: 1rem;
  }
  aside h1 {
    font-size: 1.1rem;
    margin: 0;
    display: flex;
    align-items: center;
    gap: 0.5rem;
    min-height: 1.6rem;
  }
  aside h1 img { height: 1.6rem; width: auto; display: block; flex: none; }
  .wordmark { flex: 1; white-space: nowrap; overflow: hidden; }
  .collapse {
    flex: none;
    border: 0; background: transparent; color: var(--muted);
    font: inherit; font-size: 1rem; line-height: 1; cursor: pointer;
    padding: 0.2rem 0.35rem; border-radius: 4px;
  }
  .collapse:hover { background: var(--surface-3); color: var(--ink); }

  nav { display: flex; flex-direction: column; gap: 0.25rem; }
  nav a {
    color: var(--ink); text-decoration: none;
    padding: 0.3rem 0.5rem; border-radius: 4px;
    display: flex; align-items: center; gap: 0.5rem;
    white-space: nowrap;
  }
  nav a:hover { background: var(--surface-3); }
  nav a.active { background: var(--surface-3); }
  .kind { font-size: 0.85rem; width: 1rem; text-align: center; display: inline-block; flex: none; }
  .kind.graph { color: var(--accent); }
  .kind.list  { color: var(--muted); }
  .initial { display: none; }

  /* icon rail: hide text, show a one-letter tile per entry */
  .rail aside { padding-inline: 0.5rem; }
  .rail .wordmark, .rail .label, .rail .kind { display: none; }
  .rail aside h1 { flex-direction: column; gap: 0.5rem; }
  .rail nav a { justify-content: center; padding: 0.35rem 0; }
  .rail .initial {
    display: grid; place-items: center;
    width: 1.75rem; height: 1.75rem; border-radius: 6px;
    font-size: 0.85rem; font-weight: 500; color: var(--ink-2);
  }
  .rail nav a.active .initial { background: var(--surface-3); color: var(--ink); }

  main { padding: 1.5rem; overflow: auto; min-width: 0; }

  /* ---- phone: top bar + off-canvas drawer -------------------------------- */
  @media (max-width: 767px) {
    .app, .app.rail {
      grid-template-columns: minmax(0, 1fr);
      grid-template-rows: auto minmax(0, 1fr);
    }

    .topbar {
      display: flex; align-items: center; gap: 0.6rem;
      padding: 0.5rem 0.75rem;
      padding-top: calc(0.5rem + env(safe-area-inset-top));
      background: var(--surface-2); border-bottom: 1px solid var(--line);
      position: sticky; top: 0; z-index: 10;
    }
    .menu {
      border: 0; background: transparent; font: inherit; font-size: 1.25rem;
      line-height: 1; padding: 0.3rem 0.45rem; border-radius: 6px; cursor: pointer;
      color: var(--ink);
    }
    .menu:hover { background: var(--surface-3); }
    .brand { display: flex; }
    .brand img { height: 1.4rem; width: auto; display: block; }
    .current { font-weight: 500; }

    .backdrop {
      display: block; position: fixed; inset: 0;
      background: var(--scrim); z-index: 20;
    }

    aside {
      position: fixed; top: 0; bottom: 0; left: 0;
      width: min(80vw, 280px);
      padding-top: calc(1rem + env(safe-area-inset-top));
      padding-bottom: calc(1rem + env(safe-area-inset-bottom));
      transform: translateX(-100%);
      visibility: hidden;
      transition: transform 0.2s ease, visibility 0.2s;
      z-index: 30;
      box-shadow: none;
    }
    .drawer-open aside {
      transform: none;
      visibility: visible;
      box-shadow: var(--shadow-lg);
    }

    /* rail state never applies on phones */
    .collapse { display: none; }
    .rail .wordmark, .rail .label, .rail .kind { display: inline; }
    .rail .initial { display: none; }
    .rail aside h1 { flex-direction: row; }
    .rail nav a { justify-content: flex-start; padding: 0.3rem 0.5rem; }

    nav a { padding: 0.55rem 0.6rem; font-size: 1.05rem; }

    main {
      padding: 1rem;
      padding-bottom: calc(1rem + env(safe-area-inset-bottom));
    }
  }

  @media (prefers-reduced-motion: reduce) {
    .app, aside { transition: none; }
  }
</style>
