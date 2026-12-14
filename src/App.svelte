<script lang="ts">
  import { onMount } from "svelte";
  import { SvelteSet } from "svelte/reactivity";
  import { pickFiles, pickFolder, retryBackend } from "./lib/backend";
  import { app, type Volume } from "./lib/store.svelte";
  import logo from "./assets/logo.svg?raw";
  import ActivityDock from "./components/ActivityDock.svelte";
  import ColabDialog from "./components/ColabDialog.svelte";
  import ConflictDialog from "./components/ConflictDialog.svelte";
  import DisplayMenu from "./components/DisplayMenu.svelte";
  import Icon from "./components/Icon.svelte";
  import ImportTray from "./components/ImportTray.svelte";
  import ExcludeDialog from "./components/ExcludeDialog.svelte";
  import InfoDialog from "./components/InfoDialog.svelte";
  import MoveDialog from "./components/MoveDialog.svelte";
  import MoveTitleDialog from "./components/MoveTitleDialog.svelte";
  import NumberDialog from "./components/NumberDialog.svelte";
  import RenameTitleDialog from "./components/RenameTitleDialog.svelte";
  import RemoveOcrDialog from "./components/RemoveOcrDialog.svelte";
  import ProcessingSwitch from "./components/ProcessingSwitch.svelte";
  import SetupDialog from "./components/SetupDialog.svelte";
  import VolumeCard from "./components/VolumeCard.svelte";
  import VolumeMenu from "./components/VolumeMenu.svelte";

  let menu = $state<{ paths: string[]; x: number; y: number } | null>(null);
  let info = $state<Volume | null>(null);
  let excluding = $state<Volume[] | null>(null);
  let removingOcr = $state<Volume[] | null>(null);
  let moving = $state<Volume | null>(null);
  let movingMany = $state<Volume[] | null>(null);
  let numbering = $state<Volume[] | null>(null);
  let renamingTitle = $state<string | null>(null);
  let display = $state<{ right: number; top: number } | null>(null);

  function openDisplay(event: MouseEvent) {
    const box = (event.currentTarget as HTMLElement).getBoundingClientRect();
    display = { right: Math.max(8, innerWidth - box.right), top: box.bottom + 6 };
  }

  const menuVolumes = $derived(
    menu ? menu.paths.map((p) => app.volumes.find((v) => v.path === p)).filter((v): v is Volume => !!v) : [],
  );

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

  // Selection, as in a file explorer: click, Ctrl+click toggles, Shift+click a range, Ctrl+A, a rectangle.
  const selected = new SvelteSet<string>();
  let anchor: string | null = null;
  const order = $derived(groups.flatMap((g) => g.volumes.map((v) => v.path)));

  $effect(() => {
    const present = new Set(app.volumes.map((v) => v.path));
    for (const path of [...selected]) if (!present.has(path)) selected.delete(path);
  });

  function selectOnly(path: string) {
    selected.clear();
    selected.add(path);
    anchor = path;
  }

  function selectRange(path: string, keep: boolean) {
    const from = order.indexOf(anchor ?? path);
    const to = order.indexOf(path);
    if (!keep) selected.clear();
    for (const p of order.slice(Math.min(from, to), Math.max(from, to) + 1)) selected.add(p);
  }

  /** Left click (or Enter). Without Ctrl or Shift it selects only this one and opens its menu, as before. */
  function pick(volume: Volume, event: MouseEvent, x: number, y: number) {
    const toggle = event.ctrlKey || event.metaKey;
    if (event.shiftKey) return selectRange(volume.path, toggle);
    if (toggle) {
      if (selected.has(volume.path)) selected.delete(volume.path);
      else selected.add(volume.path);
      anchor = volume.path;
      return;
    }
    selectOnly(volume.path);
    menu = { paths: [volume.path], x, y };
  }

  /** A series heading: click selects the whole series, Ctrl toggles it, Shift adds it. */
  function pickSeries(volumes: Volume[], event: MouseEvent) {
    const paths = volumes.map((v) => v.path);
    const all = paths.every((p) => selected.has(p));
    if (event.ctrlKey || event.metaKey) {
      for (const p of paths) {
        if (all) selected.delete(p);
        else selected.add(p);
      }
    } else {
      if (!event.shiftKey) selected.clear();
      for (const p of paths) selected.add(p);
    }
    anchor = paths[0] ?? anchor;
  }

  /** Right click on a heading: the menu for the series, or for the selection if the series is part of it. */
  function seriesMenu(volumes: Volume[], event: MouseEvent) {
    event.preventDefault();
    if (!volumes.every((v) => selected.has(v.path))) {
      selected.clear();
      for (const v of volumes) selected.add(v.path);
      anchor = volumes[0]?.path ?? anchor;
    }
    menu = { paths: order.filter((p) => selected.has(p)), x: event.clientX, y: event.clientY };
  }

  /** Right click: the menu for the selection, or for this volume alone if it isn't part of it. */
  function openMenu(volume: Volume, x: number, y: number) {
    if (!selected.has(volume.path)) selectOnly(volume.path);
    menu = { paths: order.filter((p) => selected.has(p)), x, y };
  }

  function shortcut(event: KeyboardEvent) {
    if (menu || document.querySelector("dialog[open]")) return;
    if ((event.target as HTMLElement).closest?.("input, textarea, select, [contenteditable]")) return;
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "a") {
      event.preventDefault();
      for (const path of order) selected.add(path);
    } else if (event.key === "Escape") {
      selected.clear();
    }
  }

  // The rectangle: dragging on empty space. Alone it replaces the selection, Shift adds, Ctrl toggles.
  let library = $state<HTMLElement>();
  let band = $state<{ x: number; y: number; w: number; h: number } | null>(null);
  let drag: { x0: number; y0: number; base: Set<string>; toggle: boolean; moved: boolean; last: PointerEvent } | null = null;
  let scrolling = 0;

  function point(event: PointerEvent) {
    const box = library!.getBoundingClientRect();
    return { x: event.clientX - box.left + library!.scrollLeft, y: event.clientY - box.top + library!.scrollTop };
  }

  function bandStart(event: PointerEvent) {
    if (event.button !== 0 || !library || (event.target as HTMLElement).closest(".card, button, input, a")) return;
    if (event.clientX - library.getBoundingClientRect().left >= library.clientWidth) return; // the scrollbar
    const toggle = event.ctrlKey || event.metaKey;
    const { x, y } = point(event);
    drag = { x0: x, y0: y, base: new Set(toggle || event.shiftKey ? selected : []), toggle, moved: false, last: event };
    library.setPointerCapture(event.pointerId);
    event.preventDefault();
    // Scrolls while the pointer rests near the top or bottom edge.
    scrolling = window.setInterval(() => {
      if (!drag?.moved || !library) return;
      const box = library.getBoundingClientRect();
      const step = drag.last.clientY < box.top + 40 ? -18 : drag.last.clientY > box.bottom - 40 ? 18 : 0;
      if (step) {
        library.scrollTop += step;
        bandMove(drag.last);
      }
    }, 30);
  }

  function bandMove(event: PointerEvent) {
    if (!drag || !library) return;
    drag.last = event;
    const p = point(event);
    if (!drag.moved && Math.hypot(p.x - drag.x0, p.y - drag.y0) < 5) return;
    drag.moved = true;
    const x = Math.min(p.x, drag.x0), y = Math.min(p.y, drag.y0);
    const w = Math.abs(p.x - drag.x0), h = Math.abs(p.y - drag.y0);
    band = { x, y, w, h };
    const box = library.getBoundingClientRect();
    const hit = new Set<string>();
    for (const card of library.querySelectorAll<HTMLElement>(".card[data-path]")) {
      const c = card.getBoundingClientRect();
      const left = c.left - box.left + library.scrollLeft, top = c.top - box.top + library.scrollTop;
      if (left < x + w && left + c.width > x && top < y + h && top + c.height > y) hit.add(card.dataset.path!);
    }
    selected.clear();
    for (const path of drag.base) if (!(drag.toggle && hit.has(path))) selected.add(path);
    for (const path of hit) if (!(drag.toggle && drag.base.has(path))) selected.add(path);
  }

  function bandEnd(event: PointerEvent) {
    if (!drag) return;
    // A click on empty space clears the selection.
    if (!drag.moved && !drag.toggle && !event.shiftKey) selected.clear();
    drag = null;
    band = null;
    clearInterval(scrolling);
  }

  // Whether the buttons still fit beside the title. If not, the switch goes below the title with them.
  const HEADER_PADDING = 22;
  const HEADER_GAP = 12;
  let headerWidth = $state(0);
  let brandWidth = $state(0);
  let buttonsWidth = $state(0);
  const stacked = $derived(brandWidth + HEADER_GAP + buttonsWidth + 2 * HEADER_PADDING + 1 > headerWidth);

  // Narrower layout (the switch on its own second line): Generate all sits on that line, at the right edge,
  // if it fits beside the switch with room for its longer Colab wording, so switching Local/Colab moves nothing.
  let leftHeight = $state(0);
  let brandHeight = $state(0);
  let switchWidth = $state(0);
  let generateWidth = $state(0);
  let colabWording = $state(0);
  const switchWrapped = $derived(!stacked && leftHeight > brandHeight + 4);
  const generateInHeader = $derived(
    switchWrapped && app.waitingForOcr.length > 0 &&
      headerWidth - 2 * HEADER_PADDING - switchWidth - 2 * HEADER_GAP >= generateWidth + (app.target === "colab" ? 0 : colabWording),
  );
  const readyCount = $derived(app.volumes.filter((v) => v.hasMokuro).length);

  const addFiles = async () => app.addToTray(await pickFiles());
  const addFolder = async () => app.addToTray(await pickFolder("Pick folders", true));

  onMount(() => {
    app.start().catch((e) => (app.fatal = String(e)));
  });
