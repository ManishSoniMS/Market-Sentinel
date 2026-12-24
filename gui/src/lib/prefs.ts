/* The only things kept in localStorage: theme and interface preferences. */
export type Theme = "system" | "light" | "dark";

export function read(key: string): string | null {
  try {
    return localStorage.getItem(`sentinel.${key}`);
  } catch {
    return null;
  }
}
export function write(key: string, value: string) {
  try {
    localStorage.setItem(`sentinel.${key}`, value);
  } catch {
    /* private mode: the choice lasts for this page only */
  }
}
export function applyTheme(theme: Theme) {
  if (theme === "system") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
  window.dispatchEvent(new Event("themechange"));
}
