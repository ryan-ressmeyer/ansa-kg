<script>
  export let state = {};
  let kindFilter = '';
  let statusFilter = '';

  $: {
    const k = kindFilter.trim().toLowerCase();
    const s = statusFilter.trim().toLowerCase();
    state = {
      kind: k,
      status: s,
      predicate(n) {
        const props = n.properties ?? {};
        if (k && (props.kind ?? '').toLowerCase() !== k) return false;
        if (s && (props.status ?? '').toLowerCase() !== s) return false;
        return true;
      },
    };
  }
</script>

<div class="filters">
  <label>Kind:
    <input type="text" placeholder="exact match" bind:value={kindFilter} />
  </label>
  <label>Status:
    <input type="text" placeholder="exact match" bind:value={statusFilter} />
  </label>
</div>

<style>
  .filters { display: flex; gap: 1rem; align-items: center; font-size: 0.9rem; }
  input[type="text"] { width: 12rem; }
</style>
