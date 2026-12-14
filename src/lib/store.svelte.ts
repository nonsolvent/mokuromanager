import { call, connect, on, onNativeDrop, pickFolder, pickSavePath } from "./backend";

export interface Volume {
  path: string;
  name: string;
  title: string | null;
  cover: string;
  pages: number;
  hasMokuro: boolean;
  hasHtml: boolean;
  /** Saved OCR pages, also of a volume that was cancelled halfway. */
  hasOcrPages: boolean;
}

export const hasOcr = (v: Volume) => v.hasMokuro || v.hasHtml || v.hasOcrPages;

export type Target = "local" | "colab";

export type Part = "local" | "nvidia" | "colab" | "fast" | "fastNvidia";

// legacy: the mokuro fork (manga-ocr-base-CPT-flex). fast: bokuno (PP-OCRv6_manga on ONNX Runtime).
export type Model = "legacy" | "fast";

// The Colab machine for the Fast model. The Legacy model always gets the GPU.
export type ColabMachine = "gpu" | "cpu";

/** The Setup parts that local processing with a model needs: [CPU part, NVIDIA part]. */
export const localParts = (model: Model): [Part, Part] => (model === "fast" ? ["fast", "fastNvidia"] : ["local", "nvidia"]);

export interface Setup {
  managed: boolean;
  working: Part | null;
  parts: Partial<Record<Part, { installed: boolean; outdated: boolean; gpu?: string | null; problem?: string | null }>>;
}

export interface Export {
  id: string;
  /** The volume, or "N volumes". */
  name: string;
  /** The ZIP's file name. */
  file: string;
  /** Bytes written so far, and in all. */
  done: number;
  total: number;
  state: "running" | "done" | "failed" | "cancelled";
  error?: string;
}

export interface Job {
  path: string;
  name: string;
  target: Target;
  engine: Model;
  machine: ColabMachine;
  workers: number;
  state: "queued" | "starting" | "installing" | "uploading" | "loading" | "running" | "rendering" | "done" | "failed" | "cancelled";
  done: number;
  total: number;
  uploaded: number;
  toUpload: number;
  error: string | null;
  openColab: boolean;
  secondsPerPage?: number;
}

export interface Conflict {
  path: string;
  name: string;
  files: number;
  ocrFiles: number;
}

export interface Notice {
  id: number;
  kind: "info" | "error";
  text: string;
}

const ACTIVE = new Set(["queued", "starting", "installing", "uploading", "loading", "running", "rendering"]);
export const isActive = (job?: Job) => !!job && ACTIVE.has(job.state);

// Where new jobs run. Colab only counts once its upload notice has been accepted.
const TARGET_KEY = "processing";
const SHELF_KEY = "last-shelf";
const CONSENT_KEY = "colab-accepted";
const SETUP_SEEN_KEY = "setup-seen";
const MODEL_KEY = "model";
const COLAB_MACHINE_KEY = "colab-machine";
const FAST_WORKERS_KEY = "fast-workers";
const FAST_MULTI_KEY = "fast-multi";
const COLAB_MULTI_KEY = "colab-multi";
const AUTO_GENERATE_KEY = "auto-generate";
const SHOW_NAMES_KEY = "show-names";
const SHOW_PAGES_KEY = "show-pages";

