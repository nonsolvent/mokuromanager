<script lang="ts">
  import { app, type Volume } from "../lib/store.svelte";
  import Dialog from "./Dialog.svelte";

  let { volume, onclose }: { volume: Volume; onclose: () => void } = $props();

  function confirm() {
    app.exclude(volume);
    onclose();
  }
</script>

<Dialog title="Exclude this volume?" {onclose}>
  <p class="name">{volume.name}</p>
  <p class="muted">This deletes its images from your library{volume.hasMokuro ? ", along with its finished OCR output" : ""}. The files you originally imported from aren't touched.</p>
  {#snippet actions()}
    <button class="btn" onclick={onclose}>Keep</button>
    <button class="btn primary" onclick={confirm}>Exclude</button>
  {/snippet}
</Dialog>

<style>
  .name { font-weight: 700; margin-bottom: 8px; overflow-wrap: anywhere; }
</style>
