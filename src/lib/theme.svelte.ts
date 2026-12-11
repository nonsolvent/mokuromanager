// Follows the system until the viewer picks a theme, then remembers the choice.
type Theme = "light" | "dark";
const KEY = "mokuromanager.theme";

function saved(): Theme | null {
  try {
    const value = localStorage.getItem(KEY);
    return value === "light" || value === "dark" ? value : null;
  } catch {
    return null;
  }
}

const media = window.matchMedia("(prefers-color-scheme: dark)");

class ThemeState {
  choice = $state<Theme | null>(saved());
  system = $state<Theme>(media.matches ? "dark" : "light");
  current = $derived<Theme>(this.choice ?? this.system);

  constructor() {
    media.addEventListener("change", (e) => (this.system = e.matches ? "dark" : "light"));
    this.apply();
  }

  toggle() {
    this.choice = this.current === "dark" ? "light" : "dark";
    try {
      localStorage.setItem(KEY, this.choice);
    } catch {
      // Not remembered between launches; the toggle still works for this session.
    }
    this.apply();
  }

  private apply() {
    if (!this.choice) return;
    document.documentElement.dataset.theme = this.choice;
    this.syncWindow(this.choice);
  }

  // Keeps the native title bar in step with an explicit choice.
  private async syncWindow(choice: Theme) {
    if (!("__TAURI_INTERNALS__" in window)) return;
    const { getCurrentWindow } = await import("@tauri-apps/api/window");
    await getCurrentWindow().setTheme(choice).catch(() => {});
  }
}

export const theme = new ThemeState();
