/**
 * What is on the screen and why: the moment, the cameras, playing, zoom and
 * the parts being saved. One object; the components show pieces of it
 * (useView) and call it. Moments are wall times in ms (lib/time.ts).
 */
import { useSyncExternalStore } from "react";

import type { CameraTimeline, Quality, SaveQuality, Span, Timeline } from "./api";
import { urls } from "./api";
import { PhotoScreen, Photos, picture } from "./photos";
import { Stream } from "./stream";
import { fromMs, wallMs } from "./time";
import { Zoom } from "./zoom";

export const DAY = 86_400_000;
export const QUALITIES: Quality[] = ["sd", "hd", "full"];
export const SPEEDS = [1, 8, 30, 60];
/** The DVR writes a little late: the newest moment that can be asked for is this old. */
const LAG = 35_000;
export const MAX_PART = 4 * 3600_000;

/** A part to save. cam: which camera, 2 for both. */
export type Part = { id: number; cam: number; a: number; b: number; error: string };
export type Edge = "a" | "b" | "n";

export type State = {
  /** The moment on the screen. */
  t: number;
  /** The camera chosen (the focused one of two). */
  cam: number;
  two: boolean;
  quality: number;
  speed: number;
  live: boolean;
  /** Whether it plays, or will as soon as it is loaded. */
  playing: boolean;
  loading: boolean;
  /** Whether the pictures are the moving ones (else the photos). */
  moving: boolean;
  /** A photo is on its way. */
  fetching: boolean;
  error: string;
  /** How much time the timeline shows, ms. */
  span: number;
  full: boolean;
  /** Zoom of the focused camera. */
  zoom: number;
  saving: boolean;
  parts: Part[];
  part: number;
  join: boolean;
  saveQuality: SaveQuality;
  named: boolean;
  /** Counts what the canvases need to be drawn again for. */
  drawn: number;
};

const stored = <T extends string>(key: string, allowed: readonly T[], otherwise: T): T => {
  const value = localStorage.getItem(`camclips:${key}`) as T | null;
  return value && allowed.includes(value) ? value : otherwise;
};

class Pane {
  readonly zoom: Zoom;
  readonly photo: PhotoScreen;
  readonly stream: Stream;
  ready = false;
  private stillFor = "";
  private stillAsked: AbortController | null = null;
  private readonly off: () => void;
  private readonly size: ResizeObserver;

  constructor(private view: View, readonly index: number, readonly pane: HTMLElement) {
    const find = <T extends Element>(name: string) => pane.querySelector<T>(`[data-${name}]`)!;
    this.lens = find("lens");
    this.photos = find("photos");
    this.still = find("still");
    this.video = find("video");
    this.zoom = new Zoom(pane, this.lens, () => view.zoomed(this));
    this.photo = new PhotoScreen(this.photos, view.photos[index], (on) => view.set({ fetching: on }));
    this.stream = new Stream(this.video, view.cameras[index].id, {
      now: () => view.now(),
      ready: () => view.ready(this),
      waiting: (on) => view.waiting(this, on),
      ended: (ms) => view.ended(this, ms),
      failed: (message) => view.failed(message),
    });
    this.off = this.zoom.gestures({ focus: () => view.focus(index), tap: () => view.toggle() });
    this.size = new ResizeObserver(() => this.zoom.place());
    this.size.observe(pane);
  }

  readonly lens: HTMLElement;
  readonly photos: HTMLCanvasElement;
  readonly still: HTMLCanvasElement;
  readonly video: HTMLVideoElement;

  close(): void {
    this.off();
    this.size.disconnect();
    this.photo.close();
    this.stillAsked?.abort();
    this.stream.close();
  }

  /** The layer to see, for the small map. */
  get picture(): HTMLCanvasElement | HTMLVideoElement {
    return !this.video.hidden ? this.video : !this.still.hidden ? this.still : this.photos;
  }

  /** The DVR's own picture of a moment, sharp, over the photo; quality "": none. */
  sharpen(ms: number, quality: "" | "hd" | "full"): void {
    const key = quality && `${ms}/${quality}`;
    if (key === this.stillFor) return;
    this.stillFor = key;
    this.stillAsked?.abort();
    this.still.hidden = true;
    if (!quality) return;
    const asked = (this.stillAsked = new AbortController());
    this.view.set({ fetching: true });
    void picture(urls.photo(this.view.cameras[this.index].id, fromMs(ms), quality, false), asked.signal).then((image) => {
      if (asked.signal.aborted) return;
      this.view.set({ fetching: false });
      if (!image) return;
      this.still.width = image.width;
      this.still.height = image.height;
      this.still.getContext("2d")?.drawImage(image, 0, 0);
      this.still.hidden = false;
      this.view.zoomed(this);
    });
  }
}

