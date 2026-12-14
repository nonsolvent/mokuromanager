<script lang="ts">
  import { app } from "../lib/store.svelte";
  import Icon from "./Icon.svelte";

  const pathParts = (path: string) => {
    const index = Math.max(path.lastIndexOf("/"), path.lastIndexOf("\\"));
    return { dir: path.slice(0, index + 1), name: path.slice(index + 1) };
  };
  const iconFor = (path: string) => {
    const lower = path.toLowerCase();
    if (lower.endsWith(".zip") || lower.endsWith(".rar")) return "archive";
    return /\.[a-z0-9]{2,5}$/.test(lower) ? "file" : "folder";
  };
  const looseCount = $derived(app.tray.filter((p) => iconFor(p) === "file").length);
  const mb = (bytes: number) => (bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.round(bytes / 1e6)} MB`);
  const progress = $derived(app.importing && app.importProgress?.total ? app.importProgress : null);
</script>

<section class="tray" aria-label="Files to import">
  <header>
    <h2>Ready to import <span class="muted">{app.tray.length}</span></h2>
    {#if looseCount > 1}
      <span class="muted small">{looseCount} loose files will become one volume</span>
    {/if}
  </header>
  <ul>
    {#each app.tray as path (path)}
      {@const parts = pathParts(path)}
      <li>
        <span class="kind muted"><Icon name={iconFor(path)} /></span>
        <span class="truncate" title={path}><span class="muted">{parts.dir}</span>{parts.name}</span>
        <button class="icon-btn" aria-label="Remove {parts.name}" disabled={app.importing} onclick={() => app.removeFromTray(path)}><Icon name="x" size={16} /></button>
      </li>
    {/each}
  </ul>
  <footer>
    {#if progress}
      <div class="progress">
        <span class="small muted">{progress.stage === "unpack" ? "Unpacking" : "Copying"} {mb(progress.done)} of {mb(progress.total)}</span>
        <!-- The text stays outside the progressbar role: its contents are hidden from screen readers. -->
        <div class="bar" role="progressbar" aria-label="Import" aria-valuemin="0" aria-valuemax={progress.total} aria-valuenow={progress.done}>
          <i style:width="{(100 * progress.done) / progress.total}%"></i>
        </div>
      </div>
    {/if}
    <button class="btn" disabled={app.importing} onclick={() => app.clearTray()}>Clear</button>
    <button class="btn primary" disabled={app.importing} onclick={() => app.processTray()}>
      {app.importing ? "Processing…" : "Process files"}
    </button>
  </footer>
</section>

<style>
  .tray { flex: none; display: flex; flex-direction: column; max-height: 42%; background: var(--surface); border-top: 1px solid var(--line); }
  header { display: flex; align-items: baseline; flex-wrap: wrap; gap: 4px 14px; padding: 14px 22px 8px; }
  h2 { font-size: 15px; font-weight: 700; }
  ul { list-style: none; margin: 0; padding: 0 14px; overflow: auto; min-height: 0; }
  li { display: flex; align-items: center; gap: 10px; min-height: 36px; padding: 0 8px; border-radius: 6px; }
  li:hover { background: var(--surface-2); }
  li .truncate { flex: 1; min-width: 0; }
  .kind { display: inline-grid; flex: none; }
  footer { display: flex; justify-content: flex-end; align-items: center; gap: 8px; padding: 10px 22px 14px; }
  .progress { flex: 1; min-width: 0; display: grid; gap: 5px; margin-right: 12px; }
</style>