class AppState {
  target = $state<Target>(localStorage.getItem(TARGET_KEY) === "colab" ? "colab" : "local");
  model = $state<Model>(localStorage.getItem(MODEL_KEY) === "fast" ? "fast" : "legacy");
  colabMachine = $state<ColabMachine>(localStorage.getItem(COLAB_MACHINE_KEY) === "cpu" ? "cpu" : "gpu");
  // Pages at once for the Fast model. Locally: off = 1, on = the typed number, or by default half the
  // physical cores, rounded up (owner's choice: most of the gain, and the computer stays responsive;
  // on a 6-core CPU 3 took 9.6 s and the fastest, 4, 9.0 s). Uncapped: Setup warns about memory and
  // about going past the CPU's threads.
  physicalCores = $state(1);
  logicalCores = $state(1);
  fastMulti = $state(localStorage.getItem(FAST_MULTI_KEY) === "yes");
  fastWorkersCustom = $state<number | null>(Math.floor(Number(localStorage.getItem(FAST_WORKERS_KEY))) || null);
  // On Colab: one page per CPU of the machine (decided there, usually 2), or one at a time.
  colabMulti = $state(localStorage.getItem(COLAB_MULTI_KEY) === "yes");
  /** Queue every imported volume without a .mokuro right after the import. Off by default. */
  autoGenerate = $state(localStorage.getItem(AUTO_GENERATE_KEY) === "yes");
  /** Volume names under the covers. Off by default: the series heading names the title. */
  showNames = $state(localStorage.getItem(SHOW_NAMES_KEY) === "yes");
  /** Page counts under the covers. On by default. */
  showPages = $state(localStorage.getItem(SHOW_PAGES_KEY) !== "no");

  get defaultFastWorkers() {
    return Math.max(1, Math.ceil(this.physicalCores / 2));
  }

  get fastWorkers() {
    return this.fastMulti ? (this.fastWorkersCustom ?? this.defaultFastWorkers) : 1;
  }
  colab = $state<{ installed: boolean; email: string | null; checking: boolean }>({ installed: true, email: null, checking: false });
  colabDialog = $state(false);
  // The installed app sets itself up. In a project folder all of this stays unused.
  managed = $state(false);
  library = $state<string | null>(null);
  libraryFound = $state(true);
  preparing = $state<string | null>(null);
  prepareFailed = $state<string | null>(null);
  setup = $state<Setup>({ managed: false, working: null, parts: {} });
  setupProgress = $state<{ text: string; done: number; total: number } | null>(null);
  setupDialog = $state(false);
  colabMachineOn = $state(false);
  colabLog = $state<string[]>([]);
  // When Colab last did something, and when it last showed it was still there.
  colabOutputAt = $state(Date.now());
  colabAliveAt = $state(Date.now());
  fatal = $state<string | null>(null);
  loaded = $state(false);
  volumes = $state<Volume[]>([]);
  thumbs = $state<Record<string, string>>({});
  jobs = $state<Job[]>([]);
  tray = $state<string[]>([]);
  importing = $state(false);
  /** Bytes unpacked ("unpack") or placed in the library ("copy") by the running import. */
  importProgress = $state<{ id: string; stage: "unpack" | "copy"; done: number; total: number } | null>(null);
  pendingImport = $state<{ importId: string; conflicts: Conflict[] } | null>(null);
  dragging = $state(false);
  notices = $state<Notice[]>([]);
  modelsReady = $state(true);
  modelProgress = $state<{ done: number; total: number } | null>(null);
  device = $state<string | null>(null);
  /** Exports, shown in the Activity panel with their progress. */
  exports = $state<Export[]>([]);

  private requestedThumbs = new Set<string>();
  private lastPageAt = new Map<string, number>();
  private noticeId = 0;

  jobFor(path: string): Job | undefined {
    return this.jobs.find((j) => j.path === path);
  }

  notify(kind: Notice["kind"], text: string) {
    const id = ++this.noticeId;
    this.notices.push({ id, kind, text });
    if (kind === "info") setTimeout(() => this.dismissNotice(id), 5000);
  }

  dismissNotice(id: number) {
    this.notices = this.notices.filter((n) => n.id !== id);
  }