export class View {
  state: State;
  readonly photos: Photos[];
  panes: (Pane | undefined)[] = [];
  private listeners = new Set<() => void>();
  private timelines: CameraTimeline[] = [];
  private frame = 0;
  private before = 0;
  private spanAim = 0;
  /** Whether to play again after the finger leaves the timeline. */
  private again = false;
  private held = false;
  private rest = 0;
  private loadedAt = 0;

  constructor(readonly cameras: { id: string; name: string }[], private clock: { now: number; at: number }) {
    this.photos = cameras.map((c) => new Photos(c.id, () => this.redraw()));
    const now = this.now();
    let cam = Math.max(0, cameras.findIndex((c) => c.id === localStorage.getItem("camclips:camera")));
    let t = Math.floor((now - LAG) / 1000) * 1000;
    // A link to a moment: #cam=rooftop&t=2026-12-23T12:43:40
    const link = new URLSearchParams(window.location.hash.slice(1));
    const linked = wallMs(link.get("t") ?? "");
    if (!Number.isNaN(linked)) {
      t = Math.min(linked, t);
      cam = Math.max(0, cameras.findIndex((c) => c.id === link.get("cam")));
      history.replaceState(null, "", window.location.pathname);
    }
    this.state = {
      t, cam, two: false, quality: QUALITIES.indexOf(stored("quality", QUALITIES, "sd")), speed: 1, live: false, playing: false,
      loading: false, moving: false, fetching: false, error: "", span: 600_000, full: false, zoom: 1, saving: false, parts: [],
      part: -1, join: false, saveQuality: stored("save", ["original", "full", "hd", "sd"] as const, "original"), named: false,
      drawn: 0,
    };
    document.addEventListener("visibilitychange", this.hidden);
  }

  close(): void {
    document.removeEventListener("visibilitychange", this.hidden);
    cancelAnimationFrame(this.frame);
    window.clearTimeout(this.rest);
    for (const pane of this.panes) pane?.close();
    this.panes = [];
    for (const photos of this.photos) photos.close();
  }

  // ---- telling the components ---------------------------------------------------------------

  subscribe = (call: () => void): (() => void) => {
    this.listeners.add(call);
    return () => this.listeners.delete(call);
  };

  set(change: Partial<State>): void {
    const before = this.state;
    if (!Object.entries(change).some(([key, value]) => before[key as keyof State] !== value)) return;
    this.state = { ...before, ...change };
    this.paint();
    for (const call of this.listeners) call();
  }

  private redrawing = 0;
  redraw(): void {
    this.redrawing ||= requestAnimationFrame(() => {
      this.redrawing = 0;
      this.set({ drawn: this.state.drawn + 1 });
    });
  }

  attach(index: number, element: HTMLElement): () => void {
    const pane = new Pane(this, index, element);
    this.panes[index] = pane;
    this.paint();
    return () => {
      pane.close();
      this.panes[index] = undefined;
    };
  }

  // ---- time -----------------------------------------------------------------------------------

  setClock(now: number, at: number): void {
    this.clock = { now, at };
  }

  /** The home's time now, by the server's clock. */
  now(): number {
    return this.clock.now + Date.now() - this.clock.at;
  }

  setTimeline(timeline: Timeline): void {
    this.timelines = this.cameras.map((c) => timeline.cameras.find((t) => t.id === c.id) ?? { id: c.id, first: null, recorded: [], ready: [], days: [] });
    this.redraw();
  }

  timeline(cam: number): CameraTimeline | undefined {
    return this.timelines[cam];
  }

  /** What was recorded, the last stretch reaching now: the DVR is still writing it. */
  recorded(cam: number): Span[] {
    const spans = this.timelines[cam]?.recorded ?? [];
    const last = spans.at(-1);
    const now = Math.floor((this.now() - LAG) / 1000);
    return last && now - last[1] < 900 && now > last[1] ? [...spans.slice(0, -1), [last[0], now]] : spans;
  }

  get first(): number {
    const found = this.timelines.map((t) => t.first).filter((n): n is number => n !== null);
    return found.length ? Math.min(...found) * 1000 : this.now() - DAY;
  }

