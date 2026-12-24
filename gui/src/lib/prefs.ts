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
export function applyDensity(compact: boolean) {
  if (compact) document.documentElement.dataset.density = "compact";
  else delete document.documentElement.dataset.density;
}
const listeners = new Set<() => void>();
export function applyMotion(reduce: boolean) {
  if (reduce) document.documentElement.dataset.motion = "reduce";
  else delete document.documentElement.dataset.motion;
  listeners.forEach((f) => f());
}
export function onMotion(f: () => void) {
  listeners.add(f);
  return () => void listeners.delete(f);
}
export function applyTheme(theme: Theme) {
  if (theme === "system") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
  window.dispatchEvent(new Event("themechange"));
}
