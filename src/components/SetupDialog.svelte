<script lang="ts">
  import { version } from "../../package.json";
  import { app, localParts, type ColabMachine, type Model, type Part } from "../lib/store.svelte";
  import Dialog from "./Dialog.svelte";

  let { onclose }: { onclose: () => void } = $props();

  const models: { model: Model; name: string; about: string }[] = [
    { model: "legacy", name: "Best", about: "mokuro with a retrained manga-ocr (CPT-flex). Slower on a CPU." },
    { model: "fast", name: "Fast", about: "bokuno with PP-OCRv6. Several times faster on a CPU and much smaller, slightly less accurate." },
  ];
  const machines: { machine: ColabMachine; name: string; about: string }[] = [
    { machine: "gpu", name: "GPU", about: "A free T4 GPU." },
    { machine: "cpu", name: "CPU", about: "Needs no GPU quota. A free Colab CPU machine has 2 cores." },
  ];

  // Sizes: Legacy local and Colab are measured; the Fast env is measured (343 MB); NVIDIA sizes are estimates.
  const rows = $derived.by((): { part: Part; name: string; about: string }[] => {
    const [cpu, gpu] = localParts(app.model);
    const fast = app.model === "fast";
    return [
      { part: cpu, name: "Local processing", about: `OCR on this computer, works offline. About ${fast ? "350 MB" : "2 GB"}.` },
      { part: gpu, name: "NVIDIA support", about: fast ? "Uses the NVIDIA GPU. About 1.5 GB more." : "Faster local processing. About 6 GB more." },
      { part: "colab", name: "Google Colab", about: "OCR on a free Google machine. Needs a Google account. About 100 MB." },
    ];
  });

  // "Skip for now" only makes sense the first time Setup opens, before anything is chosen in it.
  const firstVisit = (() => {
    try {
      return !localStorage.getItem("setup-seen");
    } catch {
      return false;
    }
  })();
  let touched = $state(false);
  const changed = <T,>(action: (value: T) => unknown) => (value: T) => {
    touched = true;
    action(value);
  };

  // Pages at once: uncapped. Measured: about 390 MB per page in progress (sample pages); more pages than
  // the CPU has threads only adds switching between them.
  const MB_PER_PAGE = 400;
  const memoryGb = $derived(((app.fastWorkers * MB_PER_PAGE) / 1000).toFixed(1));

  const working = $derived(app.setup.working);
  const progress = $derived(app.setupProgress);
  const nothingYet = $derived(!app.setup.parts[localParts(app.model)[0]]?.installed && !app.setup.parts.colab?.installed);

  // An install of the other model keeps running when the switch changes; it stays visible here.
  const names: Record<Part, string> = {
    local: "Local processing (Best)", nvidia: "NVIDIA support (Best)", colab: "Google Colab",
    fast: "Local processing (Fast)", fastNvidia: "NVIDIA support (Fast)",
  };
  const hiddenWork = $derived(working && !rows.some((r) => r.part === working) ? working : null);

  function about(part: Part, text: string) {
    if (part !== "nvidia" && part !== "fastNvidia") return text;
    const { gpu, problem } = app.setup.parts[part] ?? {};
    return problem ? `${problem}.` : `${gpu}. ${text}`;
  }
</script>

