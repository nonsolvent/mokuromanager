<script lang="ts">
  import { app, hasOcr, isActive, type Volume } from "../lib/store.svelte";
  import Dialog from "./Dialog.svelte";

  let { volumes, onclose }: { volumes: Volume[]; onclose: () => void } = $props();

  // svelte-ignore state_referenced_locally
  const targets = volumes.filter((v) => hasOcr(v) && !isActive(app.jobFor(v.path)));
  const one = targets.length === 1;

  function confirm() {
    app.removeOcrMany(targets);
    onclose();
  }
</script>

<Dialog title={one ? "Remove the OCR of this volume?" : `Remove the OCR of ${targets.length} volumes?`} {onclose}>
  {#if one}<p class="name">{targets[0].name}</p>{/if}
  <p class="muted">
    This deletes {one ? "its" : "their"} .mokuro, reader page and saved OCR pages.
    The images stay, so you can generate again.
  </p>
  {#snippet actions()}
    <button class="btn" onclick={onclose}>Keep</button>
    <button class="btn primary" onclick={confirm}>Remove OCR</button>
  {/snippet}
</Dialog>

<style>
  .name { font-weight: 700; margin-bottom: 8px; overflow-wrap: anywhere; }
</style>