  async start() {
    on("library.changed", () => this.refresh());
    on("thumb.ready", ({ cover, url }) => (this.thumbs[cover] = url));
    on("job.updated", (job: Job) => this.updateJob(job));
    on("system.device", ({ device }) => (this.device = device));
    on("prepare", ({ text }) => {
      if (text.startsWith("FAILED ")) this.prepareFailed = `The first setup didn't finish. Check your internet connection. (${text.slice(7)})`;
      else this.preparing = text;
    });
    on("setup.progress", (progress) => (this.setupProgress = progress));
    on("colab.log", ({ line }) => {
      this.colabLog = [...this.colabLog, line].slice(-300);
      this.colabOutputAt = this.colabAliveAt = Date.now();
    });
    on("colab.machine", ({ on }) => (this.colabMachineOn = on));
    on("colab.alive", () => (this.colabAliveAt = Date.now()));
    on("colab.problem", ({ text }) => this.notify("error", text));
    on("models.progress", (progress) => (this.modelProgress = progress));
    on("import.progress", ({ id, stage, done, total }) => {
      if (this.importProgress?.id === id) this.importProgress = { id, stage, done, total };
    });
    on("export.progress", ({ id, done, total }) => {
      const entry = this.exports.find((e) => e.id === id);
      if (entry && entry.state === "running") Object.assign(entry, { done, total });
    });

    if (!(await connect((message) => (this.fatal = message)))) return;

    await onNativeDrop({
      over: () => (this.dragging = true),
      leave: () => (this.dragging = false),
      drop: (paths) => {
        this.dragging = false;
        this.addToTray(paths);
      },
    });

    const info = await this.loadInfo();
    this.showLastShelf();
    window.addEventListener("focus", () => (this.managed && !this.libraryFound ? this.loadInfo().then(() => this.refresh()) : this.refresh()));
    this.device = info.device;
    this.jobs = (await call<Job[]>("ocr.jobs")).filter((j) => j.state !== "cancelled");
    this.colabLog = await call("colab.logs");
    await this.refresh();
    this.loaded = true;
    if (this.managed) {
      await this.refreshSetup();
      if (!localStorage.getItem(SETUP_SEEN_KEY)) this.setupDialog = true;
    }
    if (this.target === "colab") await this.checkColab();
  }

  private async loadInfo() {
    const info = await call("system.info");
    this.managed = info.managed;
    this.library = info.library;
    this.libraryFound = info.libraryFound;
    this.modelsReady = info.modelsReady;
    this.physicalCores = info.physicalCores ?? 1;
    this.logicalCores = info.logicalCores ?? this.physicalCores;
    return info;
  }

  async chooseLibrary() {
    const [path] = await pickFolder("Choose your library folder");
    if (!path) return;
    try {
      await call("library.setFolder", { path });
    } catch (e) {
      this.notify("error", (e as Error).message);
    }
    await this.loadInfo();
    await this.refresh();
  }

  async refreshSetup() {
    this.setup = await call<Setup>("setup.status");
    this.colab.installed = !!this.setup.parts.colab?.installed;
    if (this.setup.parts.local) this.modelsReady = this.setup.parts.local.installed;
  }

  private async changeSetup(method: "setup.install" | "setup.remove", part: Part): Promise<boolean> {
    this.setup.working = part;
    this.setupProgress = null;
    try {
      const result = await call(method, { part });
      return !result?.cancelled;
    } catch (e) {
      this.notify("error", (e as Error).message);
      return false;
    } finally {
      await this.refreshSetup().catch(() => {});
    }
  }

  install = (part: Part) => this.changeSetup("setup.install", part);

  async remove(part: Part) {
    if (part === "colab") this.colab.email = null;
    if (await this.changeSetup("setup.remove", part)) {
      if (part === "colab") this.setTarget("local");
    }
  }

  async installEverything() {
    const [cpu, gpu] = localParts(this.model);
    const nvidia = this.setup.parts[gpu];
    if (await this.install(nvidia?.gpu && !nvidia.problem ? gpu : cpu)) await this.install("colab");
  }

  async cancelSetup() {
    await call("setup.cancel").catch(() => {});
  }

  closeSetup() {
    localStorage.setItem(SETUP_SEEN_KEY, "yes");
    this.setupDialog = false;
  }

  setModel(model: Model) {
    this.model = model;
    localStorage.setItem(MODEL_KEY, model);
  }

  setFastMulti(on: boolean) {
    this.fastMulti = on;
    localStorage.setItem(FAST_MULTI_KEY, on ? "yes" : "no");
  }

