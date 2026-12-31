/** The photoindex API (/api/v1): reads only, behind the sign-in (photoindex/web.py). */

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

/** Fired when the server says nobody is signed in: the sign-in screen comes back. */
export const SIGNED_OUT = "photoindex:signed-out";

// ---- when lab2 is busy or away --------------------------------------------------------------------------
// The server says "busy" at once when its line is full (503 with X-Not-Started: nothing was done, see
// photoindex/guard.py Admit), Caddy says 502/504 while it restarts. A read is asked again by itself a few times,
// further apart each time (with a little chance in it, so a hundred pages don't all come back on the same
// second); a change only when the server said it wasn't started. The banner (components/LinkStatus) shows it.
export type LinkState = "ok" | "busy" | "down" | "offline";
export const LINK = "photoindex:link";
/** Fired by the banner's Try again (and when the network comes back): useData asks again. */
export const RETRY = "photoindex:retry";
const BACKOFF_MS = [1_000, 2_500, 6_000];
let linkNow: LinkState = "ok";
function say(state: LinkState, retryMs = 0) {
  if (state === linkNow && state === "ok") return;
  linkNow = state;
  window.dispatchEvent(new CustomEvent(LINK, { detail: { state, retryMs } }));
}
export const linkState = () => linkNow;
function pause(ms: number, signal?: AbortSignal | null) {
  return new Promise<void>((done, fail) => {
    const t = window.setTimeout(done, ms);
    signal?.addEventListener("abort", () => { window.clearTimeout(t); fail(new DOMException("Aborted", "AbortError")); }, { once: true });
  });
}
function backoff(attempt: number, retryAfter: string | null) {
  const said = Number(retryAfter) * 1000;
  const base = Math.max(BACKOFF_MS[Math.min(attempt, BACKOFF_MS.length - 1)], Number.isFinite(said) ? said : 0);
  return Math.round(base * (0.6 + Math.random() * 0.8));
}

// ---- one click, one change -------------------------------------------------------------------------------
// A change (not a GET) sent again while the same one is on its way gets the first one's answer, not a second
// request; the button pressed for it ignores clicks until the answer comes (data-busy, aria-busy), whatever the
// component does; and no request waits for ever (WAIT_MS, or `wait` for a known long one). The server refuses
// the same change twice too, and stops a statement past its budget (photoindex/guard.py): this is the page's half.
const WAIT_MS = 60_000;
const PRESSED_MS = 2_000; // a change sent this soon after a press is that button's
const going = new Map<string, Promise<unknown>>();
let pressed: { el: HTMLElement; at: number } | null = null;

if (typeof document !== "undefined") {
  document.addEventListener("click", (e) => {
    const el = (e.target as Element | null)?.closest?.<HTMLElement>("button, [role='button'], [role='menuitem'], [role='menuitemradio'], a.btn");
    if (el?.dataset.busy) { e.preventDefault(); e.stopImmediatePropagation(); return; }
    pressed = el ? { el, at: performance.now() } : null;
  }, true);
}

function holdPressed(): () => void {
  const p = pressed;
  if (!p || performance.now() - p.at > PRESSED_MS || !p.el.isConnected) return () => undefined;
  const { el } = p;
  const count = Number(el.dataset.busy || 0) + 1;
  el.dataset.busy = String(count);
  el.setAttribute("aria-busy", "true");
  return () => {
    const left = Number(el.dataset.busy || 1) - 1;
    if (left > 0) el.dataset.busy = String(left);
    else { delete el.dataset.busy; el.removeAttribute("aria-busy"); }
  };
}

export async function request<T>(path: string, init: RequestInit = {}, wait = WAIT_MS): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  if (method === "GET") return send<T>(path, init, wait);
  const key = `${method} ${path} ${typeof init.body === "string" ? init.body : ""}`;
  const already = going.get(key);
  if (already) return already as Promise<T>;
  const release = holdPressed();
  const sent = send<T>(path, init, wait).finally(() => { going.delete(key); release(); });
  going.set(key, sent);
  return sent;
}

/** The caller's signal and the deadline's, as one (AbortSignal.any where there is one: Safari 17.4 and later). */
function both(theirs: AbortSignal | null | undefined, timer: AbortController): AbortSignal {
  if (!theirs) return timer.signal;
  if (typeof AbortSignal.any === "function") return AbortSignal.any([theirs, timer.signal]);
  theirs.addEventListener("abort", () => timer.abort(), { once: true });
  return timer.signal;
}

async function send<T>(path: string, init: RequestInit, wait: number): Promise<T> {
  const read = (init.method ?? "GET").toUpperCase() === "GET";
  for (let attempt = 0; ; attempt++) {
    const last = attempt >= BACKOFF_MS.length;
    let response: Response;
    try {
      response = await once(path, init, wait);
    } catch (error) {
      const away = error instanceof ApiError && error.status === 0 && !error.message.startsWith("lab2 didn't answer");
      if (!away || !read || last) {
        if (away) say(navigator.onLine === false ? "offline" : "down");
        throw error;
      }
      const ms = backoff(attempt, null);
      say(navigator.onLine === false ? "offline" : "down", ms);
      await pause(ms, init.signal);
      continue;
    }
    const notStarted = response.headers.get("x-not-started") === "1";
    if (!last && (response.status === 502 || response.status === 504 || (response.status === 503 && notStarted)) && (read || notStarted)) {
      const ms = backoff(attempt, response.headers.get("retry-after"));
      say(response.status === 503 ? "busy" : "down", ms);
      await pause(ms, init.signal);
      continue;
    }
    if (response.status < 500) say("ok");
    return answer<T>(path, response);
  }
}

