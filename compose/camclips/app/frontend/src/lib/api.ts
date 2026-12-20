/** The camclips API (/api/v1). Times are Morocco's wall clock: "2026-12-18T14:30:00". */

export type Permission = "clips" | "admin";
export type Me = { kind: "user" | "key"; id: string; name: string; permissions: Permission[] };
export type AuthState = { setup: boolean; me: Me | null };

export type Camera = { id: string; name: string; earliest: string | null };
export type Overview = {
  version: string;
  now: string;
  today: string;
  zone: string;
  newest: string;
  max_minutes: number;
  keep_days: number;
  encoder: string | null;
  cameras: Camera[];
  dvr: { ok: boolean; problem: string | null; clock: string | null; home: string; in_step: boolean | null; syncing: boolean };
  disk_free: number;
  clips_used: number;
  clips_max: number;
};
export type Day = { camera: string; date: string; length: number; spans: { start: number; end: number }[] };
export type JobState = "queued" | "running" | "done" | "failed" | "cancelled";
export type Job = {
  id: string;
  camera: string;
  start: string;
  end: string;
  state: JobState;
  step: string;
  steps: string[];
  progress: number | null;
  detail: string;
  error: string | null;
  clip_id: string | null;
  ahead: number;
  bytes_done: number;
  bytes_total: number;
  created_at: number;
  finished_at: number | null;
};
export type Clip = {
  id: string;
  camera: string;
  camera_name: string;
  file_name: string;
  start: string;
  end: string;
  duration: number;
  size: number;
  width: number;
  height: number;
  skipped: number;
  created_at: number;
  expires_at: number;
  created_by: string | null;
};

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

/** Fired when the server says nobody is signed in (401): the sign-in screen comes back. */
export const SIGNED_OUT = "camclips:signed-out";

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/v1${path}`, {
      ...init,
      credentials: "same-origin",
      headers: {
        Accept: "application/json",
        // The page's own changes say so (batlab_common/web.py): what another site's page can't.
        "X-Camclips-Page": "1",
        ...(typeof init.body === "string" ? { "Content-Type": "application/json" } : {}),
      },
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError("Can't reach camclips. Check that you're on the home Wi-Fi.", 0);
  }
  if (!response.ok) {
    let detail: string | undefined;
    try {
      detail = (await response.json()).detail;
    } catch {
      // not JSON: a proxy's page (camclips down, Caddy answering)
    }
    if (response.status === 401 && !path.startsWith("/auth/")) window.dispatchEvent(new Event(SIGNED_OUT));
    if (!detail && response.status === 502) detail = "camclips isn't running right now. Try again in a minute.";
    throw new ApiError(detail ?? `The server answered ${response.status}.`, response.status);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

export const api = {
  authState: () => request<AuthState>("/auth/state"),
  login: (username: string, password: string) => request<Me>("/auth/login", json("POST", { username, password })),
  logout: () => request<void>("/auth/logout", { method: "POST" }),
  overview: () => request<Overview>("/overview"),
  day: (camera: string, date: string) => request<Day>(`/cameras/${camera}/day?date=${date}`),
  jobs: () => request<Job[]>("/jobs"),
  job: (id: string) => request<Job>(`/jobs/${id}`),
  make: (camera: string, start: string, end: string) => request<Job>("/jobs", json("POST", { camera, start, end })),
  cancel: (id: string) => request<Job>(`/jobs/${id}`, { method: "DELETE" }),
  clips: () => request<Clip[]>("/clips"),
  remove: (id: string) => request<void>(`/clips/${id}`, { method: "DELETE" }),
};

export const urls = {
  live: (camera: string, tick: number) => `/api/v1/cameras/${camera}/live.jpg?t=${tick}`,
  frame: (camera: string, at: string) => `/api/v1/cameras/${camera}/frame.jpg?at=${encodeURIComponent(at)}`,
  play: (clip: string) => `/api/v1/clips/${clip}/video`,
  download: (clip: string) => `/api/v1/clips/${clip}/video?download=1`,
  picture: (clip: string) => `/api/v1/clips/${clip}/picture.jpg`,
};

export function errorText(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}
