<script lang="ts">
  import type { Volume } from "../lib/store.svelte";
  import Dialog from "./Dialog.svelte";

  let { volume, onclose }: { volume: Volume; onclose: () => void } = $props();
</script>

<Dialog title="Info" {onclose}>
  <dl>
    <dt>Manga</dt><dd>{volume.title ?? "—"}</dd>
    <dt>Volume</dt><dd>{volume.name}</dd>
    <dt>Pages</dt><dd>{volume.pages}</dd>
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
  .path { font-size: 13px; }
</style>
