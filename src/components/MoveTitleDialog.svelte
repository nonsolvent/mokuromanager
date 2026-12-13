<script lang="ts">
  import { onMount } from "svelte";
  import { app, type Conflict, type Volume } from "../lib/store.svelte";
  import Dialog from "./Dialog.svelte";

  let { volumes, onclose }: { volumes: Volume[]; onclose: () => void } = $props();

  // The selection when the dialog opened; it may change behind it.
  // svelte-ignore state_referenced_locally
  const chosen = [...volumes];
  const shared = new Set(chosen.map((v) => v.title ?? ""));
  let title = $state(shared.size === 1 ? [...shared][0] : "");
  let conflicts = $state<{ volume: Volume; conflict: Conflict }[]>([]);
  let working = $state(false);
  let input = $state<HTMLInputElement>();

  onMount(() => {
    input?.focus();
    input?.select();
  });

  async function save() {
    if (working) return;
    working = true;
    try {
      conflicts = await app.moveToTitle(chosen, title.trim() || null);
      if (!conflicts.length) onclose();
    } finally {
      working = false;
    }
  }

  async function replace() {
    working = true;
    try {
      await app.moveToTitle(conflicts.map((c) => c.volume), title.trim() || null, true);
    } finally {
      working = false;
      onclose();
    }
  }
</script>

<Dialog title={conflicts.length ? "Some names are taken there" : `Move ${chosen.length} volumes`} {onclose}>
  {#if conflicts.length}
    <p class="muted">The others were moved. These names already exist in {title.trim() || "Single volumes"}:</p>
    <ul>
      {#each conflicts as { volume, conflict } (volume.path)}
        <li><span class="truncate">{conflict.name}</span><span class="muted small">{conflict.files} files</span></li>
      {/each}
    </ul>
    <p class="muted small">Replace deletes those and moves yours there. Skip leaves both where they are.</p>
  {:else}
    <form onsubmit={(e) => { e.preventDefault(); save(); }}>
      <label>
        <span class="small">Title</span>
        <input bind:this={input} bind:value={title} list="move-titles" spellcheck="false" placeholder="None: single volumes" />
        <datalist id="move-titles">
          {#each app.titles as existing (existing)}<option value={existing}></option>{/each}
        </datalist>
      </label>
      <p class="muted small">Their names stay. Each .mokuro, reader page and finished OCR pages move along, and Mokuro Reader keeps your place.</p>
    </form>
  {/if}
  {#snippet actions()}
    {#if conflicts.length}
      <button class="btn" onclick={onclose}>Skip them</button>
      <button class="btn primary" disabled={working} onclick={replace}>Replace</button>
    {:else}
      <button class="btn" onclick={onclose}>Cancel</button>
      <button class="btn primary" disabled={working} onclick={save}>Move</button>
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
  p { margin: 0; }
  ul { list-style: none; margin: 12px 0; padding: 0; max-height: 200px; overflow: auto; border: 1px solid var(--line); border-radius: 6px; }
  li { display: flex; justify-content: space-between; gap: 16px; padding: 8px 12px; }
  li + li { border-top: 1px solid var(--line); }
  li .small { flex: none; }
</style>