  get last(): number {
    return Math.floor((this.now() - LAG) / 1000) * 1000;
  }

  /** Everything, and a little margin. */
  get all(): number {
    return (this.now() - this.first) * 1.02;
  }

  clamp(ms: number): number {
    return Math.min(this.last, Math.max(this.first, ms));
  }

  // ---- which pictures ---------------------------------------------------------------------------

  visible(): number[] {
    return this.state.two ? this.cameras.map((_, n) => n) : [this.state.cam];
  }

  private eachPane(call: (pane: Pane) => void): void {
    for (const n of this.visible()) if (this.panes[n]) call(this.panes[n]);
  }

  private get focused(): Pane | undefined {
    return this.panes[this.state.cam];
  }

  /** Moving pictures at this speed and quality; the faster speeds are made of photos. */
  private get smooth(): boolean {
    return this.state.live || this.state.quality > 0 || this.state.speed === 1;
  }

  /** The speed there really is: only the photos go faster. */
  get speed(): number {
    return this.state.live || this.state.quality > 0 ? 1 : this.state.speed;
  }

  private paint(): void {
    const { t, moving, live, playing, quality, loading } = this.state;
    const second = Math.floor(t / 1000);
    this.eachPane((pane) => {
      pane.video.hidden = !moving;
      if (moving || live) {
        pane.sharpen(0, "");
        return;
      }
      pane.photo.show(second);
      // At rest in HD or full size: the DVR's own picture. While moving: the photo alone.
      const resting = !playing && !loading && !this.held && quality > 0 && Date.now() - this.loadedAt > 400;
      if (resting) pane.sharpen(second * 1000, quality === 2 ? "full" : "hd");
      else pane.sharpen(0, "");
    });
  }

  /** Paints again a little after the last change, for what waits for rest. */
  private settle(): void {
    this.loadedAt = Date.now();
    window.clearTimeout(this.rest);
    this.rest = window.setTimeout(() => this.paint(), 450);
  }

  focus = (cam: number): boolean => {
    if (this.state.cam === cam) return false;
    localStorage.setItem("camclips:camera", this.cameras[cam].id);
    this.set({ cam, zoom: this.panes[cam]?.zoom.k ?? 1 });
    return true;
  };

  zoomed(pane: Pane): void {
    if (pane.index === this.state.cam) this.set({ zoom: pane.zoom.k });
    this.redraw();
  }

  zoomTo(k: number): void {
    this.focused?.zoom.glide(k);
  }

  zoomStep(steps: number): void {
    const zoom = this.focused?.zoom;
    zoom?.glide(zoom.target * 1.5 ** steps);
  }

  // ---- playing ----------------------------------------------------------------------------------

  private quiet(): void {
    for (const pane of this.panes) pane?.stream.stop();
  }

  /** Stops the pictures, remembering whether they were playing. */
  private halt(): void {
    this.again = this.again || (!this.state.live && this.state.playing);
    this.quiet();
    this.set({ playing: false, loading: false, moving: false, live: false });
  }

  private resume(): void {
    const again = this.again;
    this.again = false;
    this.settle();
    if (again) this.start();
  }

  private start(): void {
    this.set({ playing: true, error: "" });
    if (this.smooth) this.load();
    else this.run();
  }

  private load(): void {
    const { live, t, quality } = this.state;
    this.set({ loading: true, moving: false, error: "" });
    for (const pane of this.panes) if (pane) pane.ready = false;
    const from = live ? null : Math.floor(this.clamp(t) / 1000) * 1000;
    this.eachPane((pane) => void pane.stream.start(from, QUALITIES[quality]));
  }

  ready(pane: Pane): void {
    if (this.state.live && this.state.moving) {
      pane.stream.go(); // it connected again
      return;
    }
    if (!this.state.loading) return;
    pane.ready = true;
    // With both cameras, they start together.
    if (this.visible().some((n) => this.panes[n] && !this.panes[n].ready)) return;
    this.set({ loading: false, moving: true });
    if (this.state.playing) this.eachPane((p) => p.stream.go());
    this.run();
  }

  waiting(pane: Pane, on: boolean): void {
    if (this.state.moving && pane.index === this.state.cam) this.set({ loading: on });
  }

  failed(error: string): void {
    this.quiet();
    this.set({ playing: false, loading: false, moving: false, live: false, error });
  }

