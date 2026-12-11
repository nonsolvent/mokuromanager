<script lang="ts">
  import { onMount } from "svelte";
  import { pickFiles, pickFolder, retryBackend } from "./lib/backend";
  import { app, type Volume } from "./lib/store.svelte";
  import { theme } from "./lib/theme.svelte";
  import logo from "./assets/logo.svg?raw";
  import ActivityDock from "./components/ActivityDock.svelte";
  import ColabDialog from "./components/ColabDialog.svelte";
  import ConflictDialog from "./components/ConflictDialog.svelte";
  import Icon from "./components/Icon.svelte";
  import ImportTray from "./components/ImportTray.svelte";
  import ExcludeDialog from "./components/ExcludeDialog.svelte";
  import InfoDialog from "./components/InfoDialog.svelte";
  import ProcessingSwitch from "./components/ProcessingSwitch.svelte";
  import SetupDialog from "./components/SetupDialog.svelte";
  import VolumeCard from "./components/VolumeCard.svelte";
  import VolumeMenu from "./components/VolumeMenu.svelte";

  let menu = $state<{ path: string; x: number; y: number } | null>(null);
  let info = $state<Volume | null>(null);
  let excluding = $state<Volume | null>(null);

  const menuVolume = $derived(menu && app.volumes.find((v) => v.path === menu!.path));

  const groups = $derived.by(() => {
    const titled = new Map<string, Volume[]>();
    const standalone: Volume[] = [];
    for (const volume of app.volumes) {
      if (volume.title) titled.set(volume.title, [...(titled.get(volume.title) ?? []), volume]);
      else standalone.push(volume);
    }
    const result = [...titled].map(([title, volumes]) => ({ title, volumes }));
    if (standalone.length) result.push({ title: "Single volumes", volumes: standalone });
    return result;
  });

  const readyCount = $derived(app.volumes.filter((v) => v.hasMokuro).length);

  const addFiles = async () => app.addToTray(await pickFiles());
  const addFolder = async () => app.addToTray(await pickFolder());

  onMount(() => {
    app.start().catch((e) => (app.fatal = String(e)));
  });
</script>