  /** null: the default for this CPU. */
  setFastWorkersCustom(workers: number | null) {
    workers = workers === null ? null : Math.max(1, Math.floor(workers)) || null;
    this.fastWorkersCustom = workers;
    if (workers === null) localStorage.removeItem(FAST_WORKERS_KEY);
    else localStorage.setItem(FAST_WORKERS_KEY, String(workers));
  }

  setShowNames(on: boolean) {
    this.showNames = on;
    localStorage.setItem(SHOW_NAMES_KEY, on ? "yes" : "no");
  }

  setShowPages(on: boolean) {
    this.showPages = on;
    localStorage.setItem(SHOW_PAGES_KEY, on ? "yes" : "no");
  }

  setAutoGenerate(on: boolean) {
    this.autoGenerate = on;
    localStorage.setItem(AUTO_GENERATE_KEY, on ? "yes" : "no");
  }

  setColabMulti(on: boolean) {
    this.colabMulti = on;
    localStorage.setItem(COLAB_MULTI_KEY, on ? "yes" : "no");
  }

  setColabMachine(machine: ColabMachine) {
    this.colabMachine = machine;
    localStorage.setItem(COLAB_MACHINE_KEY, machine);
  }

  setTarget(target: Target) {
    this.target = target;
    localStorage.setItem(TARGET_KEY, target);
  }

  async chooseColab() {
    if (this.managed && !this.setup.parts.colab?.installed) {
      this.setupDialog = true;
      return;
    }
    if (!localStorage.getItem(CONSENT_KEY)) {
      this.colabDialog = true;
      return;
    }
    // Switch right away: checking the sign-in takes a few seconds.
    this.setTarget("colab");
    if (this.colab.email || (await this.checkColab())) return;
    // Unless the user has gone back to Local meanwhile.
    if (this.target === "colab") {
      this.setTarget("local");
      this.colabDialog = true;
    }
  }

  private colabCheck: Promise<boolean> | null = null;

  checkColab(): Promise<boolean> {
    this.colabCheck ??= this.askColabStatus().finally(() => (this.colabCheck = null));
    return this.colabCheck;
  }

  private async askColabStatus(): Promise<boolean> {
    this.colab.checking = true;
    try {
      Object.assign(this.colab, await call("colab.status"));
    } catch (e) {
      this.notify("error", (e as Error).message);
    } finally {
      this.colab.checking = false;
    }
    return !!this.colab.email;
  }

  colabConnected(email: string) {
    this.colab.email = email;
    localStorage.setItem(CONSENT_KEY, "yes");
    this.setTarget("colab");
    this.colabDialog = false;
  }

  async shutDownColab() {
    await call("colab.shutDown").catch((e) => this.notify("error", e.message));
  }

  async openColabSite() {
    await call("colab.openSite").catch((e) => this.notify("error", e.message));
  }

  async disconnectColab() {
    try {
      await call("colab.disconnect");
      this.colab.email = null;
      this.setTarget("local");
      this.colabDialog = false;
    } catch (e) {
      this.notify("error", (e as Error).message);
    }
  }

  /** The shelf as it was at the last scan, shown at once: a first scan of a large library takes a moment. */
  private showLastShelf() {
    try {
      const saved = JSON.parse(localStorage.getItem(SHELF_KEY) ?? "null");
      if (saved?.library !== this.library || !this.libraryFound) return;
      this.volumes = saved.volumes;
      this.requestThumbs();
      this.loaded = true;
    } catch {
      localStorage.removeItem(SHELF_KEY);
    }
  }

  private requestThumbs() {
    const missing = this.volumes.map((v) => v.cover).filter((c) => !this.requestedThumbs.has(c));
    if (missing.length) {
      missing.forEach((c) => this.requestedThumbs.add(c));
      call("library.thumbs", { covers: missing }).catch(() => {});
    }
  }