  /** A stretch has played out: what follows, past the gap. */
  ended(pane: Pane, ms: number): void {
    if (pane.index !== this.state.cam || !this.state.playing) return;
    const from = Math.floor(ms / 1000) + 1;
    const next = this.recorded(pane.index).find(([, end]) => end > from + 1);
    if (this.state.live || !next) {
      this.failed(this.state.live ? "The live picture stopped. Press Live to see it again." : "");
      return;
    }
    this.set({ t: Math.max(from, next[0]) * 1000 });
    this.quiet();
    this.load();
  }

  toggle = (): void => {
    const { live, playing, moving } = this.state;
    if (live) {
      this.halt();
      this.again = false;
      this.set({ t: this.last });
      this.settle();
    } else if (playing) {
      if (moving) this.eachPane((pane) => pane.stream.pause());
      else this.quiet();
      this.set({ playing: false, loading: false });
      this.settle();
    } else if (moving && this.visible().every((n) => this.panes[n]?.stream.here)) {
      this.set({ playing: true });
      this.eachPane((pane) => pane.stream.go());
      this.run();
    } else {
      if (this.state.t >= this.last - 1000) this.set({ t: this.last - 10_000 });
      this.start();
    }
  };

  goLive = (): void => {
    if (this.state.live) return;
    this.halt();
    this.again = false;
    this.set({ live: true, playing: true, t: this.now() });
    this.load();
  };

  /** To a moment, playing on if it was playing. */
  jump(ms: number): void {
    const to = this.clamp(ms);
    if (this.state.moving && !this.state.live) {
      const here = this.visible().map((n) => this.panes[n]?.stream.jump(to));
      if (here.every(Boolean)) {
        this.set({ t: to });
        return;
      }
    }
    this.halt();
    this.set({ t: to });
    this.resume();
  }

  /** The finger is on the timeline: only photos, until it leaves. */
  hold(): void {
    this.held = true;
    this.halt();
  }

  drag(ms: number): void {
    this.set({ t: this.clamp(ms) });
  }

  release(): void {
    if (!this.held) return;
    this.held = false;
    this.resume();
  }

  setQuality(quality: number): void {
    if (quality === this.state.quality) return;
    localStorage.setItem("camclips:quality", QUALITIES[quality]);
    const { live } = this.state;
    this.halt();
    this.set({ quality });
    if (live) this.goLive();
    else this.resume();
  }

  setSpeed(speed: number): void {
    if (speed === this.state.speed) return;
    this.halt();
    this.set({ speed });
    this.resume();
  }

  /** One camera, or both (2). */
  show(cam: number): void {
    const two = cam === 2;
    if (two === this.state.two && (two || cam === this.state.cam)) return;
    const { live } = this.state;
    this.halt();
    for (const pane of this.panes) {
      pane?.zoom.halt();
      pane?.zoom.at(1, 0, 0);
    }
    if (!two) this.focus(cam);
    this.set({ two });
    // The panes have changed size: the pictures come once they are in place.
    requestAnimationFrame(() => (live ? this.goLive() : this.resume()));
  }

  private hidden = (): void => {
    // A hidden page plays to nobody, and would go on using data.
    const { live, playing } = this.state;
    if (document.visibilityState === "hidden") {
      if (!playing) return;
      this.wake = live ? "live" : "play";
      this.halt();
      this.again = false;
    } else if (this.wake) {
      const { wake } = this;
      this.wake = null;
      if (wake === "live") this.goLive();
      else this.start();
    }
  };
  private wake: "live" | "play" | null = null;

  /** Moves the time on while something plays. */
  private run(): void {
    cancelAnimationFrame(this.frame);
    this.before = performance.now();
    let checked = 0;
    const tick = (now: number) => {
      const passed = Math.min(500, now - this.before);
      this.before = now;
      const { playing, moving, live, t } = this.state;
      if (!playing) return;
      if (moving) {
        const shown = this.focused?.stream.shown();
        if (shown) {
          this.set({ t: shown });
          // Live, each keeps up with its own camera.
          if (this.state.two && !live && now - checked > 1000) {
            checked = now;
            this.eachPane((pane) => pane !== this.focused && pane.stream.follow(shown));
          }
        } else if (live) this.set({ t: this.now() });
      } else if (!this.smooth) {
        let to = t + passed * this.speed;
        const second = to / 1000;
        // Where nothing was recorded there is nothing to look at.
        const spans = this.recorded(this.state.cam);
        const next = spans.find(([, end]) => end > second);
        if (next && next[0] > second) to = next[0] * 1000;
        if (!next || to >= this.last) {
          this.set({ t: this.last, playing: false });
          return;
        }
        this.set({ t: to });
      } else return;
      this.frame = requestAnimationFrame(tick);
    };
    this.frame = requestAnimationFrame(tick);
  }

