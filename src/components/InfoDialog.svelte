<script lang="ts">
  import { onMount } from "svelte";
  import { call } from "../lib/backend";
  import { hasOcr, type Volume } from "../lib/store.svelte";
  import Dialog from "./Dialog.svelte";

  let { volume, onclose }: { volume: Volume; onclose: () => void } = $props();

  // What made the text, from the .mokuro (read only when the dialog opens).
  let madeBy = $state<{ model: string; detail: string } | null | undefined>(undefined);

  onMount(() => {
    call<{ model: string; detail: string } | null>("volume.ocrInfo", { path: volume.path })
      .then((info) => (madeBy = info))
      .catch(() => (madeBy = null));
  });
</script>

<Dialog title="Info" {onclose}>
  <dl>
    <dt>Manga</dt><dd>{volume.title ?? "—"}</dd>
    <dt>Volume</dt><dd>{volume.name}</dd>
    <dt>Pages</dt><dd>{volume.pages}</dd>
    <dt>OCR</dt>
    <dd>
      {#if madeBy === undefined}…
      {:else if madeBy}<strong>{madeBy.model}</strong><span class="detail">{madeBy.detail}</span>
      {:else}{hasOcr(volume) ? "Not finished" : "Not generated yet"}{/if}
    </dd>
    <dt>Location</dt><dd class="path">{volume.path}</dd>
  </dl>
  {#snippet actions()}
    <button class="btn" onclick={onclose}>Close</button>
  {/snippet}
</Dialog>

<style>
  dl { display: grid; grid-template-columns: auto 1fr; gap: 8px 16px; margin: 0; }
  dt { color: var(--ink-2); }
  dd { margin: 0; overflow-wrap: anywhere; user-select: text; -webkit-user-select: text; }
  .detail { display: block; font-size: 13px; color: var(--ink-2); }
  .path { font-size: 13px; }
</style>
