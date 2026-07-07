<script>
  import { onDestroy, onMount } from 'svelte';
  import Markdown from './Markdown.svelte';

  export let value = '';
  export let onSave;                  // async (value) => void
  export let editing = false;
  export let placeholder = '';
  export let disabled = false;
  export let minHeight = '24rem';
  export let onUploadImage = null;    // async (File) => { url, filename }; enables paste/drop upload

  let textareaEl;
  let uploadStatus = null;            // string | null

  function insertAtCursor(snippet) {
    const el = textareaEl;
    const start = el ? el.selectionStart : value.length;
    const end = el ? el.selectionEnd : value.length;
    value = value.slice(0, start) + snippet + value.slice(end);
    scheduleSave();
    requestAnimationFrame(() => {
      if (!el) return;
      el.focus();
      const pos = start + snippet.length;
      el.setSelectionRange(pos, pos);
    });
  }

  async function uploadFiles(files) {
    const images = [...files].filter((f) => f.type.startsWith('image/'));
    if (!images.length) return;
    uploadStatus = `uploading ${images.length} image${images.length === 1 ? '' : 's'}…`;
    try {
      for (const file of images) {
        const { url, filename } = await onUploadImage(file);
        insertAtCursor(`\n![${filename}](${url})\n`);
      }
      uploadStatus = null;
    } catch (e) {
      uploadStatus = `upload failed: ${String(e.message || e)}`;
    }
  }

  function onPaste(e) {
    if (!onUploadImage || !e.clipboardData?.files?.length) return;
    const hasImage = [...e.clipboardData.files].some((f) => f.type.startsWith('image/'));
    if (!hasImage) return;
    e.preventDefault();
    uploadFiles(e.clipboardData.files);
  }

  function onDrop(e) {
    if (!onUploadImage || !e.dataTransfer?.files?.length) return;
    e.preventDefault();
    uploadFiles(e.dataTransfer.files);
  }

  function onDragOver(e) {
    if (onUploadImage) e.preventDefault();
  }

  // status: 'idle' | 'typing' | 'saving' | 'saved' | 'error'
  let status = 'idle';
  let errorMsg = null;
  let lastSaved = value;
  let timer = null;
  let inflight = null;

  const DEBOUNCE_MS = 1500;

  function scheduleSave() {
    if (timer) clearTimeout(timer);
    status = 'typing';
    timer = setTimeout(() => {
      timer = null;
      flush();
    }, DEBOUNCE_MS);
  }

  async function flush() {
    if (timer) {
      clearTimeout(timer);
      timer = null;
    }
    if (value === lastSaved) {
      if (status === 'typing') status = 'idle';
      return;
    }
    const snapshot = value;
    status = 'saving';
    errorMsg = null;
    try {
      inflight = onSave(snapshot);
      await inflight;
      // Only mark saved if no newer edits arrived during the save.
      if (value === snapshot) {
        lastSaved = snapshot;
        status = 'saved';
      } else {
        lastSaved = snapshot;
        // Newer edits pending — re-debounce.
        scheduleSave();
      }
    } catch (e) {
      errorMsg = String(e.message || e);
      status = 'error';
    } finally {
      inflight = null;
    }
  }

  function onInput(e) {
    value = e.target.value;
    scheduleSave();
  }

  function onBlur() {
    if (value !== lastSaved) flush();
  }

  function onBeforeUnload(e) {
    if (value !== lastSaved) {
      // Best-effort sync flush; browser may still navigate before it resolves.
      flush();
      e.preventDefault();
      e.returnValue = '';
    }
  }

  function toggleEdit() {
    if (editing) {
      // leaving edit mode — flush any pending change first
      if (value !== lastSaved) flush();
      editing = false;
    } else {
      editing = true;
    }
  }

  onMount(() => {
    lastSaved = value;
    window.addEventListener('beforeunload', onBeforeUnload);
  });

  onDestroy(() => {
    if (typeof window !== 'undefined') {
      window.removeEventListener('beforeunload', onBeforeUnload);
    }
    if (timer) {
      clearTimeout(timer);
      // Fire-and-forget final save if dirty.
      if (value !== lastSaved) onSave(value);
    }
  });

  $: statusLabel = (() => {
    switch (status) {
      case 'typing': return 'unsaved…';
      case 'saving': return 'saving…';
      case 'saved':  return 'saved';
      case 'error':  return `error: ${errorMsg ?? 'save failed'}`;
      default:       return '';
    }
  })();
</script>

<div class="md-editor">
  <div class="toolbar">
    <button
      type="button"
      class="toggle"
      on:click={toggleEdit}
      disabled={disabled}
      title={editing ? 'Switch to view mode' : 'Switch to edit mode'}
    >
      {editing ? 'View' : 'Edit'}
    </button>
    <span class="status" class:err={status === 'error'}>{statusLabel}</span>
    {#if uploadStatus}
      <span class="status" class:err={uploadStatus.startsWith('upload failed')}>{uploadStatus}</span>
    {/if}
  </div>

  {#if editing}
    <textarea
      class="src"
      style:min-height={minHeight}
      bind:this={textareaEl}
      value={value}
      on:input={onInput}
      on:blur={onBlur}
      on:paste={onPaste}
      on:drop={onDrop}
      on:dragover={onDragOver}
      {disabled}
      {placeholder}
      spellcheck="false"
    ></textarea>
  {:else}
    <div class="view" style:min-height={minHeight} on:dblclick={() => (editing = true)}>
      <Markdown source={value} />
    </div>
  {/if}
</div>

<style>
  .md-editor {
    display: flex;
    flex-direction: column;
    min-width: 0;
    width: 100%;
  }
  .toolbar {
    display: flex;
    align-items: center;
    gap: 0.75rem;
    margin-bottom: 0.4rem;
  }
  .toggle {
    padding: 0.2rem 0.6rem;
    border: 1px solid #d4d4d8;
    background: #fff;
    border-radius: 4px;
    cursor: pointer;
    font-size: 0.8rem;
  }
  .toggle:disabled { opacity: 0.5; cursor: not-allowed; }
  .status {
    font-size: 0.75rem;
    color: #71717a;
    font-style: italic;
  }
  .status.err { color: #dc2626; font-style: normal; }
  .src {
    width: 100%;
    flex: 1;
    padding: 0.7rem 0.85rem;
    border: 1px solid #d4d4d8;
    border-radius: 4px;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 0.9rem;
    line-height: 1.5;
    resize: vertical;
    background: #fafafa;
  }
  .view {
    border: 1px solid #e4e4e7;
    border-radius: 4px;
    padding: 0.8rem 1rem;
    background: #fff;
    cursor: text;
    overflow-wrap: anywhere;
  }
</style>
