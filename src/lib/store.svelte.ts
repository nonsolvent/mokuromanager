import { call, connect, on, onNativeDrop, pickFolder, pickSavePath } from "./backend";

export interface Volume {
  path: string;
  name: string;
  title: string | null;
  cover: string;
  pages: number;
  hasMokuro: boolean;
  hasHtml: boolean;
}

export type Target = "local" | "colab";

export type Part = "local" | "nvidia" | "colab" | "fast" | "fastNvidia";

// legacy: mokuro (manga-ocr). fast: bokuno (PP-OCRv6_manga on ONNX Runtime).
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
const CONSENT_KEY = "colab-accepted";
const SETUP_SEEN_KEY = "setup-seen";
const MODEL_KEY = "model";
const COLAB_MACHINE_KEY = "colab-machine";
const FAST_WORKERS_KEY = "fast-workers";
const FAST_MULTI_KEY = "fast-multi";
const COLAB_MULTI_KEY = "colab-multi";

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
  pendingImport = $state<{ importId: string; conflicts: Conflict[] } | null>(null);
  dragging = $state(false);
  notices = $state<Notice[]>([]);
  modelsReady = $state(true);
  modelProgress = $state<{ done: number; total: number } | null>(null);
  device = $state<string | null>(null);
  exporting = $state<string | null>(null);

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
    window.addEventListener("focus", () => (this.managed && !this.libraryFound ? this.loadInfo().then(() => this.refresh()) : this.refresh()));
    this.device = info.device;
    this.jobs = await call("ocr.jobs");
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

  async refresh() {
    try {
      this.volumes = await call<Volume[]>("library.list");
      const missing = this.volumes.map((v) => v.cover).filter((c) => !this.requestedThumbs.has(c));
      if (missing.length) {
        missing.forEach((c) => this.requestedThumbs.add(c));
        call("library.thumbs", { covers: missing }).catch(() => {});
      }
    } catch (e) {
      this.notify("error", `Could not read the library: ${(e as Error).message}`);
    }
  }

  private updateJob(job: Job) {
    const previous = this.jobFor(job.path);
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
    try {
      const result = await call("import.prepare", { paths: $state.snapshot(this.tray) });
      result.errors.forEach((e: string) => this.notify("error", e));
      if (result.conflicts.length) this.pendingImport = result;
      else await this.applyImport(result.importId);
    } catch (e) {
      this.notify("error", `Import failed: ${(e as Error).message}`);
    } finally {
      this.importing = false;
    }
  }

  async confirmImport() {
    const prepared = this.pendingImport;
    this.pendingImport = null;
    if (!prepared) return;
    this.importing = true;
    try {
      await this.applyImport(prepared.importId);
    } catch (e) {
      this.notify("error", `Import failed: ${(e as Error).message}`);
    } finally {
      this.importing = false;
    }
  }

  async cancelImport() {
    const prepared = this.pendingImport;
    this.pendingImport = null;
    if (prepared) await call("import.discard", { importId: prepared.importId }).catch(() => {});
  }

  private async applyImport(importId: string) {
    const { errors } = await call("import.apply", { importId });
    errors.forEach((e: string) => this.notify("error", e));
    this.tray = [];
    await this.refresh();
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
  async generate(path: string, target: Target = this.target, engine: Model = this.model, machine: ColabMachine = this.colabMachine) {
    const part: Part = target === "colab" ? "colab" : localParts(engine)[0];
    if (this.managed && !this.setup.parts[part]?.installed) {
      if (engine !== this.model) this.setModel(engine); // so Setup shows what's missing
      this.setupDialog = true;
      return;
    }
    if (target === "colab" && !this.colab.email && !(await this.checkColab())) {
      this.colabDialog = true;
      return;
    }
    try {
      // Colab downloads its own copy of the models. The Fast model's install includes its model.
      if (target === "local" && engine === "legacy" && !this.modelsReady) await this.downloadModels();
      // Colab: 0 asks for one page per CPU of the machine.
      const workers = engine !== "fast" ? 1 : target === "local" ? this.fastWorkers : this.colabMulti ? 0 : 1;
      await call("ocr.enqueue", { path, target, engine, machine: engine === "fast" ? machine : "gpu", workers });
    } catch (e) {
      this.notify("error", (e as Error).message);
    }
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

  async openInReader(volume: Volume) {
    try {
      await call("volume.openInReader", { path: volume.path });
      this.notify("info", "Confirm the import in your browser, and allow access to this device if it asks. Keep this app open until it finishes.");
    } catch (e) {
      this.notify("error", (e as Error).message);
    }
  }

  async exclude(volume: Volume) {
    try {
      await call("volume.exclude", { path: volume.path });
      this.jobs = this.jobs.filter((j) => j.path !== volume.path);
      await this.refresh();
    } catch (e) {
      this.notify("error", `Could not exclude ${volume.name}: ${(e as Error).message}`);
    }
  }

  async exportZip(volume: Volume) {
    const savePath = await pickSavePath(volume.name);
    if (!savePath) return;
    this.exporting = volume.name;
    try {
      await call("volume.export", { path: volume.path, savePath });
      this.notify("info", `Exported ${volume.name}`);
    } catch (e) {
      this.notify("error", `Export failed: ${(e as Error).message}`);
    } finally {
      this.exporting = null;
    }
  }
}

export const app = new AppState();