  async refresh() {
    try {
      this.volumes = await call<Volume[]>("library.list");
      this.requestThumbs();
      try {
        localStorage.setItem(SHELF_KEY, JSON.stringify({ library: this.library, volumes: this.volumes }));
      } catch {
        localStorage.removeItem(SHELF_KEY); // too large to keep: the next start waits for the scan
      }
    } catch (e) {
      this.notify("error", `Could not read the library: ${(e as Error).message}`);
    }
  }

  private updateJob(job: Job) {
    const previous = this.jobFor(job.path);
    // A Colab job leaving the queue starts the "last heard from Colab" clocks afresh. They only moved
    // with Colab's output, so a job started a while after the last one (13 min, the machine kept on)
    // was reported as stalled from its first second.
    if (job.target === "colab" && isActive(job) && job.state !== "queued" && (!previous || !isActive(previous) || previous.state === "queued")) {
      this.colabOutputAt = this.colabAliveAt = Date.now();
    }
    if (previous && job.done > previous.done) {
      // Pages restored from mokuro's cache finish instantly and would skew the
      // estimate, so only intervals that did real work are counted.
      const now = performance.now();
      const last = this.lastPageAt.get(job.path);
      this.lastPageAt.set(job.path, now);
      const elapsed = last === undefined ? 0 : (now - last) / 1000;
      job.secondsPerPage = previous.secondsPerPage;
      if (elapsed > 0.1) {
        job.secondsPerPage = previous.secondsPerPage ? previous.secondsPerPage * 0.8 + elapsed * 0.2 : elapsed;
      }
    } else if (previous) {
      job.secondsPerPage = previous.secondsPerPage;
    }
    if (job.state === "running" && !this.lastPageAt.has(job.path)) this.lastPageAt.set(job.path, performance.now());
    if (!ACTIVE.has(job.state)) this.lastPageAt.delete(job.path);

    // A failure may mean the Google sign-in has expired.
    if (job.target === "colab" && job.state === "failed" && previous?.state !== "failed" && !this.colab.checking) this.checkColab();

    // A cancelled job leaves the list at once. Its finished pages stay for the next Generate.
    if (job.state === "cancelled") {
      this.jobs = this.jobs.filter((j) => j.path !== job.path);
      call("ocr.dismiss", { path: job.path }).catch(() => {});
      return;
    }

    if (previous) Object.assign(previous, job);
    else this.jobs.push(job);
  }

  addToTray(paths: string[]) {
    for (const path of paths) if (!this.tray.includes(path)) this.tray.push(path);
  }

  removeFromTray(path: string) {
    this.tray = this.tray.filter((p) => p !== path);
  }

  clearTray() {
    this.tray = [];
  }

  async processTray() {
    this.importing = true;
    const importId = crypto.randomUUID();
    this.importProgress = { id: importId, stage: "unpack", done: 0, total: 0 };
    try {
      const result = await call("import.prepare", { paths: $state.snapshot(this.tray), importId });
      result.errors.forEach((e: string) => this.notify("error", e));
      if (result.conflicts.length) this.pendingImport = result;
      else await this.applyImport(result.importId);
    } catch (e) {
      this.notify("error", `Import failed: ${(e as Error).message}`);
    } finally {
      this.importing = false;
      if (!this.pendingImport) this.importProgress = null;
    }
  }

  /** keepExisting: import only what isn't in the library yet, instead of replacing it. */
  async confirmImport(keepExisting = false) {
    const prepared = this.pendingImport;
    this.pendingImport = null;
    if (!prepared) return;
    this.importing = true;
    this.importProgress = { id: prepared.importId, stage: "copy", done: 0, total: 0 };
    try {
      await this.applyImport(prepared.importId, keepExisting);
    } catch (e) {
      this.notify("error", `Import failed: ${(e as Error).message}`);
    } finally {
      this.importing = false;
      this.importProgress = null;
    }
  }

  async cancelImport() {
    const prepared = this.pendingImport;
    this.pendingImport = null;
    this.importProgress = null;
    if (prepared) await call("import.discard", { importId: prepared.importId }).catch(() => {});
  }

