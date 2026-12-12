<script lang="ts">
  import { version } from "../../package.json";
  import { app, type Part } from "../lib/store.svelte";
  import Dialog from "./Dialog.svelte";

  let { onclose }: { onclose: () => void } = $props();

  // Local and Colab sizes are measured. NVIDIA is estimated from the development environment.
  const rows: { part: Part; name: string; about: string }[] = [
    { part: "local", name: "Local processing", about: "OCR on this computer, works offline. About 2 GB." },
    { part: "nvidia", name: "NVIDIA support", about: "Faster local processing. About 6 GB more." },
    { part: "colab", name: "Google Colab", about: "OCR on a free Google GPU. Needs a Google account. About 100 MB." },
  ];

  const working = $derived(app.setup.working);
  const progress = $derived(app.setupProgress);
  const nothingYet = $derived(!app.setup.parts.local?.installed && !app.setup.parts.colab?.installed);

  function about(part: Part, text: string) {
    const { gpu, problem } = app.setup.parts.nvidia ?? {};
    if (part !== "nvidia") return text;
    return problem ? `${problem}.` : `${gpu}. ${text}`;
  }
</script>

<Dialog title="Setup" {onclose}>
  {#if nothingYet}
    <p class="muted">Choose how to run OCR. You can already import and read without it.</p>
    <button class="btn primary all" disabled={!!working} onclick={() => app.installEverything()}>Set up everything for this computer</button>
  {/if}
  <ul>
    {#each rows.filter((r) => r.part !== "nvidia" || app.setup.parts.nvidia) as { part, name, about: text } (part)}
      {@const state = app.setup.parts[part]}
      <li>
        <div class="text">
          <strong>{name}</strong>{#if state?.installed}<span class="on small">Enabled</span>{/if}
          <p class="muted small">{about(part, text)}</p>
        </div>
        {#if working === part}
          <button class="btn" onclick={() => app.cancelSetup()}>Cancel</button>
        {:else if state?.installed}
          {#if state.outdated}<button class="btn primary" disabled={!!working} onclick={() => app.install(part)}>Update</button>{/if}
          <button class="btn" disabled={!!working} onclick={() => app.remove(part)}>Remove</button>
        {:else}
          <button class="btn" disabled={!!working || !!state?.problem} onclick={() => app.install(part)}>Enable</button>
        {/if}
        {#if working === part}
          <div class="progress">
            <div class="bar" class:indeterminate={!progress?.total}><i style:width={progress?.total ? `${(progress.done / progress.total) * 100}%` : undefined}></i></div>
            <p class="muted small" aria-live="polite">
              {progress?.text ?? "Starting…"}{progress?.total ? ` · ${Math.round(progress.done / 1e6)} of ${Math.round(progress.total / 1e6)} MB` : ""}
            </p>
          </div>
        {/if}
      </li>
    {/each}
    <li>
      <div class="text">
        <strong>Library folder</strong>
        <p class="muted small path">{app.library ?? "Not chosen yet"}</p>
      </div>
      <button class="btn" onclick={() => app.chooseLibrary()}>Change</button>
    </li>
  </ul>
  <p class="muted small">Changing the library folder doesn't move your manga. Move it yourself first, then choose the new place.</p>
  <p class="muted small version">mokuro manager {version}</p>

  {#snippet actions()}
    <button class="btn" onclick={onclose}>{working ? "Continue in background" : nothingYet ? "Skip for now" : "Close"}</button>
  {/snippet}
</Dialog>

<style>
  .all { width: 100%; margin-top: 14px; }
  ul { list-style: none; margin: 12px 0; padding: 0; }
  li { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 12px 0; border-top: 1px solid var(--line); }
  li:last-child { border-bottom: 1px solid var(--line); }
  .text { flex: 1; min-width: 0; }
  .on { margin-left: 8px; color: var(--ready); font-weight: 700; }
  .path { overflow-wrap: anywhere; }
  .version { margin-top: 12px; }
  .progress { flex-basis: 100%; display: grid; gap: 6px; overflow-wrap: anywhere; }
</style>
