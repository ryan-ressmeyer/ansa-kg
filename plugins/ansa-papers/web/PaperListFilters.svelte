<script>
  // Two-way bound filter state. The list page calls `state.predicate(node)`
  // to filter rows after fetching. We rebuild the predicate whenever any
  // input changes.
  export let state = {};

  let yearMin = '';
  let yearMax = '';
  let hasPdf = false;
  let journal = '';

  $: {
    const yMin = yearMin === '' ? null : parseInt(yearMin, 10);
    const yMax = yearMax === '' ? null : parseInt(yearMax, 10);
    const j = journal.trim().toLowerCase();
    state = {
      yearMin: yMin, yearMax: yMax, hasPdf, journal: j,
      predicate(n) {
        const p = n.properties || {};
        if (yMin != null && (p.year ?? -Infinity) < yMin) return false;
        if (yMax != null && (p.year ?? Infinity) > yMax) return false;
        if (hasPdf && !p.pdf) return false;
        if (j && !(p.journal || '').toLowerCase().includes(j)) return false;
        return true;
      },
    };
  }
</script>

<div class="filters">
  <label>Year:
    <input type="number" placeholder="min" bind:value={yearMin} class="num" />
    –
    <input type="number" placeholder="max" bind:value={yearMax} class="num" />
  </label>
  <label>Journal:
    <input type="text" placeholder="contains..." bind:value={journal} />
  </label>
  <label class="ck">
    <input type="checkbox" bind:checked={hasPdf} />
    has PDF
  </label>
</div>

<style>
  .filters { display: flex; gap: 1rem; flex-wrap: wrap; align-items: center; font-size: 0.9rem; }
  .num { width: 5rem; }
  input[type="text"] { width: 14rem; }
  .ck { display: inline-flex; align-items: center; gap: 0.3rem; }
</style>
