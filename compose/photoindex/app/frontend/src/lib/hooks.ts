import { useCallback, useEffect, useRef, useState, type RefObject } from "react";

import { ApiError, RETRY, request } from "./api";

export const reduceMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/** GET path now, and again every `every` ms while the page is visible. */
export function useData<T>(path: string | null, every = 60_000) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Which path the data shown is of: a slow answer to an older path is not shown over a newer one, and
  // `fresh` says whether what is shown is of the path asked now (false while a new one is on its way).
  const [of, setOf] = useState<string | null>(null);
  const asked = useRef(path);
  asked.current = path;
  const load = useCallback(async () => {
    if (!path) return;
    try {
      const got = await request<T>(path);
      if (asked.current !== path) return;
      setData(got);
      setOf(path);
      setError(null);
    } catch (caught) {
      if (asked.current !== path) return;
      setError(caught instanceof ApiError ? caught.message : "Something went wrong.");
    }
  }, [path]);
  useEffect(() => {
    load();
    const timer = window.setInterval(() => document.visibilityState === "visible" && load(), every);
    // Try again (the banner), the network back: asked again at once rather than at the next turn.
    window.addEventListener(RETRY, load);
    window.addEventListener("online", load);
    return () => { window.clearInterval(timer); window.removeEventListener(RETRY, load); window.removeEventListener("online", load); };
  }, [load, every]);
  return { data, error, reload: load, fresh: of === path };
}

export type Theme = "system" | "light" | "dark";
const THEME_KEY = "photos:theme";
const DEVICE_DARK = "(prefers-color-scheme: dark)";

/** The theme chosen (System, Light, Dark), and a setter: put on <html data-theme> at once (public/theme.js did
 * it before the first paint) and kept in this browser. */
export function themeChosen(): Theme {
  const t = localStorage.getItem(THEME_KEY);
  return t === "light" || t === "dark" ? t : "system";
}
export function setTheme(t: Theme) {
  if (t === "system") localStorage.removeItem(THEME_KEY); else localStorage.setItem(THEME_KEY, t);
  applyTheme();
}
function applyTheme() {
  const t = themeChosen();
  const dark = t === "dark" || (t === "system" && matchMedia(DEVICE_DARK).matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
}

/** Whether the dark theme is on: follows the switch, and the device while the switch says System. */
export function useDark() {
  const read = () => document.documentElement.dataset.theme === "dark";
  const [dark, setDark] = useState(read);
  useEffect(() => {
    const media = matchMedia(DEVICE_DARK);
    const device = () => { if (themeChosen() === "system") applyTheme(); };
    const seen = new MutationObserver(() => setDark(read()));
    seen.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    media.addEventListener("change", device);
    return () => { media.removeEventListener("change", device); seen.disconnect(); };
  }, []);
  return dark;
}

export type Palette = ReturnType<typeof palette>;

/** The colours scripts need (charts, maps), read from the design tokens (tokens.css), never copied here.
 * dark only says which theme is on, so a memo made with it is made again when the theme changes. */
export function palette(dark: boolean) {
  void dark;
  const css = getComputedStyle(document.documentElement);
  const v = (name: string) => css.getPropertyValue(`--${name}`).trim();
  return {
    ink: v("ink"), muted: v("muted"), line: v("line"), soft: v("soft"), card: v("card"), acc: v("acc"), acc2: v("acc2"),
    light: v("chart-light"), none: v("chart-none"), land: v("map-land"), landb: v("map-edge"), good: v("good"),
    onColour: v("card"),
    heat: [0, 1, 2, 3, 4].map((i) => v(`heat-${i}`)),
    series: [1, 2, 3, 4, 5, 6, 7, 8].map((i) => v(`chart-${i}`)),
  };
}

/** 12345.678 → "12,346" (digits 0) or "12,345.7" (digits 1), as en-US writes it. Done by hand: the first
 * Intl.NumberFormat loads the browser's locale data, a quarter of a second on a slow phone. */
export const fmt = (value: number, digits = 0) => {
  if (!Number.isFinite(value)) return String(value);
  const fixed = Math.abs(value).toFixed(digits);
  const [whole, part] = fixed.split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const negative = value < 0 && Number(fixed) !== 0;
  return `${negative ? "-" : ""}${grouped}${part ? `.${part}` : ""}`;
};

export const gb = (bytes: number) => fmt(bytes / 1e9, bytes >= 1e11 ? 0 : 1);

/** A size in the unit that reads best: 412 KB, 3.4 MB, 12.2 GB. */
export function size(bytes: number) {
  const units = [["TB", 1e12], ["GB", 1e9], ["MB", 1e6], ["KB", 1e3]] as const;
  for (const [unit, n] of units) if (bytes >= n) return `${fmt(bytes / n, bytes / n >= 100 ? 0 : 1)} ${unit}`;
  return `${fmt(bytes)} B`;
}

export const escapeHtml = (text: string) =>
  text.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);

/** A choice kept in the browser (localStorage), such as a chart's type. */
export function usePersisted<T extends string>(key: string, initial: T, allowed: readonly T[]) {
  const [value, setValue] = useState<T>(() => {
    const saved = localStorage.getItem(`photos:${key}`) as T | null;
    return saved && allowed.includes(saved) ? saved : initial;
  });
  const set = useCallback((next: T) => {
    localStorage.setItem(`photos:${key}`, next);
    setValue(next);
  }, [key]);
  return [value, set] as const;
}

/** Closes a popover on Escape or a click outside it. */
export function useDismiss(box: RefObject<HTMLElement | null>, open: boolean, close: () => void) {
  useEffect(() => {
    if (!open) return;
    const handle = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === "Escape" : !box.current?.contains(e.target as Node)) close();
    };
    document.addEventListener("mousedown", handle);
    document.addEventListener("keydown", handle);
    return () => {
      document.removeEventListener("mousedown", handle);
      document.removeEventListener("keydown", handle);
    };
  }, [box, open, close]);
}

/** 14:05, in this browser's time. */
export const clock = (iso: string) => { const d = new Date(iso); return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; };

export function ago(iso: string) {
  const minutes = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

/** State kept for this browser tab (sessionStorage), so it survives opening something and coming back. */
export function useTabState<T>(key: string, initial: T): [T, (next: T | ((old: T) => T)) => void] {
  const [value, setValue] = useState<T>(() => {
    try {
      const saved = sessionStorage.getItem(`photos:${key}`);
      return saved === null ? initial : (JSON.parse(saved) as T);
    } catch { return initial; }
  });
  const set = (next: T | ((old: T) => T)) => setValue((old) => {
    const made = typeof next === "function" ? (next as (old: T) => T)(old) : next;
    try { sessionStorage.setItem(`photos:${key}`, JSON.stringify(made)); } catch { /* full or blocked: kept in memory only */ }
    return made;
  });
  return [value, set];
}

/** True on a narrow screen (a phone), kept up to date when it turns. */
export function useSmall(width = 600) {
  const query = `(max-width: ${width}px)`;
  const [small, setSmall] = useState(() => matchMedia(query).matches);
  useEffect(() => {
    const list = matchMedia(query);
    const changed = () => setSmall(list.matches);
    list.addEventListener("change", changed);
    return () => list.removeEventListener("change", changed);
  }, [query]);
  return small;
}