async function once(path: string, init: RequestInit, wait: number): Promise<Response> {
  let response: Response;
  const timer = new AbortController();
  const late = window.setTimeout(() => timer.abort(), wait);
  try {
    response = await fetch(`/api/v1${path}`, {
      ...init,
      signal: both(init.signal, timer),
      credentials: "same-origin",
      headers: {
        Accept: "application/json",
        // The page's own changes say so: what another site's page can't (batlab_common/web.py).
        "X-Photoindex-Page": "1",
        ...(typeof init.body === "string" ? { "Content-Type": "application/json" } : {}),
      },
    });
  } catch (error) {
    window.clearTimeout(late);
    if (init.signal?.aborted) throw error; // the caller stopped it
    if (timer.signal.aborted) throw new ApiError(`lab2 didn't answer within ${Math.round(wait / 1000)} s (busy or too hot): nothing more was sent. Try again in a moment.`, 0);
    throw new ApiError("Can't reach lab2. Check that you're on the home network or on Tailscale.", 0);
  }
  window.clearTimeout(late);
  return response;
}

async function answer<T>(path: string, response: Response): Promise<T> {
  if (!response.ok) {
    let detail: string | undefined;
    try {
      const got = (await response.json()).detail;
      // FastAPI's own refusals are a list ({loc, msg}): their messages, not "[object Object]".
      detail = typeof got === "string" ? got : Array.isArray(got) ? got.map((d) => d?.msg ?? String(d)).join("; ") : undefined;
    } catch {
      // not JSON: a proxy's error page
    }
    if (response.status === 401 && !path.startsWith("/auth/")) window.dispatchEvent(new Event(SIGNED_OUT));
    throw new ApiError(detail ?? `The server answered ${response.status}.`, response.status);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const post = <T,>(path: string, body: unknown, wait?: number) => request<T>(path, { method: "POST", body: JSON.stringify(body) }, wait);

export type Me = { kind: "user" | "key"; id: string; name: string; permissions: string[] };
export type AuthState = { setup: boolean; me: Me | null };

export type Overview = {
  files: number; photos: number; videos: number; bytes: number; photo_bytes: number; video_bytes: number;
  video_hours: number; first_year: number | null; last_year: number | null; faces: number;
  duplicates: Record<string, number>;
};
export type Part = { key: string; label: string; count: number; pct: number; hint: string };
/** One ring of How complete the index is; total: its own (the videos), else every file; where: the cache it counts. */
export type Ring = { key: string; label: string; hint: string; count: number; title: string; note: string; fix?: boolean; parts: Part[]; total?: number;
  where?: { folder: string; bytes: number; size: string; most?: string } };
export type FixRow = { folder: string; files: number; missing: number; approximate: number };
export type Fix = { folders: number; rows: FixRow[] };
export type Point = { lat: number; lon: number; photos: number; videos: number; precision: string; error_m: number | null; from: number | null; to: number | null; town: string };
export type Places = { points: Point[]; top: { name: string; photos: number; videos: number; lat: number; lon: number }[]; places: number; with_place: number };
export type Timeline = { months: string[]; photos: number[]; videos: number[]; days: [string, number, number][]; busiest?: number; busiest_count?: number; undated: number };
export type Calendar = { years: number[]; year: number | null; days: [string, number][] };
export type Format = { format: string; files: number; bytes: number; kind: string };
export type FolderRow = { name: string; path: string | null; files: number; bytes: number; deeper: boolean };
export type Folders = { path: string; files: number; bytes: number; folders: FolderRow[] };
export type Camera = { camera: string; files: number; maker?: string; photos?: number; videos?: number; from?: number | null; to?: number | null;
  photo_px?: [number, number] | null; video_px?: [number, number] | null; group?: number };
export type Health = { checked_30_days: number; rot: number; unstable: number; unreadable_tags: number; hash_errors: number; moved_week: number; gone_week: number };
export type Step = { key: string; label: string; about?: string; state: "done" | "now" | "next" };
export type Job = {
  running: boolean; temperature: number | null; phase?: string; label?: string; pct?: number; done?: number; total?: number;
  bytes_done?: number; bytes_total?: number; rate?: number | null; unit?: "bytes" | "files" | null; eta?: string | null;
  paused?: string | null; paused_since?: string | null; paused_minutes?: number | null; started?: string; steps?: Step[];
  step?: number; steps_total?: number; last_finished?: string | null; last_status?: string | null;
  overall?: { done: number; total: number; unit: "bytes" | "files" } | null;
};
export type Heat = { now: number | null; pause_at: number; resume_at: number; samples: [string, number | null, boolean][]; paused_since: string | null };
/** [lon, lat, photos, videos, precision, error_m, first year, last year, a few file ids, town index] */
export type Spot = [number, number, number, number, string, number | null, number | null, number | null, number[], number];
export type Spots = { spots: Spot[]; towns: string[] };
export type Faces = { faces: { id: number; folder: string; score: number }[]; total: number };
