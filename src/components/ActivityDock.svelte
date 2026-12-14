<script lang="ts">
  import { app, isActive, type Export, type Job } from "../lib/store.svelte";
  import ColabLog from "./ColabLog.svelte";
  import Icon from "./Icon.svelte";

  let collapsed = $state(false);
  const activeCount = $derived(app.jobs.filter(isActive).length + app.exports.filter((e) => e.state === "running").length);
  const entries = $derived(app.jobs.length + app.exports.length);

  function megabytes(bytes: number) {
    return bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.round(bytes / 1e6)} MB`;
  }

  function exportDetail(entry: Export) {
    switch (entry.state) {
      case "running": return entry.total ? `${megabytes(entry.done)} of ${megabytes(entry.total)}` : "Starting";
      case "done": return `Saved as ${entry.file}`;
      case "cancelled": return "Cancelled";
      case "failed": return `Failed: ${entry.error}`;
    }
  }

  function duration(seconds: number) {
    const minutes = Math.round(seconds / 60);
    if (minutes < 60) return `${minutes} min`;
    return `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
  }

  const usesThisComputer = $derived(app.jobs.some((j) => isActive(j) && j.target === "local"));

  function where(job: Job) {
    const place = job.target === "colab" ? "Colab" : "Local";
    if (job.engine !== "fast") return place;
    return job.target === "colab" && job.machine === "cpu" ? `${place}, Fast, CPU` : `${place}, Fast`;
  }

  function detail(job: Job) {
    switch (job.state) {
      case "queued": return "Waiting";
      case "starting": return `Starting a ${job.machine === "cpu" ? "CPU" : "GPU"} machine`;
      case "installing": return job.engine === "fast" ? "Installing the Fast model. This takes a minute or two on each new machine." : "Installing mokuro. This takes a few minutes on each new machine.";
      case "uploading": return `Uploading page ${job.uploaded} of ${job.toUpload}`;
      case "loading": return job.engine === "fast" ? "Loading the Fast model" : "Loading OCR models";
      case "rendering": return "Writing reader files";
      case "cancelled": return "Cancelled";
      case "failed": return job.target === "colab" ? `Paused: ${job.error}. Finished pages are kept.` : `Failed: ${job.error}. Finished pages are kept, so generating again resumes here.`;
      case "done": return `Finished ${job.total} pages`;
      case "running": {
        const seconds = (job.total - job.done) * (job.secondsPerPage ?? 0);
        const left = !job.secondsPerPage ? "" : seconds < 60 ? " · under a minute left" : ` · about ${duration(seconds)} left`;
        return `Page ${job.done} of ${job.total}${left}`;
      }
    }
  }
</script>