</script>

<svelte:window onkeydown={shortcut} />

{#snippet generateAll()}
  <span class="queue-all" bind:offsetWidth={generateWidth}>
    <span class="muted small">{app.waitingForOcr.length} {app.waitingForOcr.length === 1 ? "volume" : "volumes"} without OCR</span>
    <button class="btn" onclick={() => app.generateAll()}><Icon name="text" />Generate all{app.target === "colab" ? " on Colab" : ""}</button>
  </span>
{/snippet}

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
    <header class="top" class:stacked bind:clientWidth={headerWidth}>
      <div class="left" bind:offsetHeight={leftHeight}>
        <div class="title-line">
          <div class="brand" bind:offsetWidth={brandWidth} bind:offsetHeight={brandHeight}>
            <span class="logo" aria-hidden="true">{@html logo}</span>
            <h1>mokuro manager</h1>
            {#if app.volumes.length}
              <span class="muted small count">{app.volumes.length} {app.volumes.length === 1 ? "volume" : "volumes"} · {readyCount} ready to read</span>
            {/if}
          </div>
        </div>
        <div class="switch" bind:offsetWidth={switchWidth}><ProcessingSwitch /></div>
      </div>
      <div class="buttons" bind:offsetWidth={buttonsWidth}>
        <button class="btn" onclick={addFiles}><Icon name="file" />Pick files</button>
        <button class="btn" onclick={addFolder}><Icon name="folder" />Pick folders</button>
        <!-- In a project folder Setup only has the model choice; packages are managed by hand there. -->
        <button class="btn" onclick={() => (app.setupDialog = true)}>{app.setup.working ? "Setting up…" : "Setup"}</button>
        <button class="btn square" onclick={openDisplay} aria-label="Display" title="Display: names, page count, theme" aria-haspopup="dialog"><Icon name="brush" /></button>
      </div>
      {#if generateInHeader}
        <div class="header-generate">{@render generateAll()}</div>
      {/if}
      <span class="measure btn" aria-hidden="true" bind:offsetWidth={colabWording}>&nbsp;on Colab</span>
    </header>

    {#if !app.modelsReady && !app.modelProgress && app.target === "local" && app.model === "legacy" && !app.managed}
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
    <main
      class="library" bind:this={library}
      onpointerdown={bandStart} onpointermove={bandMove} onpointerup={bandEnd} onpointercancel={bandEnd}
    >
      {#if app.loaded && !app.volumes.length}
        <div class="empty">
          <div class="drop-mark"><Icon name="plus" size={28} /></div>
          <h2>Add your first manga</h2>
          <p class="muted">Drag files or folders here, or use <button class="inline" onclick={addFiles}>pick files</button> / <button class="inline" onclick={addFolder}>pick folders</button>.</p>
          <p class="muted small">Images, folders, .zip and .rar all work.</p>
        </div>
      {/if}
      {#if app.waitingForOcr.length && !generateInHeader}
        <div class="shelf-bar">{@render generateAll()}</div>
      {/if}
      {#each groups as group (group.title)}
        <section>
          <h2 class="group-title">
            <button
              class="series" title="Select this whole series (Ctrl: add or remove it)"
              onclick={(e) => pickSeries(group.volumes, e)} oncontextmenu={(e) => seriesMenu(group.volumes, e)}
            ><span class="truncate">{group.title}</span></button>
            <span class="muted small">{group.volumes.length}</span>
          </h2>
          <div class="grid">
            {#each group.volumes as volume (volume.path)}
              <VolumeCard {volume} selected={selected.has(volume.path)} onpick={pick} onmenu={openMenu} />
            {/each}
          </div>
        </section>
      {/each}
      {#if band}
        <div class="band" style:left="{band.x}px" style:top="{band.y}px" style:width="{band.w}px" style:height="{band.h}px"></div>
      {/if}
    </main>
    <ActivityDock />
    </div>

    {#if app.tray.length}
      <ImportTray />
    {/if}
  </div>

  {#if menu && menuVolumes.length}
    <!-- A new menu (right click on another volume) is placed afresh. -->
    {#key menu}
      <VolumeMenu
        volumes={menuVolumes} x={menu.x} y={menu.y} onclose={() => (menu = null)}
        ondismiss={() => { menu = null; selected.clear(); }} oninfo={(v) => (info = v)}
        onmove={(v) => (moving = v)} onmovemany={(v) => (movingMany = v)} onnumber={(v) => (numbering = v)} onrenametitle={(t) => (renamingTitle = t)} onremoveocr={(v) => (removingOcr = v)} onexclude={(v) => (excluding = v)}
      />
    {/key}
  {/if}
  {#if info}
    <InfoDialog volume={info} onclose={() => (info = null)} />
  {/if}
  {#if display}
    <DisplayMenu right={display.right} top={display.top} onclose={() => (display = null)} />
  {/if}
  {#if renamingTitle}
    <RenameTitleDialog title={renamingTitle} onclose={() => (renamingTitle = null)} />
  {/if}
  {#if numbering}
    <NumberDialog volumes={numbering} onclose={() => (numbering = null)} />
  {/if}
  {#if movingMany}
    <MoveTitleDialog volumes={movingMany} onclose={() => (movingMany = null)} />
  {/if}
  {#if moving}
    <MoveDialog volume={moving} onclose={() => (moving = null)} />
  {/if}
  {#if excluding}
    <ExcludeDialog volumes={excluding} onclose={() => (excluding = null)} />
  {/if}
  {#if removingOcr}
    <RemoveOcrDialog volumes={removingOcr} onclose={() => (removingOcr = null)} />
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
  /* Wide: title, switch, buttons. Narrower: the switch goes to a second line. Stacked: the title
     has its own line, and the switch and buttons share the next one or split over two. */
  .top { flex: none; display: flex; align-items: flex-start; gap: 8px 12px; padding: 14px 22px; }
  .left { flex: 1 1 0; min-width: 0; display: flex; align-items: center; gap: 8px 28px; flex-wrap: wrap; }
  .title-line { display: flex; }
  .top.stacked { flex-wrap: wrap; align-items: center; }
  .stacked .left { display: contents; }
  .stacked .title-line { flex: 0 0 100%; }
  .stacked .buttons { min-height: 0; }
  .top { position: relative; }
  /* On the switch's line (bottom of the header), at the buttons' right edge. */
  .header-generate { position: absolute; right: 22px; bottom: 14px; }
  .header-generate .queue-all { margin: 0; }
  /* Only measured: how much longer the Colab wording is. */
  .measure { position: absolute; visibility: hidden; pointer-events: none; padding: 0; border: 0; min-height: 0; white-space: pre; }
  .brand { flex: none; display: flex; align-items: center; gap: 10px; white-space: nowrap; }
  .logo { width: 44px; height: 44px; flex: none; display: block; }
  .logo :global(svg) { display: block; width: 100%; height: 100%; shape-rendering: geometricPrecision; }
  .logo :global(path) { fill: var(--accent); }
  .square { width: 36px; padding: 0; }
  h1 { font-size: 18px; font-weight: 700; white-space: nowrap; }
  .count { margin-left: 6px; white-space: nowrap; }
  /* As tall as the logo, to sit level with it. */
  .buttons { flex: none; display: flex; align-items: center; justify-content: flex-end; gap: 8px; min-height: 44px; margin-left: auto; }

  .setup {
    flex: none; display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap;
    margin: 0 22px 8px; padding: 12px 16px; border-radius: var(--radius); background: var(--accent-soft);
  }

  .stage { position: relative; flex: 1; min-height: 0; }
  .library { position: relative; height: 100%; overflow-y: auto; padding: 6px 22px 28px; user-select: none; -webkit-user-select: none; }
  .band {
    position: absolute; z-index: 5; pointer-events: none; border: 1px solid var(--accent); border-radius: 2px;
    background: color-mix(in srgb, var(--accent) 14%, transparent);
  }
  section + section { margin-top: 30px; }
  .shelf-bar { display: flex; align-items: center; justify-content: space-between; gap: 8px 16px; flex-wrap: wrap; min-height: 36px; margin: 4px 0 14px; }
  .queue-all { display: flex; align-items: center; gap: 12px; margin-left: auto; }
  .group-title { display: flex; align-items: baseline; gap: 10px; margin-bottom: 14px; font-size: 16px; font-weight: 700; }
  .series { min-width: 0; padding: 0; font: inherit; color: inherit; text-align: left; border-radius: 4px; }
  .series:hover span { text-decoration: underline; text-underline-offset: 3px; }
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
