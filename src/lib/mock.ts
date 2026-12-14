// Browser-only stand-in for the Python backend, used by `npm run dev` for UI work.
import type { Transport } from "./backend";

const cover = (hue: number, label: string) =>
  "data:image/svg+xml," +
  encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 340"><rect width="240" height="340" fill="hsl(${hue} 42% 62%)"/><circle cx="170" cy="96" r="58" fill="hsl(${hue} 50% 82%)"/><path d="M0 250 Q80 170 240 230 V340 H0Z" fill="hsl(${hue} 40% 34%)"/><text x="24" y="60" font-size="30" font-weight="700" writing-mode="vertical-rl" fill="#fff">${label}</text></svg>`,
  );

const titles: [string | null, string, number, boolean][] = [
  ["よつばと!", "第12巻", 214, true],
  ["よつばと!", "第13巻", 206, true],
  ["よつばと!", "第14巻", 198, false],
  ["Spring Harbor", "Volume 1", 182, true],
  ["Spring Harbor", "Volume 2", 190, false],
  ["Spring Harbor", "Volume 3", 176, false],
  [null, "sample_manga_1", 6, false],
  [null, "unnamed_volume_2991b3d6", 12, true],
  [null, "ある長いタイトルの単行本 特別編集版 上巻", 240, false],
];

const volumes = titles.map(([title, name, pages, done], i) => ({
  path: `/manga/${title ?? ""}/${name}`,
  name,
  title,
  cover: `/cover/${i}`,
  pages,
  hasMokuro: done,
  hasHtml: done,
  hasOcrPages: done,
}));