  private async applyImport(importId: string, keepExisting = false) {
    const { errors, volumes } = await call("import.apply", { importId, keepExisting });
    errors.forEach((e: string) => this.notify("error", e));
    if (keepExisting && !volumes.length && !errors.length) this.notify("info", "Nothing new: all of it was already in your library");
    this.tray = [];
    await this.refresh();
    if (this.autoGenerate) await this.generateImported(volumes);
  }

  /** Generate automatically: imported volumes that came with a .mokuro (from a ZIP) are left alone. */
  private async generateImported(paths: string[]) {
    await this.generateMany(this.waitingForOcr.filter((v) => paths.includes(v.path)), "auto after import");
  }

  async downloadModels() {
    if (this.modelProgress) return;
    this.modelProgress = { done: 0, total: 0 };
    try {
      await call("models.download");
      this.modelsReady = true;
    } catch (e) {
      this.notify("error", `Could not download the OCR models: ${(e as Error).message}`);
      throw e;
    } finally {
      this.modelProgress = null;
    }
  }

  /** machine: the Colab machine for the Fast model; the Legacy model always gets the GPU. */
  async generate(
    path: string,
    target: Target = this.target,
    engine: Model = this.model,
    machine: ColabMachine = this.colabMachine,
    source = "Generate",
  ) {
    try {
      if (await this.readyToGenerate(target, engine)) await this.enqueue(path, target, engine, machine, source);
    } catch (e) {
      this.notify("error", (e as Error).message);
    }
  }

  /** Volumes that Generate all would queue: no .mokuro, and not queued or running already. */
  get waitingForOcr(): Volume[] {
    return this.volumes.filter((v) => !v.hasMokuro && !isActive(this.jobFor(v.path)));
  }

  async generateAll() {
    const count = await this.generateMany(this.waitingForOcr, "Generate all");
    if (count) this.notify("info", `Queued ${count} ${count === 1 ? "volume" : "volumes"}`);
  }

  /** Queues the volumes with the current model and Local/Colab choice. Returns how many were queued. */
  private async generateMany(volumes: Volume[], source: string): Promise<number> {
    if (!volumes.length) return 0;
    try {
      if (!(await this.readyToGenerate(this.target, this.model))) return 0;
      for (const volume of volumes) await this.enqueue(volume.path, this.target, this.model, this.colabMachine, source);
      return volumes.length;
    } catch (e) {
      this.notify("error", (e as Error).message);
      return 0;
    }
  }

  /** Opens Setup or the Colab sign-in when something is missing, and downloads the models if needed. */
  private async readyToGenerate(target: Target, engine: Model): Promise<boolean> {
    const part: Part = target === "colab" ? "colab" : localParts(engine)[0];
    if (this.managed && !this.setup.parts[part]?.installed) {
      if (engine !== this.model) this.setModel(engine); // so Setup shows what's missing
      this.setupDialog = true;
      return false;
    }
    if (target === "colab" && !this.colab.email && !(await this.checkColab())) {
      this.colabDialog = true;
      return false;
    }
    // Colab downloads its own copy of the models. The Fast model's install includes its model.
    if (target === "local" && engine === "legacy" && !this.modelsReady) await this.downloadModels();
    return true;
  }

  /** source: what started the job; selected: the model chosen in Setup at that moment, and stored: its saved copy. Only a
   * project-folder (development) manager logs them, to trace a job that ran with the other model. */
  private async enqueue(path: string, target: Target, engine: Model, machine: ColabMachine, source: string) {
    // Colab: 0 asks for one page per CPU of the machine.
    const workers = engine !== "fast" ? 1 : target === "local" ? this.fastWorkers : this.colabMulti ? 0 : 1;
    await call("ocr.enqueue", {
      path, target, engine, machine: engine === "fast" ? machine : "gpu", workers, source, selected: this.model,
      stored: localStorage.getItem(MODEL_KEY) ?? "",
    });
  }

  /** Every queued and running job. Finished pages are kept, as with a single cancel. */
  async cancelAll() {
    await call("ocr.cancelAll").catch((e) => this.notify("error", e.message));
  }

