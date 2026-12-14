<script lang="ts">
  import { app } from "../lib/store.svelte";
  import Dialog from "./Dialog.svelte";

  let { title, onclose }: { title: string; onclose: () => void } = $props();

  // svelte-ignore state_referenced_locally
  let name = $state(title);
  let error = $state("");
  let working = $state(false);
  // svelte-ignore state_referenced_locally
  const count = app.volumes.filter((v) => v.title === title).length;

  async function rename() {
    working = true;
    error = "";
    try {
      await app.renameTitle(title, name.trim());
      onclose();
    } catch (e) {
      error = (e as Error).message;
    } finally {
      working = false;
    }
  }
</script>

<Dialog title="Rename title" {onclose}>
  <label class="field">
    <span class="small muted">New name for {title}</span>
    <!-- svelte-ignore a11y_autofocus -->
    <input type="text" bind:value={name} autofocus onkeydown={(e) => e.key === "Enter" && name.trim() && name.trim() !== title && !working && rename()} />
  </label>
  <p class="muted small">
    {count === 1 ? "Its volume moves" : `All ${count} volumes move`} along, with their .mokuro, reader pages and finished OCR pages.
    Mokuro Reader keeps them in the same series.
  </p>
  {#if error}<p class="error small">{error}</p>{/if}
  {#snippet actions()}
    <button class="btn" onclick={onclose}>Cancel</button>
    <button class="btn primary" disabled={!name.trim() || name.trim() === title || working} onclick={rename}>Rename</button>
  {/snippet}
</Dialog>

<style>
  .field { display: grid; gap: 6px; }
  .field input {
    font: inherit; padding: 7px 10px; border: 1px solid var(--line); border-radius: 6px;
    background: var(--surface); color: var(--ink);
  }
  p { margin: 10px 0 0; }
  .error { color: var(--danger); }
</style>
