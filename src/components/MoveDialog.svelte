<script lang="ts">
  import { onMount } from "svelte";
  import { app, type Conflict, type Volume } from "../lib/store.svelte";
  import Dialog from "./Dialog.svelte";

  let { volume, onclose }: { volume: Volume; onclose: () => void } = $props();

  // svelte-ignore state_referenced_locally
  let name = $state(volume.name);
  // svelte-ignore state_referenced_locally
  let title = $state(volume.title ?? "");
  let error = $state("");
  let conflict = $state<Conflict | null>(null);
  let working = $state(false);
  let nameInput = $state<HTMLInputElement>();

  const changed = $derived(name.trim() !== volume.name || title.trim() !== (volume.title ?? ""));

  onMount(() => {
    nameInput?.focus();
    nameInput?.select();
  });

  async function save(overwrite = false) {
    if (!name.trim() || !changed || working) return;
    working = true;
    error = "";
    try {
      conflict = await app.moveVolume(volume, name.trim(), title.trim() || null, overwrite);
      if (!conflict) onclose();
    } catch (e) {
      error = (e as Error).message;
    } finally {
      working = false;
    }
  }
</script>

<Dialog title={conflict ? "Replace the volume there?" : "Rename or move"} {onclose}>
  {#if conflict}
    <p class="name">{conflict.name}</p>
    <p class="muted">
      It already exists with {conflict.files} {conflict.files === 1 ? "file" : "files"}{conflict.ocrFiles ? `, ${conflict.ocrFiles} of them OCR output` : ""}.
      Replacing deletes it, then moves {volume.name} there.
    </p>
  {:else}
    <form onsubmit={(e) => { e.preventDefault(); save(); }}>
      <label>
        <span class="small">Name</span>
        <input bind:this={nameInput} bind:value={name} spellcheck="false" />
      </label>
      <label>
        <span class="small">Title</span>
        <input bind:value={title} list="titles" spellcheck="false" placeholder="None: a single volume" />
        <datalist id="titles">
          {#each app.titles as existing (existing)}<option value={existing}></option>{/each}
        </datalist>
      </label>
      <p class="muted small">Its .mokuro, reader page and finished OCR pages move along. Mokuro Reader keeps your place in it.</p>
      {#if error}<p class="error small">{error}</p>{/if}
    </form>
  {/if}
  {#snippet actions()}
    {#if conflict}
      <button class="btn" onclick={() => (conflict = null)}>Back</button>
      <button class="btn primary" disabled={working} onclick={() => save(true)}>Replace</button>
    {:else}
      <button class="btn" onclick={onclose}>Cancel</button>
      <button class="btn primary" disabled={!name.trim() || !changed || working} onclick={() => save()}>Save</button>
    {/if}
  {/snippet}
</Dialog>

<style>
  form { display: grid; gap: 12px; }
  label { display: grid; gap: 4px; }
  input {
    font: inherit; padding: 7px 9px; border: 1px solid var(--line); border-radius: 6px;
    background: var(--surface); color: var(--ink);
  }
  input:focus { outline: 2px solid var(--accent); outline-offset: -1px; }
  .name { font-weight: 700; margin-bottom: 8px; overflow-wrap: anywhere; }
  .error { color: var(--danger); }
  p { margin: 0; }
</style>
