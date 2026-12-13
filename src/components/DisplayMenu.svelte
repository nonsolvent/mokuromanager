<script lang="ts">
  import { onMount } from "svelte";
  import { app } from "../lib/store.svelte";
  import { isHex, theme, type CustomColors } from "../lib/theme.svelte";
  import ColorPicker from "./ColorPicker.svelte";

  /** right/top: where the menu hangs, below the button that opened it. */
  let { right, top, onclose }: { right: number; top: number; onclose: () => void } = $props();

  let menu: HTMLElement;
  const themes = [
    { value: null, name: "System" },
    { value: "light", name: "Light" },
    { value: "dark", name: "Dark" },
    { value: "custom", name: "Custom" },
  ] as const;
  const colors: { key: keyof CustomColors; name: string }[] = [
    { key: "background", name: "Background" },
    { key: "text", name: "Text" },
    { key: "highlight", name: "Highlight" },
  ];

  // Which colour's picker is open (one at a time).
  let picking = $state<keyof CustomColors | null>(null);

  // A typed hex code applies once it's complete; "#" is added when left out.
  function typed(key: keyof CustomColors, value: string) {
    const hex = (value.trim().startsWith("#") ? value.trim() : "#" + value.trim()).toLowerCase();
    if (isHex(hex)) theme.setCustom(key, hex);
  }

  onMount(() => menu.querySelector<HTMLInputElement>("input")?.focus());
</script>

<svelte:window onkeydown={(e) => e.key === "Escape" && onclose()} />
<button class="scrim" aria-label="Close display options" tabindex="-1" onclick={onclose}></button>
<div class="menu" role="dialog" aria-label="Display" bind:this={menu} style:right="{right}px" style:top="{top}px">
  <label class="row">
    <input type="checkbox" checked={app.showNames} onchange={(e) => app.setShowNames(e.currentTarget.checked)} />
    Show volume names
  </label>
  <label class="row">
    <input type="checkbox" checked={app.showPages} onchange={(e) => app.setShowPages(e.currentTarget.checked)} />
    Show page count
  </label>
  <hr />
  <div class="theme">
    <span>Theme</span>
    <div class="choice" role="radiogroup" aria-label="Theme">
      {#each themes as option (option.name)}
        <button role="radio" aria-checked={theme.choice === option.value} data-text={option.name} onclick={() => theme.set(option.value)}>{option.name}</button>
      {/each}
    </div>
  </div>
  {#if theme.choice === "custom"}
    {#each colors as { key, name } (key)}
      <div class="color">
        <span>{name}</span>
        <button class="swatch" aria-label="Pick the {name.toLowerCase()} colour" aria-expanded={picking === key}
          style:background={theme.custom[key]} onclick={() => (picking = picking === key ? null : key)}></button>
        <input class="hex" aria-label="{name} hex code" spellcheck="false" maxlength="7" value={theme.custom[key]}
          oninput={(e) => typed(key, e.currentTarget.value)} onblur={(e) => (e.currentTarget.value = theme.custom[key])} />
      </div>
      {#if picking === key}
        <ColorPicker
          value={theme.custom[key]}
          onpreview={(hex) => theme.setCustom(key, hex, false)}
          oncommit={(hex) => theme.setCustom(key, hex)}
        />
      {/if}
    {/each}
  {/if}
</div>

<style>
  .scrim { position: fixed; inset: 0; z-index: 20; cursor: default; }
  .menu {
    /* A fixed width: sized by its content, WebKitGTK changed it by a pixel when the selected theme's text turned bold. */
    position: fixed; z-index: 21; width: 320px; padding: 6px; border-radius: var(--radius);
    background: var(--surface); border: 1px solid var(--line); box-shadow: var(--shadow);
  }
  .row { display: flex; align-items: center; gap: 10px; min-height: 34px; padding: 0 10px; border-radius: 5px; cursor: pointer; }
  .row:hover { background: var(--surface-2); }
  .row input { width: 16px; height: 16px; margin: 0; accent-color: var(--accent); }
  hr { border: 0; border-top: 1px solid var(--line); margin: 5px 0; }
  .color { display: grid; grid-template-columns: 1fr auto 84px; align-items: center; gap: 8px; min-height: 36px; padding: 0 4px 0 10px; }
  .swatch { width: 34px; height: 26px; border: 1px solid var(--line); border-radius: 6px; cursor: pointer; }
  .swatch[aria-expanded="true"] { outline: 2px solid var(--accent); outline-offset: 1px; }
  .hex {
    font: inherit; font-size: 13px; font-variant-numeric: tabular-nums; padding: 4px 7px;
    border: 1px solid var(--line); border-radius: 6px; background: var(--surface); color: var(--ink);
  }
  .hex:focus { outline: 2px solid var(--accent); outline-offset: -1px; }
  .theme { display: flex; align-items: center; justify-content: space-between; gap: 12px; min-height: 40px; padding: 0 4px 0 10px; }
  /* As Setup's Model switch. */
  .choice {
    display: inline-grid; grid-auto-flow: column; grid-auto-columns: 1fr; /* three equal buttons */
    padding: 3px; border: 1px solid var(--line); border-radius: var(--radius); background: var(--surface-2);
  }
  .choice button { min-height: 28px; padding: 0 10px; border-radius: 5px; color: var(--ink-2); font-weight: 500; font-size: 13px; }
  .choice button:hover { color: var(--ink); }
  .choice button[aria-checked="true"] { background: var(--accent); color: var(--accent-ink); font-weight: 700; }
  /* Reserves the width of the bold text, so nothing moves when the choice changes. */
  .choice button::after { content: attr(data-text); display: block; height: 0; overflow: hidden; visibility: hidden; font-weight: 700; }
</style>
