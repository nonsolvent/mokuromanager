<script lang="ts">
  import { app, isActive, type Volume } from "../lib/store.svelte";
  import Dialog from "./Dialog.svelte";

  let { volumes, onclose }: { volumes: Volume[]; onclose: () => void } = $props();

  // What the dialog was opened for; the selection may change behind it.
  // svelte-ignore state_referenced_locally
  const idle = volumes.filter((v) => !isActive(app.jobFor(v.path)));
  // svelte-ignore state_referenced_locally
  const busy = volumes.length - idle.length;
  const anyOcr = idle.some((v) => v.hasMokuro);

  function confirm() {
    app.excludeMany(idle);
    onclose();
  }
</script>

<Dialog title={idle.length === 1 ? "Exclude this volume?" : `Exclude ${idle.length} volumes?`} {onclose}>
  {#if idle.length === 1}<p class="name">{idle[0].name}</p>{/if}
  <p class="muted">
    This deletes {idle.length === 1 ? "its" : "their"} images from your library{anyOcr ? `, along with ${idle.length === 1 ? "its" : "their"} finished OCR output` : ""}.
    The files you originally imported from aren't touched.
  </p>
  {#if busy}<p class="muted small">{busy} selected {busy === 1 ? "volume has" : "volumes have"} OCR running and {busy === 1 ? "stays" : "stay"}.</p>{/if}
  {#snippet actions()}
    <button class="btn" onclick={onclose}>Keep</button>
    <button class="btn primary" onclick={confirm}>Exclude</button>
  {/snippet}
</Dialog>

<style>
  .name { font-weight: 700; margin-bottom: 8px; overflow-wrap: anywhere; }
  p + p { margin-top: 8px; }
</style>