export function mockTransport(): Transport {
  let emit: (line: string) => void = () => {};
  const event = (name: string, data: object) => emit(JSON.stringify({ event: name, data }));
  const job = (i: number, state: string, done: number, total: number, error: string | null = null, target = "local", engine = "legacy", machine = "gpu") => ({
    path: volumes[i].path, name: volumes[i].name, state, done, total, error, target, engine, machine, workers: 1, uploaded: 0, toUpload: 0, openColab: false,
  });
  const calls: string[] = [];
  const parts = new Set<string>();
  const cancelledExports = new Set<string>();
  /** Progress for about three seconds, as a real export of that size sends it. */
  const fakeExport = async (id: string, total: number) => {
    for (let step = 0; step <= 30; step++) {
      if (cancelledExports.has(id)) return { cancelled: true };
      event("export.progress", { id, done: (total * step) / 30, total });
      await new Promise((r) => setTimeout(r, 100));
    }
    return { cancelled: false };
  };
  const fakeImport = async (id: string, stage: string, total: number) => {
    for (let step = 0; step <= 20; step++) {
      event("import.progress", { id, stage, done: (total * step) / 20, total });
      await new Promise((r) => setTimeout(r, 100));
    }
  };
  (window as any).__mockCalls = calls;
  const scenario = new URLSearchParams(location.search).get("scenario");
  let signedIn = scenario === "colab" || scenario?.startsWith("installed");
  if (scenario?.startsWith("installed")) ["local", "colab"].forEach((part) => parts.add(part));
  const methods: Record<string, (p: any) => unknown> = {
    "system.info": () => ({ managed: !!scenario?.startsWith("install"), library: "/home/you/Apps/manga", libraryFound: true, device: "cpu", modelsReady: scenario !== "setup", physicalCores: 6, logicalCores: 12 }),
    "library.list": () => (scenario?.endsWith("empty") ? [] : volumes),
    "library.thumbs": ({ covers }) => {
      covers.forEach((c: string) => {
        const i = Number(c.split("/").pop());
        event("thumb.ready", { cover: c, url: cover(i * 37 + 10, (volumes[i].title ?? volumes[i].name).slice(0, 6)) });
      });
    },
    "ocr.jobs": () => (scenario === "colab" ? [
      { ...job(2, "uploading", 0, 198, null, "colab"), uploaded: 64, toUpload: 198 }, job(4, "queued", 0, 0, null, "colab"),
      { ...job(5, "failed", 40, 176, "Colab couldn't start a GPU machine. Either this account hasn't accepted Colab's terms yet, or no machine is free. Google doesn't say which. If you've never used Colab, open it and accept the terms", "colab"), openColab: true },
    ] : scenario === "busy" ? [job(2, "running", 73, 198), job(4, "queued", 0, 0), job(0, "done", 214, 214), job(5, "failed", 40, 176, "InvalidImage: 041.webp: Animation file, Corrupted file or Unsupported type")]
      : scenario === "fast" ? [job(2, "running", 120, 198, null, "local", "fast"), job(4, "installing", 0, 0, null, "colab", "fast", "cpu"), job(5, "queued", 0, 0), job(8, "done", 240, 240, null, "local", "fast"),
        { ...job(7, "done", 12, 12), name: "Some.Very.Long.Release.Name.Without.Spaces.Volume.v02" }] : []),
    "setup.status": () => ({
      managed: true, working: scenario === "installing-fast" ? "fast" : null,
      parts: {
        local: { installed: parts.has("local") || parts.has("nvidia"), outdated: false },
        nvidia: { installed: parts.has("nvidia"), outdated: false, gpu: null, problem: "No NVIDIA driver found" },
        colab: { installed: parts.has("colab"), outdated: false },
        fast: { installed: parts.has("fast") || parts.has("fastNvidia"), outdated: false },
        fastNvidia: { installed: parts.has("fastNvidia"), outdated: false, gpu: null, problem: "No NVIDIA driver found" },
      },
    }),
    "setup.install": ({ part }) => {
      event("setup.progress", { part, text: "Downloading torch (181.0MiB)", done: 0, total: 0 });
      return new Promise((resolve) => setTimeout(() => { parts.add(part); resolve({ cancelled: false }); }, 1500));
    },
    "setup.remove": ({ part }) => { parts.delete(part); },
    // As slow as the real check.
    "colab.status": () => new Promise((resolve) => setTimeout(() => resolve({ installed: true, email: signedIn ? "you@example.com" : null }), 2000)),
    "colab.logs": () => (scenario === "colab" ? ["14:02:10  Asking Google for a free T4 machine", "14:02:31  Machine started. Installing mokuro", "14:02:40  Downloading torch (858.1MiB)", "14:04:02  Installation finished", "14:04:03  Uploading part 2 of 6 (32 pages, 15.8 MB)"] : []),
    "colab.connect": () => ({ needsCode: true, email: null }),
    "colab.submitCode": () => { signedIn = true; return { email: "you@example.com" }; },
    "colab.disconnect": () => { signedIn = false; },
    "import.prepare": async ({ paths, importId }) => {
      if (paths.some((p: string) => /\.(zip|rar)$/i.test(p))) await fakeImport(importId, "unpack", 310e6);
      return { importId, errors: [], conflicts: scenario === "conflict" ? [{ path: "/m", name: "よつばと!", files: 412, ocrFiles: 4 }] : [] };
    },
    "import.apply": async ({ importId, keepExisting }) => {
      calls.push(`import.apply keepExisting=${!!keepExisting}`);
      await fakeImport(importId, "copy", 1.4e9);
      return { errors: [], volumes: [] };
    },
    "import.discard": () => null,
    "ocr.enqueue": ({ path, target, engine, machine, workers }) => {
      calls.push(`enqueue ${path} ${target} ${engine} ${machine} ${workers}`);
      const v = volumes.find((v) => v.path === path)!;
      event("job.updated", { path, name: v.name, target, engine, machine, state: "queued", done: 0, total: 0, uploaded: 0, toUpload: 0, error: null });
    },
    "volume.read": ({ path }) => { calls.push(`read ${path}`); },
    "volume.openInReader": ({ path }) => { calls.push(`openInReader ${path}`); },
    "volume.openManyInReader": ({ paths }) => { calls.push(`openManyInReader ${paths.join(", ")}`); },
    "library.renameTitle": ({ title, name }) => {
      calls.push(`renameTitle ${title} -> ${name}`);
      return volumes.filter((v) => v.title === title).map((v) => {
        const from = v.path;
        Object.assign(v, { path: `/manga/${name}/${v.name}`, title: name });
        return { from, to: v.path };
      });
    },
    "volume.export": ({ path, savePath, exportId }) => { calls.push(`export ${path} -> ${savePath}`); return fakeExport(exportId, 120e6); },
    "library.exportMany": ({ paths, savePath, exportId }) => { calls.push(`export ${paths.length} -> ${savePath}`); return fakeExport(exportId, paths.length * 120e6); },
    "export.cancel": ({ exportId }) => { cancelledExports.add(exportId); },
    "library.move": ({ path, name, title }) => {
      const v = volumes.find((v) => v.path === path)!;
      const target = `/manga/${title ?? ""}/${name}`;
      const taken = volumes.find((o) => o.path === target && o !== v);
      if (taken) return { conflict: { path: target, name: title ? `${title}/${name}` : name, files: taken.pages, ocrFiles: taken.hasMokuro ? 2 : 0 } };
      Object.assign(v, { path: target, name, title: title || null });
      return { path: target };
    },
    "library.moveMany": ({ moves }) =>
      moves.map(({ path, name, title }: { path: string; name: string; title: string | null }) => {
        const v = volumes.find((v) => v.path === path)!;
        const target = `/manga/${title ?? ""}/${name}`;
        if (volumes.some((o) => o.path === target && o !== v)) return { conflict: { path: target, name: title ? `${title}/${name}` : name, files: 1, ocrFiles: 0 } };
        Object.assign(v, { path: target, name, title: title || null });
        return { path: target };
      }),
    "library.renameMany": ({ renames }) => {
      for (const { path, name } of renames) {
        const v = volumes.find((v) => v.path === path)!;
        Object.assign(v, { name, path: `/manga/${v.title ?? ""}/${name}` });
      }
      return renames.map((r: { name: string }) => r.name);
    },
    "volume.ocrInfo": ({ path }) => {
      const v = volumes.find((v) => v.path === path)!;
      return v.hasMokuro ? { model: "Best", detail: "muscgab/manga-ocr-base-CPT-flex (9cc1574), mokuro 0.4.0" } : null;
    },
    "ocr.cancel": ({ path }) => {
      event("job.updated", job(volumes.findIndex((v) => v.path === path), "cancelled", 0, 0));
    },
    "ocr.cancelAll": () => {
      calls.push("cancelAll");
    },
    "volume.removeOcr": ({ path }) => {
      Object.assign(volumes.find((v) => v.path === path)!, { hasMokuro: false, hasHtml: false, hasOcrPages: false });
    },
    "volume.exclude": ({ path }) => {
      const index = volumes.findIndex((v) => v.path === path);
      if (index >= 0) volumes.splice(index, 1);
    },
  };
  return {
    async send(line) {
      const { id, method, params } = JSON.parse(line);
      const handler = methods[method];
      setTimeout(async () => emit(JSON.stringify({ id, result: handler ? await handler(params) : null })), 30);
    },
    onLine(handler) { emit = handler; },
    onExit() {},
    async startupError() { return null; },
  };
}