  async cancelJob(job: Job) {
    await call("ocr.cancel", { path: job.path }).catch((e) => this.notify("error", e.message));
  }

  async dismissJob(job: Job) {
    await call("ocr.dismiss", { path: job.path });
    this.jobs = this.jobs.filter((j) => j.path !== job.path);
  }

  async read(path: string) {
    await call("volume.read", { path }).catch((e) => this.notify("error", e.message));
  }

  /** One volume, or several in one link (any titles): the reader imports them all after one confirmation. */
  async openInReader(volume: Volume | Volume[]) {
    const volumes = (Array.isArray(volume) ? volume : [volume]).filter((v) => v.hasMokuro);
    if (!volumes.length) return;
    try {
      if (volumes.length === 1) await call("volume.openInReader", { path: volumes[0].path });
      else await call("volume.openManyInReader", { paths: volumes.map((v) => v.path) });
      this.notify("info", "Confirm the import in your browser, and allow local network access if it asks. Keep this app open until it finishes.");
    } catch (e) {
      this.notify("error", (e as Error).message);
    }
  }

  /** Existing title names, for the Rename and Rename title dialogs. */
  get titles(): string[] {
    return [...new Set(this.volumes.map((v) => v.title).filter((t): t is string => !!t))].sort((a, b) => a.localeCompare(b));
  }

  /** Rename a volume or move it to another title (null: a single volume). Throws on refusal.
   *  Returns the conflict when the name is taken and overwrite isn't set. */
  async moveVolume(volume: Volume, name: string, title: string | null, overwrite = false): Promise<Conflict | null> {
    const result = await call("library.move", { path: volume.path, name, title, overwrite });
    if (result.conflict) return result.conflict;
    this.movedTo(volume, result.path, title);
    void this.refresh();
    return null;
  }

  /** Move several volumes to one title (null: single volumes), keeping their names, in one request. Volumes
   *  whose name is taken there come back as conflicts, untouched, unless overwrite is set. */
  async moveToTitle(volumes: Volume[], title: string | null, overwrite = false) {
    const conflicts: { volume: Volume; conflict: Conflict }[] = [];
    const todo = volumes.filter((v) => (v.title ?? null) !== title);
    const busy = todo.filter((v) => isActive(this.jobFor(v.path)));
    const moving = todo.filter((v) => !busy.includes(v));
    busy.forEach((v) => this.notify("error", `Not moved: ${v.name}: OCR is running. Cancel it first.`));
    if (!moving.length) return conflicts;
    try {
      const results: { path?: string; conflict?: Conflict; error?: string }[] = await call("library.moveMany", {
        moves: moving.map((v) => ({ path: v.path, name: v.name, title })), overwrite,
      });
      results.forEach((result, i) => {
        const volume = moving[i];
        if (result.conflict) conflicts.push({ volume, conflict: result.conflict });
        else if (result.error) this.notify("error", `Not moved: ${volume.name}: ${result.error}`);
        else if (result.path) this.movedTo(volume, result.path, title);
      });
    } catch (e) {
      this.notify("error", (e as Error).message);
    }
    void this.refresh();
    return conflicts;
  }

  /** Shows a moved volume in its new place at once (the library refresh that follows runs in the background),
   *  keeps its thumbnail and drops its old job entry, so nothing blinks. */
  private movedTo(volume: Volume, path: string, title: string | null) {
    this.jobs = this.jobs.filter((j) => j.path !== volume.path);
    const cover = volume.cover.startsWith(volume.path) ? path + volume.cover.slice(volume.path.length) : volume.cover;
    if (cover !== volume.cover && this.thumbs[volume.cover]) {
      this.thumbs[cover] = this.thumbs[volume.cover];
      this.requestedThumbs.add(cover);
    }
    const name = path.split(/[\\/]/).pop() ?? volume.name;
    const moved = { ...volume, path, cover, name, title };
    this.volumes = this.volumes.map((v) => (v.path === volume.path ? moved : v));
  }

