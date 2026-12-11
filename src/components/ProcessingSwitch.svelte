<script lang="ts">
  import { app } from "../lib/store.svelte";

  const connecting = $derived(app.colab.checking && !app.colab.email);
  const status = $derived(app.colab.email ? "Connected" : connecting ? "Connecting…" : "Not connected");
</script>

<div class="processing" role="radiogroup" aria-label="Processing">
  <span class="label">Processing:</span>
  <div class="options">
    <button role="radio" aria-checked={app.target === "local"} data-text="Local" title="Run OCR on this computer" onclick={() => app.setTarget("local")}>Local</button>
    <button role="radio" class:connecting aria-checked={app.target === "colab"} data-text="Colab" title="Run OCR on a Google Colab GPU" onclick={() => app.chooseColab()}>Colab</button>
  </div>
  <!-- Always as big as its longest text, and the status floats on top, so nothing moves. -->
  <div class="slot small">
    <span class="widest" aria-hidden="true">Not connected</span>
    {#if app.target === "colab"}
      <button class="status small" class:connecting class:off={!app.colab.email && !connecting} disabled={connecting} aria-live="polite" title={app.colab.email ?? "Connect Google account"} onclick={() => (app.colabDialog = true)}>{status}</button>
    {/if}
  </div>
</div>

<style>
  .processing { display: flex; align-items: center; gap: 8px; margin-right: 8px; }
  .label { font-weight: 500; }
  .options { display: flex; padding: 3px; border: 1px solid var(--line); border-radius: var(--radius); background: var(--surface-2); }
  .options button { min-height: 28px; padding: 0 12px; border-radius: 5px; color: var(--ink-2); font-weight: 500; }
  /* Reserves the width of the bold text, which the selected option has. */
  .options button::after { content: attr(data-text); display: block; height: 0; overflow: hidden; visibility: hidden; font-weight: 700; }
  .options button:hover { color: var(--ink); }
  .options button[aria-checked="true"] { background: var(--accent); color: var(--accent-ink); font-weight: 700; }
  .options button.connecting[aria-checked="true"] { background: var(--line); color: var(--ink-2); }
  .slot { position: relative; white-space: nowrap; }
  .widest { visibility: hidden; padding: 2px 4px; }
  .status { position: absolute; left: 0; top: 50%; transform: translateY(-50%); padding: 2px 4px; border-radius: 5px; color: var(--ready); text-decoration: underline; text-underline-offset: 3px; }
  .status.off { color: var(--danger); }
  .status.connecting { color: var(--ink-2); text-decoration: none; }
</style>
