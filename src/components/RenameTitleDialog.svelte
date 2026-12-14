<script lang="ts">
  import { onMount } from "svelte";
  import { app, type Conflict, type Volume } from "../lib/store.svelte";
  import Dialog from "./Dialog.svelte";

  /** Sets the title of the selected volumes. An existing title: they join it (and take its title_uuid).
   * A whole title to a new name: its folder is renamed. */
  let { volumes, onclose }: { volumes: Volume[]; onclose: () => void } = $props();

  // The selection when the dialog opened; it may change behind it.
  // svelte-ignore state_referenced_locally
  const chosen = [...volumes];
  const shared = new Set(chosen.map((v) => v.title ?? ""));
  const current = shared.size === 1 ? [...shared][0] : "";
  // Every volume of one title is selected: a new name renames that title's folder.
  const whole = !!current && app.volumes.filter((v) => v.title === current).length === chosen.length;
  let title = $state(current);
  let conflicts = $state<{ volume: Volume; conflict: Conflict }[]>([]);
  let error = $state("");
  let working = $state(false);
  let input = $state<HTMLInputElement>();

  const target = $derived(title.trim());
  const joins = $derived(!!target && target !== current && app.titles.includes(target));
  const unchanged = $derived(shared.size === 1 && target === current);

  onMount(() => {
    input?.focus();
    input?.select();
  });

  async function save() {
    if (working || unchanged) return;
    working = true;
    error = "";
    try {
      if (whole && target && !joins) {
        await app.renameTitle(current, target);
        onclose();
      } else {
        conflicts = await app.moveToTitle(chosen, target || null);
        if (!conflicts.length) onclose();
      }
    } catch (e) {
      error = (e as Error).message;
    } finally {
      working = false;
    }
  }

  async function replace() {
    working = true;
    try {
      await app.moveToTitle(conflicts.map((c) => c.volume), target || null, true);
    } finally {
      working = false;
      onclose();
    }
  }
</script>

<Dialog title={conflicts.length ? "Some names are taken there" : chosen.length === 1 ? "Rename title" : `Rename title of ${chosen.length} volumes`} {onclose}>
  {#if conflicts.length}
    <p class="muted">The others were renamed. These volume names already exist in {target || "Single volumes"}:</p>
    <ul>
      {#each conflicts as { volume, conflict } (volume.path)}
        <li><span class="truncate">{conflict.name}</span><span class="muted small">{conflict.files} files</span></li>
      {/each}
    </ul>
    <p class="muted small">Replace deletes those and puts yours there. Skip leaves both as they are.</p>
  {:else}
    <form onsubmit={(e) => { e.preventDefault(); save(); }}>
      <label>
        <span class="small">Title</span>
        <input bind:this={input} bind:value={title} list="title-names" spellcheck="false" placeholder="None: single volumes" />
        <datalist id="title-names">
          {#each app.titles as existing (existing)}<option value={existing}></option>{/each}
        </datalist>
      </label>
      <p class="muted small">
        {#if joins}They join {target}, which already exists.{:else if !target}They become single volumes.{/if}
        Volume names stay. Each .mokuro, reader page and finished OCR pages go along.
      </p>
      {#if error}<p class="error small">{error}</p>{/if}
    </form>
  {/if}
  {#snippet actions()}
    {#if conflicts.length}
      <button class="btn" onclick={onclose}>Skip them</button>
      <button class="btn primary" disabled={working} onclick={replace}>Replace</button>
    {:else}
      <button class="btn" onclick={onclose}>Cancel</button>
      <button class="btn primary" disabled={working || unchanged} onclick={save}>Rename</button>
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
  .error { color: var(--danger); }
  ul { list-style: none; margin: 12px 0; padding: 0; max-height: 200px; overflow: auto; border: 1px solid var(--line); border-radius: 6px; }
  li { display: flex; justify-content: space-between; gap: 16px; padding: 8px 12px; }
  li + li { border-top: 1px solid var(--line); }
  li .small { flex: none; }
</style>
