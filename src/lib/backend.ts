// Request/response and events over the shell's JSON-line bridge.
type Handler = (data: any) => void;

export interface Transport {
  send(line: string): Promise<void>;
  onLine(handler: (line: string) => void): void | Promise<unknown>;
  onExit(handler: (message: string) => void): void | Promise<unknown>;
  startupError(): Promise<string | null>;
}

let transport: Transport;
let nextId = 1;
const pending = new Map<number, { resolve: (v: any) => void; reject: (e: Error) => void }>();
const handlers = new Map<string, Set<Handler>>();

export const isTauri = "__TAURI_INTERNALS__" in window;

async function tauriTransport(): Promise<Transport> {
  const { invoke } = await import("@tauri-apps/api/core");
  const { listen } = await import("@tauri-apps/api/event");
  return {
    send: (line) => invoke("backend_send", { line }),
    onLine: (handler) => listen<string>("backend", (e) => handler(e.payload)),
    onExit: (handler) => listen<string>("backend-exit", (e) => handler(e.payload)),
    startupError: () => invoke<string | null>("backend_error"),
  };
}

function dispatch(line: string) {
  const message = JSON.parse(line);
  if ("event" in message) {
    handlers.get(message.event)?.forEach((h) => h(message.data));
    return;
  }
  const request = pending.get(message.id);
  if (!request) return;
  pending.delete(message.id);
  if ("error" in message) request.reject(new Error(message.error));
  else request.resolve(message.result);
}

export async function connect(onFatal: (message: string) => void): Promise<boolean> {
  if (isTauri) {
    transport = await tauriTransport();
  } else if (import.meta.env.DEV) {
    transport = (await import("./mock")).mockTransport();
  } else {
    onFatal("This page has to run inside the app.");
    return false;
  }
  const fail = (message: string) => {
    for (const request of pending.values()) request.reject(new Error(message));
    pending.clear();
    onFatal(message);
  };
  await transport.onLine(dispatch);
  await transport.onExit(fail);
  const error = await transport.startupError();
  if (error) {
    fail(error);
    return false;
  }
  return true;
}

export function call<T = any>(method: string, params: Record<string, unknown> = {}): Promise<T> {
  const id = nextId++;
  return new Promise<T>((resolve, reject) => {
    pending.set(id, { resolve, reject });
    transport.send(JSON.stringify({ id, method, params })).catch((e) => {
      pending.delete(id);
      reject(new Error(String(e)));
    });
  });
}

export function on(event: string, handler: Handler) {
  if (!handlers.has(event)) handlers.set(event, new Set());
  handlers.get(event)!.add(handler);
}

export async function retryBackend() {
  if (isTauri) await (await import("@tauri-apps/api/core")).invoke("backend_retry");
  location.reload();
}

export async function pickFiles(): Promise<string[]> {
  if (!isTauri) return [];
  const { open } = await import("@tauri-apps/plugin-dialog");
  return ((await open({ multiple: true, title: "Pick files" })) as string[] | null) ?? [];
}

/** multiple: several folders at once (Ctrl or Shift in the system's dialog). */
export async function pickFolder(title = "Pick a folder", multiple = false): Promise<string[]> {
  if (!isTauri) return [];
  const { open } = await import("@tauri-apps/plugin-dialog");
  const picked = (await open({ directory: true, multiple, title })) as string | string[] | null;
  return picked === null ? [] : Array.isArray(picked) ? picked : [picked];
}

export async function pickSavePath(name: string): Promise<string | null> {
  if (!isTauri) return `/tmp/${name}.zip`;
  const { save } = await import("@tauri-apps/plugin-dialog");
  return save({ defaultPath: `${name}.zip`, filters: [{ name: "ZIP files", extensions: ["zip"] }] });
}

export async function onNativeDrop(handlers: {
  over: () => void;
  leave: () => void;
  drop: (paths: string[]) => void;
}) {
  if (!isTauri) return;
  const { getCurrentWebview } = await import("@tauri-apps/api/webview");
  await getCurrentWebview().onDragDropEvent((event) => {
    const payload = event.payload;
    if (payload.type === "enter" || payload.type === "over") handlers.over();
    else if (payload.type === "drop") handlers.drop(payload.paths);
    else handlers.leave();
  });
}
