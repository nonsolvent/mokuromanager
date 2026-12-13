<script lang="ts">
  import { app, type Conflict } from "../lib/store.svelte";
  import Dialog from "./Dialog.svelte";

  let { conflicts }: { conflicts: Conflict[] } = $props();
  const losesOcr = $derived(conflicts.some((c) => c.ocrFiles > 0));
</script>

<Dialog title="Some of this is already in your library" onclose={() => app.cancelImport()}>
  <p class="muted">These folders are already there. Keep them and import only the rest, or replace them with this import:</p>
  <ul>
    {#each conflicts as conflict (conflict.path)}
      <li>
        <span class="truncate">{conflict.name}</span>
        <span class="muted small">{conflict.files} files</span>
      </li>
    {/each}
  </ul>
  {#if losesOcr}
    <p class="warning">Replacing also deletes finished OCR output in these folders.</p>
  {/if}
  {#snippet actions()}
    <button class="btn" onclick={() => app.cancelImport()}>Cancel import</button>
    <button class="btn" onclick={() => app.confirmImport(true)}>Keep existing</button>
    <button class="btn primary" onclick={() => app.confirmImport()}>Replace</button>
  {/snippet}
</Dialog>

<style>
  ul { list-style: none; margin: 12px 0; padding: 0; max-height: 200px; overflow: auto; border: 1px solid var(--line); border-radius: 6px; }
  li { display: flex; justify-content: space-between; gap: 16px; padding: 8px 12px; }
  li + li { border-top: 1px solid var(--line); }
  li .small { flex: none; }
  .warning { color: var(--danger); font-weight: 500; }
</style>
