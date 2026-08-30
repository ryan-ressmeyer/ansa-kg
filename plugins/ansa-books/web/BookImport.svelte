<script>
  import { goto } from '$app/navigation';

  let dialog;
  let mode = 'pdf';
  let fileInput;
  let isbn = '';
  let busy = false;
  let error = '';

  function open() { error = ''; dialog?.showModal(); }

  async function submit() {
    busy = true;
    error = '';
    try {
      const form = new FormData();
      if (mode === 'isbn') {
        if (!isbn.trim()) throw new Error('Enter an ISBN.');
        form.append('isbn', isbn.trim());
      } else {
        const file = fileInput?.files?.[0];
        if (!file) throw new Error(`Choose a ${mode === 'pdf' ? 'PDF' : 'BibTeX'} file.`);
        form.append(mode === 'pdf' ? 'pdf' : 'bib', file, file.name);
      }
      const response = await fetch('/api/books/import', { method: 'POST', body: form });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || response.statusText);
      const id = body.book_ids?.[0];
      if (!id) throw new Error(body.skipped?.[0] || 'No book imported.');
      dialog.close();
      goto(`/nodes/${id}`);
    } catch (e) {
      error = String(e.message || e);
    } finally {
      busy = false;
    }
  }
</script>

<button on:click={open}>+ Import book</button>
<dialog bind:this={dialog}>
  <h3>Import book edition</h3>
  <div class="modes">
    <label><input type="radio" bind:group={mode} value="pdf" /> PDF</label>
    <label><input type="radio" bind:group={mode} value="isbn" /> ISBN</label>
    <label><input type="radio" bind:group={mode} value="bib" /> BibTeX</label>
  </div>
  {#if mode === 'isbn'}
    <label>ISBN <input bind:value={isbn} placeholder="9780070242548" /></label>
  {:else}
    <input bind:this={fileInput} type="file" accept={mode === 'pdf' ? 'application/pdf' : '.bib,application/x-bibtex'} />
  {/if}
  {#if error}<p class="err">{error}</p>{/if}
  <div class="actions">
    <button on:click={submit} disabled={busy}>{busy ? 'Importing…' : 'Import'}</button>
    <button on:click={() => dialog.close()} disabled={busy}>Cancel</button>
  </div>
</dialog>

<style>
  dialog { min-width: 24rem; max-width: 90vw; border: 1px solid #d4d4d8; border-radius: 6px; padding: 1.2rem; }
  .modes, .actions { display: flex; gap: .8rem; margin: .8rem 0; }
  .err { color: #b91c1c; }
  label { display: block; margin: .8rem 0; }
</style>
