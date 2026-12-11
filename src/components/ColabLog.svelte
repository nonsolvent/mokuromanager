<script lang="ts">
  import { app, isActive } from "../lib/store.svelte";

  let open = $state(false);
  let now = $state(Date.now());
  let view = $state<HTMLElement>();

  const job = $derived(app.jobs.find((j) => j.target === "colab" && isActive(j) && j.state !== "queued" && j.state !== "rendering"));

  $effect(() => {
    if (!job) return;
    now = Date.now();
    const timer = setInterval(() => (now = Date.now()), 1000);
    return () => clearInterval(timer);
  });

  // Keep the newest line in view.
  $effect(() => {
    app.colabLog.length;
    app.colabOutputAt;
    if (open && view) view.scrollTop = view.scrollHeight;
  });

  function ago(since: number) {
    const seconds = Math.max(0, Math.round((now - since) / 1000));
    return seconds < 60 ? `${seconds} s` : `${Math.floor(seconds / 60)} min`;
  }

  const health = $derived.by(() => {
    if (!job) return null;
    if (now - app.colabOutputAt < 60_000) return { text: `Working. Last update ${ago(app.colabOutputAt)} ago`, kind: "good" };
    if (now - app.colabAliveAt < 30_000) return { text: `Still connected. No new output for ${ago(app.colabOutputAt)}`, kind: "good" };
    // These two steps are single requests that say nothing until they finish.
    if (job.state === "starting") return { text: `Waiting for Google for ${ago(app.colabOutputAt)}. Gives up after 10 min`, kind: "wait" };
    if (job.state === "uploading") return { text: `Sending this part for ${ago(app.colabOutputAt)}. Gives up after 10 min`, kind: "wait" };
    return { text: `No response for ${ago(app.colabAliveAt)}. It may have disconnected`, kind: "bad" };
  });
</script>

<div class="colab-log">
  {#if health}<div class="health small {health.kind}"><i></i>{health.text}</div>{/if}
  {#if app.colabMachineOn && !job}
    <div class="idle small">
      <span>The Colab machine is on, ready for more. It may use your free quota while it waits.</span>
      <button class="toggle" onclick={() => app.shutDownColab()}>Shut down</button>
    </div>
  {/if}
  <button class="toggle small" aria-expanded={open} onclick={() => (open = !open)}>{open ? "Hide" : "Show"} Colab log</button>
  {#if open}
    <pre bind:this={view}>{app.colabLog.join("\n")}</pre>
  {/if}
</div>

<style>
  .colab-log { display: grid; gap: 4px; padding: 8px 10px; border-top: 1px solid var(--line); }
  .health { display: flex; align-items: center; gap: 7px; }
  .health i { width: 8px; height: 8px; flex: none; border-radius: 50%; background: currentColor; }
  .idle { display: flex; align-items: center; gap: 10px; }
  .idle .toggle { flex: none; }
  .good { color: var(--ready); }
  .wait { color: var(--ink-2); }
  .bad { color: var(--danger); }
  .toggle { justify-self: start; padding: 2px 0; color: var(--accent); font-weight: 700; }
  pre {
    margin: 0; max-height: 180px; overflow: auto; padding: 8px; border-radius: 6px; background: var(--surface-2);
    font: 11.5px/1.5 ui-monospace, monospace; white-space: pre-wrap; overflow-wrap: anywhere;
    user-select: text; -webkit-user-select: text;
  }
</style>