{#snippet choice<T extends string>(label: string, options: { value: T; name: string }[], current: T, pick: (value: T) => void)}
  <div class="choice" role="radiogroup" aria-label={label}>
    {#each options as option (option.value)}
      <button role="radio" aria-checked={current === option.value} data-text={option.name} onclick={() => pick(option.value)}>{option.name}</button>
    {/each}
  </div>
{/snippet}

{#snippet progressBar()}
  <div class="progress">
    <div class="bar" class:indeterminate={!progress?.total}><i style:width={progress?.total ? `${(progress.done / progress.total) * 100}%` : undefined}></i></div>
    <p class="muted small" aria-live="polite">
      {progress?.text ?? "Starting…"}{progress?.total ? ` · ${Math.round(progress.done / 1e6)} of ${Math.round(progress.total / 1e6)} MB` : ""}
    </p>
  </div>
{/snippet}

<Dialog title="Setup" {onclose}>
  <div class="model">
    <div class="model-head">
      <strong>Model</strong>
      {@render choice("Model", models.map((m) => ({ value: m.model, name: m.name })), app.model, changed((m: Model) => app.setModel(m)))}
    </div>
    <p class="muted small">{models.find((m) => m.model === app.model)?.about}</p>
    {#if app.model === "fast"}
      <div class="model-head">
        <label class="check small">
          <input type="checkbox" checked={app.fastMulti} onchange={(e) => { touched = true; app.setFastMulti(e.currentTarget.checked); }} />
          Read several pages at once
        </label>
        <input class="count" type="number" min="1" step="1" aria-label="Pages at once" disabled={!app.fastMulti}
          placeholder={String(app.defaultFastWorkers)} value={app.fastWorkersCustom ?? ""}
          onchange={(e) => { touched = true; const v = e.currentTarget.value.trim(); app.setFastWorkersCustom(v === "" ? null : Number(v)); e.currentTarget.value = app.fastWorkersCustom === null ? "" : String(app.fastWorkersCustom); }} />
      </div>
      <p class="muted small">
        On the CPU this uses more of its cores; with an NVIDIA GPU, the CPU prepares some pages while the GPU reads others.
        Empty field: {app.defaultFastWorkers}, half of this CPU's {app.physicalCores} cores.
        Each page in progress runs its own copy of the model{app.fastWorkers > 1 ? `: about ${memoryGb} GB of memory for ${app.fastWorkers}` : ", about 0.4 GB of memory"},
        and with NVIDIA also some GPU memory (not yet tested on a GPU).
      </p>
      {#if app.fastMulti && app.fastWorkers > app.logicalCores}
        <p class="warn small">This CPU has {app.logicalCores} threads. More pages at once than that is usually slower, not faster.</p>
      {/if}
    {/if}
  </div>

  <div class="auto">
    <label class="check small">
      <input type="checkbox" checked={app.autoGenerate} onchange={(e) => { touched = true; app.setAutoGenerate(e.currentTarget.checked); }} />
      Generate new imports automatically
    </label>
    <p class="muted small">Imported volumes without a .mokuro are queued right away, with the model and Local or Colab choice of that moment.</p>
  </div>

  {#if !app.managed}
    <p class="muted small">This copy runs from its project folder, where the packages are managed by hand (see AGENTS.md).</p>
  {:else}
    {#if hiddenWork}
      <div class="elsewhere">
        <div class="text"><strong>Setting up: {names[hiddenWork]}</strong></div>
        <button class="btn" onclick={() => app.cancelSetup()}>Cancel</button>
        {@render progressBar()}
      </div>
    {/if}
    {#if nothingYet}
      <p class="muted">Choose how to run OCR. You can already import and read without it.</p>
      <button class="btn primary all" disabled={!!working} onclick={() => { touched = true; app.installEverything(); }}>Set up everything for this computer</button>
    {/if}
    <ul>
      {#each rows.filter((r) => !r.part.toLowerCase().includes("nvidia") || app.setup.parts[r.part]) as { part, name, about: text } (part)}
        {@const state = app.setup.parts[part]}
        <li>
          <div class="text">
            <strong>{name}</strong>{#if state?.installed}<span class="on small">Enabled</span>{/if}
            <p class="muted small">{about(part, text)}</p>
          </div>
          {#if working === part}
            <button class="btn" onclick={() => app.cancelSetup()}>Cancel</button>
          {:else if state?.installed}
            {#if state.outdated}<button class="btn primary" disabled={!!working} onclick={() => { touched = true; app.install(part); }}>Update</button>{/if}
            <button class="btn" disabled={!!working} onclick={() => { touched = true; app.remove(part); }}>Remove</button>
          {:else}
            <button class="btn" disabled={!!working || !!state?.problem} onclick={() => { touched = true; app.install(part); }}>Enable</button>
          {/if}
          {#if part === "colab"}
            <div class="machine">
              {#if app.model === "fast"}
                <span class="small">Colab machine</span>
                {@render choice("Colab machine", machines.map((m) => ({ value: m.machine, name: m.name })), app.colabMachine, changed((m: ColabMachine) => app.setColabMachine(m)))}
                <p class="muted small">{machines.find((m) => m.machine === app.colabMachine)?.about}</p>
                <label class="check small">
                  <input type="checkbox" checked={app.colabMulti} onchange={(e) => { touched = true; app.setColabMulti(e.currentTarget.checked); }} />
                  Read several pages at once: one per CPU of the Colab machine (usually 2)
                </label>
              {:else}
                <p class="muted small">The Best model runs on a free T4 GPU.</p>
              {/if}
            </div>
          {/if}
          {#if working === part}
            {@render progressBar()}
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
  {/if}
  <p class="muted small version">mokuro manager {version}</p>

  {#snippet actions()}
    <button class="btn" onclick={onclose}>
      {working ? "Continue in background" : touched ? "Done" : firstVisit && nothingYet && app.managed ? "Skip for now" : "Close"}
    </button>
  {/snippet}
</Dialog>

<style>
  .model { margin-top: 4px; display: grid; gap: 6px; }
  .model-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .auto { margin-top: 14px; display: grid; gap: 4px; }
  .auto p { margin: 0; }
  .choice { display: inline-flex; padding: 3px; border: 1px solid var(--line); border-radius: var(--radius); background: var(--surface-2); }
  .choice button { min-height: 28px; padding: 0 12px; border-radius: 5px; color: var(--ink-2); font-weight: 500; }
  /* Reserves the width of the bold text, which the selected option has, so nothing moves. */
  .choice button::after { content: attr(data-text); display: block; height: 0; overflow: hidden; visibility: hidden; font-weight: 700; }
  .choice button:hover { color: var(--ink); }
  .choice button[aria-checked="true"] { background: var(--accent); color: var(--accent-ink); font-weight: 700; }
  .all { width: 100%; margin-top: 14px; }
  ul { list-style: none; margin: 12px 0; padding: 0; }
  li { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 12px 0; border-top: 1px solid var(--line); }
  li:last-child { border-bottom: 1px solid var(--line); }
  .text { flex: 1; min-width: 0; }
  .on { margin-left: 8px; color: var(--ready); font-weight: 700; }
  .path { overflow-wrap: anywhere; }
  .version { margin-top: 12px; }
  .machine { flex-basis: 100%; display: flex; flex-wrap: wrap; align-items: center; gap: 4px 10px; }
  .machine p, .machine .check { flex-basis: 100%; margin: 0; }
  .progress { flex-basis: 100%; display: grid; gap: 6px; overflow-wrap: anywhere; }
  .check { display: inline-flex; align-items: center; gap: 6px; cursor: pointer; }
  .check input { width: 16px; height: 16px; accent-color: var(--accent); margin: 0; }
  .count { width: 4.5em; min-height: 30px; padding: 0 8px; border: 1px solid var(--line); border-radius: var(--radius); background: var(--surface); color: var(--ink); font: inherit; text-align: center; }
  .count::placeholder { color: var(--ink-2); opacity: 0.7; }
  .count:disabled { opacity: 0.5; }
  .warn { color: var(--danger); margin: 0; }
  .elsewhere { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 12px; padding: 10px 12px; border: 1px solid var(--line); border-radius: var(--radius); background: var(--surface-2); }
</style>
