import { useCallback, useEffect, useRef, useState, type RefObject } from "react";

import { ApiError, request } from "./api";

export const reduceMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/** GET path now, and again every `every` ms while the page is visible. */
export function useData<T>(path: string | null, every = 60_000) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    if (!path) return;
    try {
      setData(await request<T>(path));
      setError(null);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Something went wrong.");
    }
  }, [path]);
  useEffect(() => {
    load();
    const timer = window.setInterval(() => document.visibilityState === "visible" && load(), every);
    return () => window.clearInterval(timer);
  }, [load, every]);
  return { data, error, reload: load };
}

/** The value, counting up from 0 the first time it arrives (not with Reduce Motion). */
export function useCountUp(value: number | undefined, ms = 1400) {
  const [shown, setShown] = useState(0);
  const started = useRef(false);
  useEffect(() => {
    if (value === undefined) return;
    if (started.current || reduceMotion()) {
      setShown(value);
      return;
    }
    started.current = true;
    const t0 = performance.now();
    let frame = 0;
    const step = (now: number) => {
      const x = Math.min(1, (now - t0) / ms);
      setShown(value * (1 - (1 - x) ** 4));
      if (x < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [value, ms]);
  return shown;
}

export function useDark() {
  const query = "(prefers-color-scheme: dark)";
  const [dark, setDark] = useState(() => matchMedia(query).matches);
  useEffect(() => {
    const media = matchMedia(query);
    const changed = () => setDark(media.matches);
    media.addEventListener("change", changed);
    return () => media.removeEventListener("change", changed);
  }, []);
  return dark;
}

export type Palette = ReturnType<typeof palette>;

export function palette(dark: boolean) {
  return dark
    ? { ink: "#F4F4F5", muted: "#A1A1AA", line: "#26262B", soft: "#202024", card: "#141416", acc: "#8EA2FF", acc2: "#F5B54A",
        light: "#C9D2FF", none: "#3A3A42", land: "#232327", landb: "#0A0A0B", good: "#4ADE80",
        onColour: "#141416",
        heat: ["#202024", "#3B4580", "#5E6CD0", "#8EA2FF", "#C9D2FF"],
        series: ["#8EA2FF", "#F5B54A", "#7FE6D8", "#F8A8D2", "#C9A7FF", "#8EEDB0", "#FF9F7A", "#A1A1AA"] }
    : { ink: "#18181B", muted: "#5F5F69", line: "#E4E4E7", soft: "#F1F1F3", card: "#FFFFFF", acc: "#4F5BD5", acc2: "#C26F06",
        light: "#A9B0F2", none: "#E4E4E7", land: "#E4E4E7", landb: "#FFFFFF", good: "#15803D",
        onColour: "#FFFFFF",
        heat: ["#F1F1F3", "#C9CDF6", "#949CEB", "#6470DD", "#3B45B0"],
        series: ["#4F5BD5", "#C26F06", "#0F766E", "#B4235E", "#6D28D9", "#15803D", "#B45309", "#52525B"] };
}

export const fmt = (value: number, digits = 0) =>
  value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });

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

export const clock = (iso: string) => new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });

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
