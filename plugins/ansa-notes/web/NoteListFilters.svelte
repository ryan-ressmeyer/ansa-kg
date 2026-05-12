<script>
  export let state = {};
  let tagFilter = '';

  $: {
    const t = tagFilter.trim().toLowerCase();
    state = {
      tag: t,
      predicate(n) {
        if (!t) return true;
        const tags = (n.properties?.tags ?? []).map((x) => String(x).toLowerCase());
        return tags.some((x) => x.includes(t));
      },
    };
  }
</script>

<div class="filters">
  <label>Tag:
    <input type="text" placeholder="contains..." bind:value={tagFilter} />
  </label>
</div>

<style>
  .filters { display: flex; gap: 1rem; align-items: center; font-size: 0.9rem; }
  input[type="text"] { width: 14rem; }
</style>
