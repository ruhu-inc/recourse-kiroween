// Theme preference. "system" follows the operating system (no attribute on
// <html>, tokens resolve through light-dark()); "light" / "dark" pin it with
// html[data-theme]. index.html applies a saved choice before first paint, so
// a pinned theme never flashes the other one on load.
export type ThemePreference = "system" | "light" | "dark";

export const THEME_STORAGE_KEY = "recourse-theme";

export function readTheme(): ThemePreference {
  try {
    const saved = localStorage.getItem(THEME_STORAGE_KEY);
    return saved === "light" || saved === "dark" ? saved : "system";
  } catch {
    return "system";
  }
}

export function applyTheme(theme: ThemePreference): void {
  const root = document.documentElement;
  if (theme === "system") delete root.dataset.theme;
  else root.dataset.theme = theme;
  try {
    if (theme === "system") localStorage.removeItem(THEME_STORAGE_KEY);
    else localStorage.setItem(THEME_STORAGE_KEY, theme);
  } catch {
    // Storage can be unavailable (private mode); the choice lasts this visit.
  }
}
