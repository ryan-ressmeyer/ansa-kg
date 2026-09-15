<script>
  import { createEventDispatcher, onDestroy } from 'svelte';

  // `actions` is an array of { label, run, danger? }. Each row passes its own.
  export let actions = [];

  const dispatch = createEventDispatcher();
  let open = false;
  let menuEl;

  function toggle(e) {
    e.stopPropagation();
    open = !open;
  }

  function pick(action) {
    open = false;
    action.run();
  }

  function onDocClick(e) {
    if (open && menuEl && !menuEl.contains(e.target)) open = false;
  }

  if (typeof document !== 'undefined') {
    document.addEventListener('click', onDocClick);
    onDestroy(() => document.removeEventListener('click', onDocClick));
  }
</script>

<span class="row-actions" bind:this={menuEl}>
  <button type="button" class="trigger" on:click={toggle} aria-label="Row actions">⋯</button>
  {#if open}
    <div class="menu" role="menu">
      {#each actions as a}
        <button
          type="button"
          role="menuitem"
          class:danger={a.danger}
          on:click={() => pick(a)}
        >{a.label}</button>
      {/each}
    </div>
  {/if}
</span>

<style>
  .row-actions { position: relative; display: inline-block; }
  .trigger {
    background: none; border: none; cursor: pointer;
    padding: 0.1rem 0.4rem; font-size: 1.1rem; line-height: 1;
    color: var(--ink-2); border-radius: 3px;
  }
  .trigger:hover { background: var(--surface-2); }
  .menu {
    position: absolute; right: 0; top: 100%;
    min-width: 8rem; background: var(--surface);
    border: 1px solid var(--border); border-radius: 4px;
    box-shadow: var(--shadow);
    z-index: 10; padding: 0.25rem 0;
  }
  .menu button {
    display: block; width: 100%; text-align: left;
    background: none; border: none; cursor: pointer;
    padding: 0.35rem 0.75rem; font-size: 0.9rem; color: var(--ink);
  }
  .menu button:hover { background: var(--surface-2); }
  .menu button.danger { color: var(--danger); }
  .menu button.danger:hover { background: var(--danger-soft); }
</style>
