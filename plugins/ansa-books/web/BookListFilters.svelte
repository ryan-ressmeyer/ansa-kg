<script>
  export let state = {};
  let yearMin = '';
  let yearMax = '';
  let publisher = '';
  let language = '';
  let hasPdf = false;
  let textStatus = '';

  $: {
    const low = yearMin === '' ? null : Number(yearMin);
    const high = yearMax === '' ? null : Number(yearMax);
    const press = publisher.trim().toLowerCase();
    const lang = language.trim().toLowerCase();
    state = {
      predicate(node) {
        const p = node.properties || {};
        if (low != null && (p.year ?? -Infinity) < low) return false;
        if (high != null && (p.year ?? Infinity) > high) return false;
        if (press && !(p.publisher || '').toLowerCase().includes(press)) return false;
        if (lang && (p.language || '').toLowerCase() !== lang) return false;
        if (hasPdf && !p.pdf) return false;
        if (textStatus && p.text_status !== textStatus) return false;
        return true;
      },
    };
  }
</script>

<div class="filters">
  <label>Year <input type="number" placeholder="min" bind:value={yearMin} />–<input type="number" placeholder="max" bind:value={yearMax} /></label>
  <label>Publisher <input bind:value={publisher} placeholder="contains…" /></label>
  <label>Language <input bind:value={language} placeholder="eng" /></label>
  <label>Text <select bind:value={textStatus}><option value="">any</option><option>pending</option><option>running</option><option>done</option><option>extracted-text</option></select></label>
  <label><input type="checkbox" bind:checked={hasPdf} /> has PDF</label>
</div>

<style>
  .filters { display: flex; gap: 1rem; flex-wrap: wrap; align-items: center; font-size: .9rem; }
  input[type="number"] { width: 5rem; margin: 0 .2rem; }
  input { max-width: 11rem; }
</style>
