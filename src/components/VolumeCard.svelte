<script lang="ts">
  import { app, isActive, type Volume } from "../lib/store.svelte";
  import Icon from "./Icon.svelte";

  let { volume, selected, onpick, onmenu }: {
    volume: Volume; selected: boolean;
    /** Left click or Enter, with its modifier keys. x/y: where a menu would open. */
    onpick: (volume: Volume, event: MouseEvent, x: number, y: number) => void;
    onmenu: (volume: Volume, x: number, y: number) => void;
  } = $props();

  const job = $derived(app.jobFor(volume.path));
  const active = $derived(isActive(job));
  const percent = $derived(job && job.total ? (job.done / job.total) * 100 : 0);
  const thumb = $derived(app.thumbs[volume.cover]);

  const status = $derived.by(() => {
    if (job?.state === "queued") return { text: "Queued", kind: "busy" };
    if (job?.state === "starting" || job?.state === "installing") return { text: "Starting Colab", kind: "busy" };
    if (job?.state === "uploading") return { text: "Uploading", kind: "busy" };
    if (job?.state === "loading") return { text: "Loading models", kind: "busy" };
    if (job?.state === "running") return { text: `${job.done} / ${job.total}`, kind: "busy" };
    if (job?.state === "rendering") return { text: "Finishing", kind: "busy" };
    if (volume.hasMokuro) return { text: "Ready", kind: "ready" };
    if (job?.state === "failed") return { text: job.target === "colab" ? "Paused" : "Failed", kind: "failed" };
    return null;
  });

  function where(event: MouseEvent): [number, number] {
    const rect = (event.currentTarget as HTMLElement).getBoundingClientRect();
    const fromKeyboard = event.detail === 0 && event.type === "click";
    return fromKeyboard ? [rect.left + 12, rect.top + 12] : [event.clientX, event.clientY];
  }
</script>

<button
  class="card" class:selected data-path={volume.path} aria-haspopup="menu" aria-pressed={selected} title={volume.name}
  onclick={(e) => onpick(volume, e, ...where(e))}
  oncontextmenu={(e) => { e.preventDefault(); onmenu(volume, ...where(e)); }}
>
  <span class="cover" class:dim={!volume.hasMokuro && !active}>
    {#if thumb}
      <img src={thumb} alt="" draggable="false" />
    {/if}
    {#if status}
      <span class="badge {status.kind}">
        {#if status.kind === "ready"}<Icon name="check" size={13} />{/if}
        {#if status.kind === "failed"}<Icon name="alert" size={13} />{/if}
        {status.text}
      </span>
    {/if}
    {#if active && job?.state !== "queued"}
      <span class="bar on-cover" class:indeterminate={job?.state !== "running"}>
        <i style:width={job?.state === "running" ? `${percent}%` : undefined}></i>
      </span>
    {/if}
  </span>
  {#if app.showNames}<span class="name truncate">{volume.name}</span>{/if}
  {#if app.showPages}<span class="pages muted small">{volume.pages} {volume.pages === 1 ? "page" : "pages"}</span>{/if}
</button>

<style>
  .card { display: flex; flex-direction: column; text-align: left; min-width: 0; padding: 0; border-radius: var(--radius); }
  .cover {
    position: relative; display: block; aspect-ratio: 5 / 7; overflow: hidden;
    border-radius: 5px; background: var(--surface-2); box-shadow: var(--shadow);
    transition: transform 160ms ease-out, box-shadow 160ms ease-out;
  }
  .card:hover .cover { transform: translateY(-3px); }
  .card.selected .cover { outline: 3px solid var(--accent); outline-offset: 2px; }
  .card.selected .name, .card.selected .pages { color: var(--accent); }
  .pages { margin-top: 9px; }
  .name + .pages { margin-top: 0; }
  img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .dim img { filter: saturate(0.72); }
  .badge {
    position: absolute; left: 7px; bottom: 9px; display: inline-flex; align-items: center; gap: 4px;
    padding: 2px 8px; border-radius: 5px; font-size: 12px; font-weight: 700; font-variant-numeric: tabular-nums;
    background: var(--surface); box-shadow: 0 1px 3px rgb(0 0 0 / 0.35);
  }
  .badge.ready { color: var(--ready); }
  .badge.busy { color: var(--accent); }
  .badge.failed { color: var(--danger); }
  .on-cover { position: absolute; left: 0; right: 0; bottom: 0; border-radius: 0; background: rgb(0 0 0 / 0.35); }
  .name { margin-top: 9px; font-weight: 500; }
</style>
