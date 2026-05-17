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
    color: #52525b; border-radius: 3px;
  }
  .trigger:hover { background: #f4f4f5; }
  .menu {
    position: absolute; right: 0; top: 100%;
    min-width: 8rem; background: white;
    border: 1px solid #d4d4d8; border-radius: 4px;
    box-shadow: 0 2px 8px rgba(0,0,0,0.08);
    z-index: 10; padding: 0.25rem 0;
  }
  .menu button {
    display: block; width: 100%; text-align: left;
    background: none; border: none; cursor: pointer;
    padding: 0.35rem 0.75rem; font-size: 0.9rem; color: #18181b;
  }
  .menu button:hover { background: #f4f4f5; }
  .menu button.danger { color: #b91c1c; }
  .menu button.danger:hover { background: #fef2f2; }
</style>
