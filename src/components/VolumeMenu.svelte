<script lang="ts">
  import { onMount } from "svelte";
  import { app, isActive, type Volume } from "../lib/store.svelte";
  import Icon from "./Icon.svelte";

  let { volume, x, y, onclose, oninfo, onexclude }: {
    volume: Volume; x: number; y: number; onclose: () => void;
    oninfo: (volume: Volume) => void; onexclude: (volume: Volume) => void;
  } = $props();

  let menu: HTMLElement;
  let left = $state(0);
  let top = $state(0);

  const job = $derived(app.jobFor(volume.path));
  const active = $derived(isActive(job));

  onMount(() => {
    const rect = menu.getBoundingClientRect();
    left = Math.max(8, Math.min(x, innerWidth - rect.width - 8));
    top = Math.max(8, Math.min(y, innerHeight - rect.height - 8));
    menu.querySelector<HTMLButtonElement>("button:not(:disabled)")?.focus();
  });

  // Act before closing: closing clears the parent's selection, and `volume` is a live prop.
  function run(action: () => void) {
    action();
    onclose();
  }

  function move(event: KeyboardEvent) {
    if (event.key === "Escape") return onclose();
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    const items = [...menu.querySelectorAll<HTMLButtonElement>("button:not(:disabled)")];
    const index = items.indexOf(document.activeElement as HTMLButtonElement);
    items[(index + (event.key === "ArrowDown" ? 1 : items.length - 1)) % items.length]?.focus();
  }
</script>

<svelte:window onkeydown={move} />
<button class="scrim" aria-label="Close menu" tabindex="-1" onclick={onclose}></button>
<div class="menu" role="menu" bind:this={menu} style:left="{left}px" style:top="{top}px">
  {#if active && job}
    <button role="menuitem" onclick={() => run(() => app.cancelJob(job))}><Icon name="stop" />Cancel OCR</button>
  {:else}
    <button role="menuitem" disabled={volume.hasMokuro} onclick={() => run(() => app.generate(volume.path))}>
      <Icon name="text" />Generate mokuro{app.target === "colab" ? " on Colab" : ""}
    </button>
  {/if}
  <hr />
  <button role="menuitem" disabled={!volume.hasHtml && !volume.hasMokuro} onclick={() => run(() => app.read(volume.path))}><Icon name="book" />Read</button>
  <button role="menuitem" disabled={!volume.hasMokuro} onclick={() => run(() => app.openInReader(volume))}><Icon name="external" />Open in Mokuro Reader</button>
  <button role="menuitem" disabled={!volume.hasMokuro} onclick={() => run(() => app.exportZip(volume))}><Icon name="zip" />Export ZIP</button>
  <button role="menuitem" onclick={() => run(() => oninfo(volume))}><Icon name="info" />Info</button>
  <hr />
  <button role="menuitem" class="danger" disabled={active} title={active ? "Cancel OCR first" : undefined} onclick={() => run(() => onexclude(volume))}><Icon name="trash" />Exclude</button>
</div>

<style>
  .scrim { position: fixed; inset: 0; z-index: 20; cursor: default; }
  .menu {
    position: fixed; z-index: 21; min-width: 196px; padding: 5px; border-radius: var(--radius);
    background: var(--surface); border: 1px solid var(--line); box-shadow: var(--shadow);
  }
  .menu button {
    display: flex; align-items: center; gap: 10px; width: 100%; min-height: 34px; padding: 0 10px;
    border-radius: 5px; text-align: left;
  }
  .menu button:hover:not(:disabled), .menu button:focus-visible { background: var(--surface-2); outline: none; }
  .menu button:disabled { color: var(--ink-2); opacity: 0.55; }
  .menu button.danger:not(:disabled) { color: var(--danger); }
  hr { border: 0; border-top: 1px solid var(--line); margin: 5px 0; }
</style>
