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
  dvr: { ok: boolean; problem: string | null; clock: string | null; home: string; in_step: boolean | null; syncing: boolean; off: Off[] };
  disk_free: number;
  clips_used: number;
  clips_max: number;
};
/** When the time printed on the pictures wasn't Morocco's: from, to (null: still), seconds ahead. */
export type Off = [number, number | null, number];
/** Seconds of the wall clock counted as if it were UTC, [from, to). */
export type Span = [number, number];
export type Day = { date: string; recorded: number; ready: number };
export type CameraTimeline = { id: string; first: number | null; recorded: Span[]; ready: Span[]; days: Day[] };
export type Timeline = {
  cameras: CameraTimeline[];
  preparing: { camera: string | null; since: string | null; waiting: "watching" | "hot" | "done" | null };
};
/** Photo n of a part shows the second start + n. */
export type PhotoPart = { name: string; start: number; length: number };
export type Quality = "sd" | "hd" | "full";
export type Playback = { id: string; url: string; start: string; until: string | null };
export type SaveQuality = "original" | Quality;
export type PhotoQuality = "full" | "png" | "hd" | "sd";
export type JobState = "queued" | "running" | "done" | "failed" | "cancelled";
export type Job = {
  id: string;
  camera: string;
  camera_name: string;
  start: string;
  end: string;
  length: number;
  quality: SaveQuality;
  for_watching: string | null;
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
  quality: SaveQuality;
  codec: string;
  downloads: number;
  shared: boolean;
  watchable: boolean;
};
type Picture = { codec: string; width: number; height: number; fps: number; kbits: number };
export type Device = {
  model: string;
  firmware: string;
  inputs: number;
  inputs_used: number;
  disks: { megabytes: number; status: string }[];
  cameras: Record<string, { input: number; name: string; main: Picture; sub: Picture; model: string }>;
  photos_bytes: number;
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
  timeline: () => request<Timeline>("/timeline"),
  /** open: this day is the one on the screen, so its photos are made first. */
  parts: (camera: string, date: string, open: boolean) =>
    request<PhotoPart[]>(`/cameras/${camera}/parts?date=${date}${open ? "&open=1" : ""}`),
  device: () => request<Device>("/device"),
  setModel: (camera: string, model: string) => request<void>(`/cameras/${camera}/model`, json("PUT", { model })),
  /** at null: live. */
  play: (viewer: string, camera: string, at: string | null, quality: Quality) =>
    request<Playback>("/play", json("POST", { viewer, camera, at, quality })),
  // keepalive: also sent when the page is closing.
  leave: (viewer: string) => request<void>(`/play/${viewer}`, { method: "DELETE", keepalive: true }),
  jobs: () => request<Job[]>("/jobs"),
  save: (camera: string, parts: { start: string; end: string }[], quality: SaveQuality, named: boolean) =>
    request<Job>("/jobs", json("POST", { camera, parts, quality, named })),
  cancel: (id: string) => request<Job>(`/jobs/${id}`, { method: "DELETE" }),
  clips: () => request<Clip[]>("/clips"),
  remove: (id: string) => request<void>(`/clips/${id}`, { method: "DELETE" }),
  convert: (id: string) => request<Job>(`/clips/${id}/watchable`, { method: "POST" }),
  share: (id: string) => request<{ path: string }>(`/clips/${id}/link`, { method: "POST" }),
};

const wall = encodeURIComponent;
export const urls = {
  frame: (camera: string, at: string) => `/api/v1/cameras/${camera}/frame.jpg?at=${wall(at)}`,
  photo: (camera: string, at: string, quality: PhotoQuality, named: boolean) =>
    `/api/v1/cameras/${camera}/photo?at=${wall(at)}&quality=${quality}&named=${named}`,
  part: (camera: string, name: string) => `/api/v1/cameras/${camera}/parts/${name}.mp4`,
  strip: (camera: string, name: string) => `/api/v1/cameras/${camera}/parts/${name}.jpg`,
  live: (camera: string, viewer: string, quality: Quality) => `/api/v1/cameras/${camera}/live.mp4?viewer=${viewer}&quality=${quality}`,
  video: (clip: string, converted: boolean) => `/api/v1/clips/${clip}/video${converted ? "?converted=1" : ""}`,
  download: (clip: string) => `/api/v1/clips/${clip}/video?download=1`,
  picture: (clip: string) => `/api/v1/clips/${clip}/picture.jpg`,
};

export function errorText(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}