  // ---- how much time the timeline shows --------------------------------------------------------

  setSpan(ms: number): void {
    this.spanAim = 0;
    this.set({ span: Math.min(this.all, Math.max(30_000, ms)) });
  }

  glideSpan(ms: number, calm: boolean): void {
    const aim = Math.min(this.all, Math.max(30_000, ms));
    if (calm) return this.setSpan(aim);
    const running = this.spanAim > 0;
    this.spanAim = aim;
    if (running) return;
    const frame = () => {
      if (!this.spanAim) return;
      const d = Math.log(this.spanAim / this.state.span);
      if (Math.abs(d) < 0.003) {
        this.set({ span: this.spanAim });
        this.spanAim = 0;
        return;
      }
      this.set({ span: this.state.span * Math.exp(d * 0.22) });
      requestAnimationFrame(frame);
    };
    requestAnimationFrame(frame);
  }

  scaleSpan(by: number, calm: boolean): void {
    this.glideSpan((this.spanAim || this.state.span) * by, calm);
  }

  // ---- the parts to save -------------------------------------------------------------------------

  private made = 0;

  addPart(): void {
    const { cam, two, parts, t, span, full } = this.state;
    const a = Math.min(Math.floor(t / 1000) * 1000, this.last - 30_000);
    const part: Part = { id: this.made++, cam: two ? 2 : cam, a, b: Math.min(this.last, a + 30_000), error: "" };
    this.set({ parts: [...parts, part], part: parts.length, saving: true });
    if (full) this.setFull(false);
    if (span > 3600_000) this.setSpan(600_000);
  }

  removePart(index: number): void {
    const parts = this.state.parts.filter((_, n) => n !== index);
    this.set({ parts, part: parts.length - 1, saving: parts.length > 0 });
  }

  changePart(index: number, change: Partial<Part>): void {
    this.set({ parts: this.state.parts.map((p, n) => (n === index ? { ...p, ...change } : p)) });
  }

  /** Moves an end of a part (ms), or sets its length; what can't be is said on the part. */
  setEdge(index: number, edge: Edge, value: number): void {
    const part = this.state.parts[index];
    if (!part) return;
    let { a, b } = part;
    if (edge === "a") {
      const length = b - a;
      a = Math.max(this.first, Math.min(value, this.last - 1000));
      // Past its end, or too far before it: the part moves instead of stretching.
      if (b <= a || b - a > MAX_PART) b = Math.min(this.last, a + length);
    } else {
      b = edge === "n" ? a + value : value;
      b = Math.min(this.last, a + MAX_PART, Math.max(a + 1000, b));
    }
    this.changePart(index, { a, b, error: "" });
  }

  movePart(index: number, a: number): void {
    const part = this.state.parts[index];
    const length = part.b - part.a;
    const to = Math.max(this.first, Math.min(a, this.last - length));
    this.changePart(index, { a: to, b: to + length, error: "" });
  }

  /** Shows a moment without moving the needle: the edge of a part being dragged. */
  peek(ms: number | null): void {
    this.eachPane((pane) => pane.photo.show(Math.floor((ms ?? this.state.t) / 1000)));
  }

  /** The videos the parts make: one for each part and camera, or one a camera when joined. */
  videos(): { cam: number; parts: Part[]; length: number }[] {
    const { parts, join } = this.state;
    return this.cameras.flatMap((_, cam) => {
      const mine = parts.filter((p) => p.cam === cam || p.cam === 2);
      const groups = join && mine.length > 1 ? [mine] : mine.map((p) => [p]);
      return groups.map((group) => ({ cam, parts: group, length: group.reduce((sum, p) => sum + p.b - p.a, 0) }));
    });
  }

  // ---- full screen -----------------------------------------------------------------------------

  setFull(full: boolean): void {
    if (full === this.state.full) return;
    this.set({ full });
    // An iPhone has no full screen for a page: there it only fills the window.
    if (full) void document.documentElement.requestFullscreen?.().catch(() => undefined);
    else if (document.fullscreenElement) void document.exitFullscreen();
  }
}

/** A piece of the view's state; the component renders when that piece changes. */
export function useView<T extends string | number | boolean | object | undefined>(view: View, pick: (state: State) => T): T {
  return useSyncExternalStore(view.subscribe, () => pick(view.state));
}
