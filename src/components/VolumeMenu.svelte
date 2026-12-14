<script lang="ts">
  import { onMount } from "svelte";
  import { app, hasOcr, isActive, type Volume } from "../lib/store.svelte";
  import Icon from "./Icon.svelte";

  let { volumes, x, y, onclose, ondismiss, oninfo, onmove, onmovemany, onnumber, onrenametitle, onremoveocr, onexclude }: {
    /** One volume, or the selection. */
    volumes: Volume[]; x: number; y: number; onclose: () => void;
    /** A left click outside the menu: close it and clear the selection. */
    ondismiss: () => void;
    oninfo: (volume: Volume) => void; onmove: (volume: Volume) => void;
    onremoveocr: (volumes: Volume[]) => void; onexclude: (volumes: Volume[]) => void;
    onmovemany: (volumes: Volume[]) => void; onnumber: (volumes: Volume[]) => void; onrenametitle: (title: string) => void;
  } = $props();

  const volume = $derived(volumes[0]);
  const waiting = $derived.by(() => {
    const paths = new Set(app.waitingForOcr.map((v) => v.path));
    return volumes.filter((v) => paths.has(v.path)).length;
  });
  const withOcr = $derived(volumes.filter((v) => hasOcr(v) && !isActive(app.jobFor(v.path))).length);
  const idle = $derived(volumes.filter((v) => !isActive(app.jobFor(v.path))).length);
  const readable = $derived(volumes.filter((v) => v.hasMokuro).length);
  const colab = $derived(app.target === "colab" ? " on Colab" : "");
  const oneTitle = $derived(new Set(volumes.map((v) => v.title ?? "")).size === 1);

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

  /** A right click on another volume or a series heading opens its menu straight away. */
  function rightClickBehind(event: MouseEvent) {
    event.preventDefault();
    const behind = document.elementsFromPoint(event.clientX, event.clientY)
      .find((el) => !el.closest(".scrim, .menu"))?.closest<HTMLElement>(".card, .series");
    onclose();
    behind?.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true, clientX: event.clientX, clientY: event.clientY }));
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
<button class="scrim" aria-label="Close menu" tabindex="-1" onclick={ondismiss} oncontextmenu={rightClickBehind}></button>
<div class="menu" role="menu" bind:this={menu} style:left="{left}px" style:top="{top}px">
  {#if volumes.length > 1}
    <p class="head small muted">{volumes.length} volumes selected</p>
    <button role="menuitem" disabled={!waiting} onclick={() => run(() => app.generateSelected(volumes))}>
      <Icon name="text" />Generate mokuro{colab}{waiting ? ` (${waiting})` : ""}
    </button>
    <hr />
    <button role="menuitem" disabled={!readable} title={readable < volumes.length ? "Only volumes with a .mokuro" : undefined} onclick={() => run(() => app.openInReader(volumes))}>
      <Icon name="external" />Open in Mokuro Reader{readable ? ` (${readable})` : ""}
    </button>
    <hr />
    <button role="menuitem" disabled={!idle} onclick={() => run(() => onmovemany(volumes))}><Icon name="pencil" />Move to title…</button>
    <button role="menuitem" disabled={!oneTitle || idle < volumes.length} title={!oneTitle ? "Select volumes of one title" : idle < volumes.length ? "Cancel OCR first" : undefined} onclick={() => run(() => onnumber(volumes))}><Icon name="pencil" />Number volumes…</button>
    {#if oneTitle && volumes[0].title}
      <button role="menuitem" onclick={() => run(() => onrenametitle(volumes[0].title!))}><Icon name="pencil" />Rename title…</button>
    {/if}
    <button role="menuitem" disabled={!withOcr} onclick={() => run(() => onremoveocr(volumes))}><Icon name="x" />Remove OCR…{withOcr ? ` (${withOcr})` : ""}</button>
    <button role="menuitem" class="danger" disabled={!idle} onclick={() => run(() => onexclude(volumes))}><Icon name="trash" />Exclude…{` (${idle})`}</button>
  {:else}
  {#if active && job}
    <button role="menuitem" onclick={() => run(() => app.cancelJob(job))}><Icon name="stop" />Cancel OCR</button>
  {:else}
    <button role="menuitem" disabled={volume.hasMokuro} onclick={() => run(() => app.generate(volume.path))}>
      <Icon name="text" />Generate mokuro{colab}
    </button>
  {/if}
  <hr />
  <button role="menuitem" disabled={!volume.hasHtml && !volume.hasMokuro} onclick={() => run(() => app.read(volume.path))}><Icon name="book" />Read</button>
  <button role="menuitem" disabled={!volume.hasMokuro} onclick={() => run(() => app.openInReader(volume))}><Icon name="external" />Open in Mokuro Reader</button>
  <button role="menuitem" disabled={!volume.hasMokuro} onclick={() => run(() => app.exportZip(volume))}><Icon name="zip" />Export ZIP</button>
  <button role="menuitem" onclick={() => run(() => oninfo(volume))}><Icon name="info" />Info</button>
  <hr />
  <button role="menuitem" disabled={active} title={active ? "Cancel OCR first" : undefined} onclick={() => run(() => onmove(volume))}><Icon name="pencil" />Rename / move…</button>
  {#if volume.title}
    <button role="menuitem" onclick={() => run(() => onrenametitle(volume.title!))}><Icon name="pencil" />Rename title…</button>
  {/if}
  <button role="menuitem" disabled={active || !hasOcr(volume)} title={active ? "Cancel OCR first" : undefined} onclick={() => run(() => onremoveocr([volume]))}><Icon name="x" />Remove OCR…</button>
  <button role="menuitem" class="danger" disabled={active} title={active ? "Cancel OCR first" : undefined} onclick={() => run(() => onexclude([volume]))}><Icon name="trash" />Exclude…</button>
  {/if}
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
  .head { padding: 6px 10px 4px; }
</style>