{#if app.fatal}
  <main class="fatal">
    <Icon name="alert" size={32} />
    <h1>mokuro manager couldn't start</h1>
    {#if app.prepareFailed}<p>{app.prepareFailed}</p>{/if}
    <p class="muted">{app.fatal}</p>
    <button class="btn" onclick={retryBackend}>Try again</button>
  </main>
{:else if app.preparing && !app.loaded}
  <main class="preparing">
    <span class="logo big" aria-hidden="true">{@html logo}</span>
    <h1>Getting ready</h1>
    <p class="muted">This only happens on the first launch and after some updates.</p>
    <div class="bar indeterminate"><i></i></div>
    <p class="muted small" aria-live="polite">{app.preparing}</p>
  </main>
{:else}
  <div class="shell">
    <header class="top">
      <div class="brand">
        <span class="logo" aria-hidden="true">{@html logo}</span>
        <h1>mokuro manager</h1>
        {#if app.volumes.length}
          <span class="muted small count">{app.volumes.length} {app.volumes.length === 1 ? "volume" : "volumes"} · {readyCount} ready to read</span>
        {/if}
      </div>
      <div class="add">
        <ProcessingSwitch />
        <button class="btn" onclick={addFiles}><Icon name="file" />Pick files</button>
        <button class="btn" onclick={addFolder}><Icon name="folder" />Pick folders</button>
        {#if app.managed}
          <button class="btn" onclick={() => (app.setupDialog = true)}>{app.setup.working ? "Setting up…" : "Setup"}</button>
        {/if}
        <button
          class="btn square"
          onclick={() => theme.toggle()}
          aria-label="Switch to {theme.current === 'dark' ? 'light' : 'dark'} theme"
          title="Switch to {theme.current === 'dark' ? 'light' : 'dark'} theme"
        ><Icon name={theme.current === "dark" ? "sun" : "moon"} /></button>
      </div>
    </header>

    {#if !app.modelsReady && !app.modelProgress && app.target === "local" && !app.managed}
      <div class="setup">
        <div>
          <strong>One setup step left</strong>
          <p class="muted small">OCR needs two models, about 500 MB in total. You only download them once.</p>
        </div>
        <button class="btn primary" onclick={() => app.downloadModels().catch(() => {})}>Download models</button>
      </div>
    {/if}

    {#if app.loaded && !app.libraryFound}
      <div class="setup">
        <div>
          <strong>{app.library ? "Your library folder wasn't found" : "Choose where to keep your manga"}</strong>
          <p class="muted small">{app.library ? `${app.library}. If it's on another drive, connect it and come back to this window.` : "The app couldn't create a folder next to itself."}</p>
        </div>
        <button class="btn primary" onclick={() => app.chooseLibrary()}>Choose folder</button>
      </div>
    {/if}

    <div class="stage">
    <main class="library">
      {#if app.loaded && !app.volumes.length}
        <div class="empty">
          <div class="drop-mark"><Icon name="plus" size={28} /></div>
          <h2>Add your first manga</h2>
          <p class="muted">Drag files or folders here, or use <button class="inline" onclick={addFiles}>pick files</button> / <button class="inline" onclick={addFolder}>pick folders</button>.</p>
          <p class="muted small">Images, folders, .zip and .rar all work.</p>
        </div>
      {/if}
      {#each groups as group (group.title)}
        <section>
          <h2 class="group-title"><span class="truncate">{group.title}</span> <span class="muted small">{group.volumes.length}</span></h2>
          <div class="grid">
            {#each group.volumes as volume (volume.path)}
              <VolumeCard {volume} onopen={(v, x, y) => (menu = { path: v.path, x, y })} />
            {/each}
          </div>
        </section>
      {/each}
    </main>
    <ActivityDock />
    </div>

    {#if app.tray.length}
      <ImportTray />
    {/if}
  </div>

  {#if menu && menuVolume}
    <VolumeMenu volume={menuVolume} x={menu.x} y={menu.y} onclose={() => (menu = null)} oninfo={(v) => (info = v)} onexclude={(v) => (excluding = v)} />
  {/if}
  {#if info}
    <InfoDialog volume={info} onclose={() => (info = null)} />
  {/if}
  {#if excluding}
    <ExcludeDialog volume={excluding} onclose={() => (excluding = null)} />
  {/if}
  {#if app.setupDialog}
    <SetupDialog onclose={() => app.closeSetup()} />
  {/if}
  {#if app.colabDialog}
    <ColabDialog onclose={() => (app.colabDialog = false)} />
  {/if}
  {#if app.pendingImport}
    <ConflictDialog conflicts={app.pendingImport.conflicts} />
  {/if}
  {#if app.dragging}
    <div class="drop-overlay"><div><Icon name="plus" size={32} /><p>Drop to add to the import list</p></div></div>
  {/if}

  <div class="notices" aria-live="assertive">
    {#each app.notices as notice (notice.id)}
      <div class="notice {notice.kind}">
        <Icon name={notice.kind === "error" ? "alert" : "check"} />
        <span>{notice.text}</span>
        <button class="icon-btn" aria-label="Dismiss" onclick={() => app.dismissNotice(notice.id)}><Icon name="x" size={16} /></button>
      </div>
    {/each}
    {#if app.exporting}
      <div class="notice info"><span>Exporting {app.exporting}…</span></div>
    {/if}
  </div>
{/if}

<style>
  .shell { position: relative; display: flex; flex-direction: column; height: 100%; }
  .top { flex: none; display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; padding: 14px 22px; }
  .brand { display: flex; align-items: center; gap: 10px; min-width: 0; }
  .logo { width: 44px; height: 44px; flex: none; display: block; }
  .logo :global(svg) { display: block; width: 100%; height: 100%; shape-rendering: geometricPrecision; }
  .logo :global(path) { fill: var(--accent); }
  .square { width: 36px; padding: 0; }
  h1 { font-size: 18px; font-weight: 700; white-space: nowrap; }
  .count { margin-left: 6px; white-space: nowrap; }
  .add { display: flex; gap: 8px; flex-wrap: wrap; }

  .setup {
    flex: none; display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap;
    margin: 0 22px 8px; padding: 12px 16px; border-radius: var(--radius); background: var(--accent-soft);
  }

  .stage { position: relative; flex: 1; min-height: 0; }
  .library { height: 100%; overflow-y: auto; padding: 6px 22px 28px; }
  section + section { margin-top: 30px; }
  .group-title { display: flex; align-items: baseline; gap: 10px; margin-bottom: 14px; font-size: 16px; font-weight: 700; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(148px, 1fr)); gap: 24px 20px; }

  .empty {
    display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; height: 100%; min-height: 300px;
    text-align: center;
  }
  .drop-mark {
    display: grid; place-items: center; width: 72px; height: 72px; margin-bottom: 10px;
    border: 2px dashed var(--line); border-radius: 14px; color: var(--ink-2);
  }
  .empty h2 { font-size: 20px; font-weight: 700; }
  .inline { color: var(--accent); font-weight: 700; text-decoration: underline; text-underline-offset: 3px; padding: 0; }

  .drop-overlay {
    position: fixed; inset: 12px; z-index: 30; display: grid; place-items: center; pointer-events: none;
    border: 3px dashed var(--accent); border-radius: 14px; background: var(--overlay); color: #fff; text-align: center; font-size: 18px; font-weight: 700;
  }

  .notices { position: fixed; left: 16px; bottom: 16px; z-index: 40; display: grid; gap: 8px; width: min(420px, calc(100vw - 32px)); }
  .notice {
    display: flex; align-items: flex-start; gap: 10px; padding: 10px 10px 10px 12px; border-radius: var(--radius);
    background: var(--surface); border: 1px solid var(--line); box-shadow: var(--shadow); overflow-wrap: anywhere;
  }
  .notice span { flex: 1; min-width: 0; }
  .notice.error { background: var(--danger-soft); border-color: var(--danger); }
  .notice.error > :global(svg) { color: var(--danger); flex: none; margin-top: 1px; }
  .notice.info > :global(svg) { color: var(--ready); flex: none; margin-top: 1px; }

  .fatal { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; height: 100%; padding: 24px; text-align: center; color: var(--danger); }
  .preparing { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px; height: 100%; padding: 24px; text-align: center; }
  .preparing .bar { width: min(320px, 80vw); }
  .preparing p { overflow-wrap: anywhere; }
  .logo.big { width: 72px; height: 72px; }
  .fatal h1 { color: var(--ink); }
</style>
