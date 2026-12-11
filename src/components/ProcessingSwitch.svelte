<script lang="ts">
  import { app } from "../lib/store.svelte";

  const status = $derived(app.colab.email ? "Connected" : app.colab.checking ? "Checking…" : "Not connected");
</script>

<div class="processing" role="radiogroup" aria-label="Processing">
  <span class="label">Processing:</span>
  <div class="options">
    <button role="radio" aria-checked={app.target === "local"} title="Run OCR on this computer" onclick={() => app.setTarget("local")}>Local</button>
    <button role="radio" aria-checked={app.target === "colab"} title="Run OCR on a Google Colab GPU" onclick={() => app.chooseColab()}>Colab</button>
  </div>
  {#if app.target === "colab"}
    <button class="status small" class:off={!app.colab.email} title={app.colab.email ?? "Connect Google account"} onclick={() => (app.colabDialog = true)}>{status}</button>
  {/if}
</div>

<style>
  .processing { display: flex; align-items: center; gap: 8px; margin-right: 8px; }
  .label { font-weight: 500; }
  .options { display: flex; padding: 3px; border: 1px solid var(--line); border-radius: var(--radius); background: var(--surface-2); }
  .options button { min-height: 28px; padding: 0 12px; border-radius: 5px; color: var(--ink-2); font-weight: 500; }
  .options button:hover { color: var(--ink); }
  .options button[aria-checked="true"] { background: var(--accent); color: var(--accent-ink); font-weight: 700; }
  .status { padding: 2px 4px; border-radius: 5px; color: var(--ready); text-decoration: underline; text-underline-offset: 3px; }
  .status.off { color: var(--danger); }
</style>
