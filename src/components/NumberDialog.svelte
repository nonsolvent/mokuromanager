<script lang="ts">
  import { app, type Volume } from "../lib/store.svelte";
  import Dialog from "./Dialog.svelte";

  let { volumes, onclose }: { volumes: Volume[]; onclose: () => void } = $props();

  // The selection when the dialog opened, in shelf order; it may change behind it.
  // svelte-ignore state_referenced_locally
  const chosen = [...volumes];
  const title = chosen[0]?.title ?? null;
  const PREFIX_KEY = "number-prefix";
  const SUFFIX_KEY = "number-suffix";
  let pattern = $state<"titled" | "plain" | "custom">(title ? "titled" : "plain");
  // What goes before the number, exactly as typed ("Vol. " gives "Vol. 1"). The last one is kept.
  let prefix = $state(localStorage.getItem(PREFIX_KEY) ?? "");
  // And after it, as Japanese titles do (3巻, 第3巻).
  let suffix = $state(localStorage.getItem(SUFFIX_KEY) ?? "");
  let prefixField = $state<HTMLInputElement>();
  let start = $state(1);
  let error = $state("");
  let working = $state(false);

  const names = $derived(
    chosen.map((_, i) => {
      const n = (Number.isFinite(start) ? Math.max(0, Math.floor(start)) : 1) + i;
      if (pattern === "custom") return `${prefix}${n}${suffix}`.trim();
      return pattern === "titled" && title ? `${title} - Volume ${n}` : `Volume ${n}`;
    }),
  );
  const changed = $derived(names.some((name, i) => name !== chosen[i].name));

  async function rename() {
    if (pattern === "custom") {
      localStorage.setItem(PREFIX_KEY, prefix);
      localStorage.setItem(SUFFIX_KEY, suffix);
    }
    working = true;
    error = "";
    try {
      await app.renameMany(chosen.map((volume, i) => ({ volume, name: names[i] })));
      onclose();
    } catch (e) {
      error = (e as Error).message;
    } finally {
      working = false;
    }
  }
</script>

<Dialog title="Number {chosen.length} volumes" {onclose}>
  <div class="options">
    <div class="choice" role="radiogroup" aria-label="Names">
      <label class="check small" class:off={!title}>
        <input type="radio" name="pattern" value="titled" bind:group={pattern} disabled={!title} />
        {title ?? "Title"} - Volume N
      </label>
      <label class="check small"><input type="radio" name="pattern" value="plain" bind:group={pattern} />Volume N</label>
      <label class="check small">
        <input type="radio" name="pattern" value="custom" bind:group={pattern} onchange={() => prefixField?.focus()} />
        <input class="affix" type="text" placeholder="Before" aria-label="Text before the number"
          bind:this={prefixField} bind:value={prefix} onfocus={() => (pattern = "custom")} />N
        <input class="affix" type="text" placeholder="After" aria-label="Text after the number"
          bind:value={suffix} onfocus={() => (pattern = "custom")} />
      </label>
    </div>
    <label class="start small">
      First number
      <input type="number" min="0" step="1" bind:value={start} />
    </label>
  </div>
  <p class="muted small">In the order they're shown. If these aren't the first volumes of the series, set the first number to the one they start with.</p>
  <ul>
    {#each chosen as volume, i (volume.path)}
      <li><span class="truncate old">{volume.name}</span><span class="arrow">→</span><span class="truncate">{names[i]}</span></li>
    {/each}
  </ul>
  {#if error}<p class="error small">{error}</p>{/if}
  {#snippet actions()}
    <button class="btn" onclick={onclose}>Cancel</button>
    <button class="btn primary" disabled={!changed || working} onclick={rename}>Rename</button>
  {/snippet}
</Dialog>

<style>
  .options { display: flex; align-items: center; justify-content: space-between; gap: 10px 16px; flex-wrap: wrap; }
  .choice { display: grid; gap: 6px; }
  .check { display: inline-flex; align-items: center; gap: 6px; cursor: pointer; }
  .check input { margin: 0; accent-color: var(--accent); }
  .off { opacity: 0.55; cursor: default; }
  .affix {
    width: 96px; font: inherit; padding: 4px 7px; border: 1px solid var(--line); border-radius: 6px;
    background: var(--surface); color: var(--ink);
  }
  .start { display: inline-flex; align-items: center; gap: 8px; }
  .start input {
    width: 72px; font: inherit; padding: 5px 8px; border: 1px solid var(--line); border-radius: 6px;
    background: var(--surface); color: var(--ink);
  }
  p { margin: 10px 0 0; }
  ul { list-style: none; margin: 10px 0 0; padding: 0; max-height: 240px; overflow: auto; border: 1px solid var(--line); border-radius: 6px; }
  li { display: grid; grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr); gap: 10px; padding: 7px 12px; font-size: 13px; }
  li + li { border-top: 1px solid var(--line); }
  .old { color: var(--ink-2); }
  .arrow { color: var(--ink-2); }
  .error { color: var(--danger); }
</style>