  /** Rename a title folder with all its volumes. Throws with the reason when refused. */
  async renameTitle(title: string, name: string) {
    const moved: { from: string; to: string }[] = await call("library.renameTitle", { title, name });
    for (const { from, to } of moved) {
      const volume = this.volumes.find((v) => v.path === from);
      if (volume) this.movedTo(volume, to, name);
    }
    void this.refresh();
  }

  /** Rename volumes of one title together (numbering). Throws with the reason when refused. */
  async renameMany(renames: { volume: Volume; name: string }[]) {
    const paths: string[] = await call("library.renameMany", { renames: renames.map((r) => ({ path: r.volume.path, name: r.name })) });
    renames.forEach((r, i) => this.movedTo(r.volume, paths[i], r.volume.title));
    void this.refresh();
  }

  async exclude(volume: Volume) {
    await this.excludeMany([volume]);
  }

  /** Deletes the volumes from the library. Those with a job running are left alone. */
  async excludeMany(volumes: Volume[]) {
    await this.forEachIdle(volumes, "volume.exclude", "exclude");
  }

  /** Deletes the volumes' OCR output and saved pages; the images stay. Those with a job running are left alone. */
  async removeOcrMany(volumes: Volume[]) {
    await this.forEachIdle(volumes.filter(hasOcr), "volume.removeOcr", "remove the OCR of");
  }

  /** Generate for several volumes: those without a .mokuro that aren't queued or running yet. */
  async generateSelected(volumes: Volume[]) {
    const waiting = new Set(this.waitingForOcr.map((v) => v.path));
    const count = await this.generateMany(volumes.filter((v) => waiting.has(v.path)), "Generate (selection)");
    if (count > 1) this.notify("info", `Queued ${count} volumes`);
  }

  private async forEachIdle(volumes: Volume[], method: string, verb: string) {
    const busy = volumes.filter((v) => isActive(this.jobFor(v.path)));
    for (const volume of volumes) {
      if (busy.includes(volume)) continue;
      try {
        await call(method, { path: volume.path });
        this.jobs = this.jobs.filter((j) => j.path !== volume.path);
      } catch (e) {
        this.notify("error", `Could not ${verb} ${volume.name}: ${(e as Error).message}`);
      }
    }
    if (busy.length) {
      this.notify("error", `Skipped ${busy.length === 1 ? busy[0].name : `${busy.length} volumes`}: OCR is running. Cancel it first.`);
    }
    await this.refresh();
  }

  /** Several volumes in one ZIP, each in its own folder as in the library; another mokuro manager imports it as it was. */
  async exportMany(volumes: Volume[]) {
    const savePath = await pickSavePath(`mokuro manager - ${volumes.length} volumes`);
    if (savePath) await this.runExport(`${volumes.length} volumes`, savePath, "library.exportMany", { paths: volumes.map((v) => v.path) });
  }

  async exportZip(volume: Volume) {
    const savePath = await pickSavePath(volume.name);
    if (savePath) await this.runExport(volume.name, savePath, "volume.export", { path: volume.path });
  }

  private async runExport(name: string, savePath: string, method: string, params: Record<string, unknown>) {
    const id = crypto.randomUUID();
    this.exports.push({ id, name, file: savePath.split(/[\\/]/).pop() ?? savePath, done: 0, total: 0, state: "running" });
    const entry = () => this.exports.find((e) => e.id === id);
    try {
      const result = await call<{ cancelled: boolean }>(method, { ...params, savePath, exportId: id });
      const e = entry();
      if (e) e.state = result?.cancelled ? "cancelled" : "done";
    } catch (err) {
      const e = entry();
      if (e) Object.assign(e, { state: "failed", error: (err as Error).message });
    }
  }

  async cancelExport(entry: Export) {
    await call("export.cancel", { exportId: entry.id });
  }

  dismissExport(entry: Export) {
    this.exports = this.exports.filter((e) => e.id !== entry.id);
  }
}

export const app = new AppState();
