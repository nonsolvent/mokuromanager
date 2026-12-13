// Follows the system until the viewer picks a theme, then remembers the choice.
// Custom: three colours the viewer picks; the other shades are mixed from them in CSS (color-mix).
type Mode = "light" | "dark";
type Choice = Mode | "custom";
export type CustomColors = { background: string; text: string; highlight: string };

const KEY = "mokuromanager.theme";
const CUSTOM_KEY = "mokuromanager.customTheme";
// The light theme's own colours, as a start.
const DEFAULT_CUSTOM: CustomColors = { background: "#f5f1e8", text: "#211e1a", highlight: "#bd3b28" };
// Set on <html> for Custom; removed for the built-in themes, whose values live in app.css.
const CUSTOM_VARS = ["--paper", "--surface", "--surface-2", "--ink", "--ink-2", "--line", "--accent", "--accent-ink", "--accent-soft"];

export const isHex = (value: string) => /^#[0-9a-f]{6}$/i.test(value);

function read<T>(key: string, fallback: T, valid: (value: unknown) => boolean): T {
  try {
    const raw = localStorage.getItem(key);
    if (raw === null) return fallback;
    const value = key === CUSTOM_KEY ? JSON.parse(raw) : raw;
    return valid(value) ? (value as T) : fallback;
  } catch {
    return fallback;
  }
}

function write(key: string, value: string | null) {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch {
    // Not remembered between launches; the choice still works for this session.
  }
}

/** Relative luminance (WCAG) of a #rrggbb colour, 0 (black) to 1 (white). */
function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

const media = window.matchMedia("(prefers-color-scheme: dark)");

class ThemeState {
  choice = $state<Choice | null>(read<Choice | null>(KEY, null, (v) => v === "light" || v === "dark" || v === "custom"));
  custom = $state<CustomColors>(
    read(CUSTOM_KEY, DEFAULT_CUSTOM, (v) => !!v && typeof v === "object" && ["background", "text", "highlight"].every((k) => isHex((v as Record<string, string>)[k]))),
  );
  system = $state<Mode>(media.matches ? "dark" : "light");
  /** Light or dark, also for Custom (from its background): native controls and the title bar follow it. */
  current = $derived<Mode>(
    this.choice === "custom" ? (luminance(this.custom.background) < 0.4 ? "dark" : "light") : (this.choice ?? this.system),
  );

  constructor() {
    media.addEventListener("change", (e) => (this.system = e.matches ? "dark" : "light"));
    this.apply();
  }

  toggle() {
    this.set(this.current === "dark" ? "light" : "dark");
  }

  /** null: follow the system again. */
  set(choice: Choice | null) {
    const wasChosen = this.choice !== null;
    this.choice = choice;
    write(KEY, choice);
    if (choice || wasChosen) this.apply();
  }

  /** One of the custom colours, as #rrggbb. Ignored when it isn't one. save: false while a picker is dragged. */
  setCustom(key: keyof CustomColors, value: string, save = true) {
    if (!isHex(value)) return;
    this.custom = { ...this.custom, [key]: value.toLowerCase() };
    if (save) write(CUSTOM_KEY, JSON.stringify(this.custom));
    if (this.choice === "custom") this.apply();
  }

  // What was last set, so a drag in the colour picker only touches what changed.
  private applied: Record<string, string> = {};
  private windowTheme: Mode | null | undefined = undefined;

  private apply() {
    const root = document.documentElement;
    const next: Record<string, string> = {};
    if (this.choice === "custom") {
      // The built-in theme of the same brightness supplies what isn't picked (Ready green, error red, shadows).
      if (root.dataset.theme !== this.current) root.dataset.theme = this.current;
      const { background: bg, text, highlight } = this.custom;
      const mix = (a: string, share: number, b: string) => `color-mix(in srgb, ${a} ${share}%, ${b})`;
      const values: Record<string, string> = {
        "--paper": bg,
        // Panels: a little lighter than the background on light themes, a touch toward the text on dark ones.
        "--surface": this.current === "dark" ? mix(text, 6, bg) : mix("#ffffff", 55, bg),
        "--surface-2": mix(text, 12, bg),
        "--ink": text,
        "--ink-2": mix(text, 62, bg),
        "--line": mix(text, 20, bg),
        "--accent": highlight,
        "--accent-ink": luminance(highlight) > 0.45 ? "#161412" : "#fffaf3",
        "--accent-soft": mix(highlight, 24, bg),
      };
      Object.assign(next, values);
    } else if (this.choice) {
      if (root.dataset.theme !== this.choice) root.dataset.theme = this.choice;
    } else {
      delete root.dataset.theme;
    }
    for (const name of CUSTOM_VARS) {
      if (next[name] === this.applied[name]) continue;
      if (next[name] === undefined) root.style.removeProperty(name);
      else root.style.setProperty(name, next[name]);
    }
    this.applied = next;
    // A call into the window's shell (GTK restyles its frame): only when light/dark actually changes.
    const windowTheme = this.choice ? this.current : null;
    if (windowTheme !== this.windowTheme) {
      this.windowTheme = windowTheme;
      this.syncWindow(windowTheme);
    }
  }

  // Keeps the native title bar in step with an explicit choice; null hands it back to the system.
  private async syncWindow(choice: Mode | null) {
    if (!("__TAURI_INTERNALS__" in window)) return;
    const { getCurrentWindow } = await import("@tauri-apps/api/window");
    await getCurrentWindow().setTheme(choice).catch(() => {});
  }
}

export const theme = new ThemeState();
