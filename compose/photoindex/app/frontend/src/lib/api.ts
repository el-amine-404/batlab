/** The photoindex API (/api/v1): reads only, behind the sign-in (photoindex/web.py). */

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

/** Fired when the server says nobody is signed in: the sign-in screen comes back. */
export const SIGNED_OUT = "photoindex:signed-out";

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/v1${path}`, {
      ...init,
      credentials: "same-origin",
      headers: {
        Accept: "application/json",
        // The page's own changes say so: what another site's page can't (batlab_common/web.py).
        "X-Photoindex-Page": "1",
        ...(typeof init.body === "string" ? { "Content-Type": "application/json" } : {}),
      },
    });
  } catch {
    throw new ApiError("Can't reach lab2. Check that you're on the home network or on Tailscale.", 0);
  }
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

export const post = <T,>(path: string, body: unknown) => request<T>(path, { method: "POST", body: JSON.stringify(body) });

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