{#if entries || app.modelProgress}
  <aside class="dock" aria-label="Activity">
    <div class="top">
      <button class="head" aria-expanded={!collapsed} onclick={() => (collapsed = !collapsed)}>
        <strong>Activity</strong>
        <span class="muted small">{activeCount ? `${activeCount} in progress` : `${entries} finished`}</span>
        <span class="chevron" class:up={collapsed}><Icon name="chevron" size={16} /></span>
      </button>
      {#if activeCount > 1}
        <button class="link" title="Cancel every queued and running job. Finished pages are kept." onclick={() => app.cancelAll()}>Cancel all</button>
      {/if}
    </div>
    {#if !collapsed}
    {#if app.modelProgress}
      {@const p = app.modelProgress}
      <div class="job">
        <div class="row"><span class="name">Downloading OCR models</span></div>
        <div class="muted small">{p.total ? `${Math.round(p.done / 1e6)} of ${Math.round(p.total / 1e6)} MB` : "Starting…"}</div>
        <div class="bar" class:indeterminate={!p.total}><i style:width={p.total ? `${(p.done / p.total) * 100}%` : undefined}></i></div>
      </div>
    {/if}
    {#each app.jobs as job (job.path)}
      <div class="job">
        <div class="row">
          <span class="name truncate" title={job.name}>{job.name}</span>
          {#if isActive(job)}
            <button class="icon-btn" aria-label="Cancel {job.name}" title="Cancel" onclick={() => app.cancelJob(job)}><Icon name="stop" size={16} /></button>
          {:else}
            {#if job.state === "done"}
              <button class="link" onclick={() => app.read(job.path)}>Read</button>
            {/if}
            <button class="icon-btn" aria-label="Dismiss {job.name}" title="Dismiss" onclick={() => app.dismissJob(job)}><Icon name="x" size={16} /></button>
          {/if}
        </div>
        <div class="small" class:muted={job.state !== "failed"} class:failed={job.state === "failed"} aria-live="polite">{#if isActive(job)}<strong>{where(job)}</strong>{" · "}{/if}{detail(job)}</div>
        {#if job.state === "failed" && job.target === "colab"}
          {#if job.openColab}
            <div class="choices"><button class="btn" onclick={() => app.openColabSite()}>Open Colab in browser</button></div>
          {/if}
          <div class="choices">
            <!-- The same model: only it can resume the pages Colab finished. -->
            <button class="btn" onclick={() => app.generate(job.path, "colab", job.engine, job.machine, "Retry on Colab")}>Retry on Colab</button>
            <button class="btn" onclick={() => app.generate(job.path, "local", job.engine, undefined, "Finish locally")}>Finish locally</button>
          </div>
        {/if}
        {#if job.state === "running"}
          <div class="bar"><i style:width="{job.total ? (job.done / job.total) * 100 : 0}%"></i></div>
        {:else if job.state === "uploading"}
          <div class="bar"><i style:width="{job.toUpload ? (job.uploaded / job.toUpload) * 100 : 0}%"></i></div>
        {:else if isActive(job) && job.state !== "queued"}
          <div class="bar indeterminate"><i></i></div>
        {/if}
      </div>
    {/each}
    {#each app.exports as entry (entry.id)}
      <div class="job">
        <div class="row">
          <span class="name truncate" title="Export {entry.name}">Export {entry.name}</span>
          {#if entry.state === "running"}
            <button class="icon-btn" aria-label="Cancel export of {entry.name}" title="Cancel" onclick={() => app.cancelExport(entry)}><Icon name="stop" size={16} /></button>
          {:else}
            <button class="icon-btn" aria-label="Dismiss export of {entry.name}" title="Dismiss" onclick={() => app.dismissExport(entry)}><Icon name="x" size={16} /></button>
          {/if}
        </div>
        <div class="small truncate" class:muted={entry.state !== "failed"} class:failed={entry.state === "failed"} title={exportDetail(entry)} aria-live="polite">{exportDetail(entry)}</div>
        {#if entry.state === "running"}
          <div class="bar" class:indeterminate={!entry.total}><i style:width={entry.total ? `${(entry.done / entry.total) * 100}%` : undefined}></i></div>
        {/if}
      </div>
    {/each}
    {#if app.colabLog.length}
      <ColabLog />
    {/if}
    {#if app.device && usesThisComputer}
      <div class="device muted small">Local OCR runs on {app.device === "cuda" ? "the NVIDIA GPU" : "the CPU"}</div>
    {/if}
    {/if}
  </aside>
{/if}

<style>
  .dock {
    position: absolute; right: 16px; bottom: 16px; z-index: 10; width: min(340px, calc(100% - 32px));
    max-height: calc(100% - 32px); overflow: auto; padding: 6px;
    border: 1px solid var(--line); border-radius: 10px; background: var(--surface); box-shadow: var(--shadow);
  }
  .top { display: flex; align-items: center; gap: 4px; }
  .head { flex: 1; min-width: 0; display: flex; align-items: center; gap: 10px; min-height: 34px; padding: 0 10px; border-radius: 6px; text-align: left; }
  .top .link { flex: none; white-space: nowrap; }
  .head:hover { background: var(--surface-2); }
  .chevron { display: inline-grid; margin-left: auto; color: var(--ink-2); }
  .chevron.up { transform: rotate(180deg); }
  /* minmax(0, ...): a long volume name is cut with "…" instead of widening the job past the dock. */
  .job { display: grid; grid-template-columns: minmax(0, 1fr); gap: 4px; padding: 9px 10px; border-top: 1px solid var(--line); }
  .row { display: flex; align-items: center; gap: 6px; min-height: 28px; }
  .name { flex: 1; min-width: 0; font-weight: 500; }
  .link { color: var(--accent); font-weight: 700; padding: 2px 6px; border-radius: 5px; }
  .link:hover { background: var(--accent-soft); }
  .failed { color: var(--danger); }
  .choices { display: flex; gap: 8px; margin-top: 4px; }
  .choices .btn { flex: 1; min-height: 32px; padding: 0 8px; font-size: 13px; }
  .device { padding: 6px 10px 5px; border-top: 1px solid var(--line); }
</style>
