/**
 * The photos of one camera, one for every second recorded (the server's
 * pictures.py): packed ten minutes to a small video, photo n of a part being
 * at (n + 0.5) / 8 s of it. A moment whose photos aren't made yet is asked of
 * the DVR, about two seconds each. Moments are seconds of the wall clock
 * (lib/time.ts, in ms, over 1000).
 */
import { api, type PhotoPart, urls } from "./api";
import { fromMs } from "./time";

export const DAY_S = 86400;
/** A day whose photos are still being made is asked again after this. */
const STALE = 30_000;
/** Seconds of the timeline's own pictures: one a minute in a part's strip. */
const EVERY = 60;
const TILE = { w: 192, h: 108 };

type Day = { parts: PhotoPart[]; at: number; whole: boolean };
export type Tile = { img: CanvasImageSource; x: number; y: number; w: number; h: number };

/** The oldest entries go first; `drop` cleans up after one. */
class Lru<V> {
  private held = new Map<string, V>();
  constructor(private most: number, private drop: (value: V) => void = () => undefined) {}
  get(key: string): V | undefined {
    const value = this.held.get(key);
    if (value !== undefined) {
      this.held.delete(key);
      this.held.set(key, value);
    }
    return value;
  }
  set(key: string, value: V): void {
    this.held.set(key, value);
    while (this.held.size > this.most) {
      const [first, old] = this.held.entries().next().value as [string, V];
      this.held.delete(first);
      this.drop(old);
    }
  }
  clear(): void {
    for (const value of this.held.values()) this.drop(value);
    this.held.clear();
  }
}

/** One part, loaded whole, ready to jump to any of its photos. */
class Reel {
  readonly video = document.createElement("video");
  private loader = new AbortController();
  private url = "";
  ready = false;
  readonly loaded: Promise<boolean>;

  constructor(camera: string, readonly part: PhotoPart) {
    const { video } = this;
    video.muted = true;
    video.playsInline = true;
    video.preload = "auto";
    this.loaded = (async () => {
      const response = await fetch(urls.part(camera, part.name), { signal: this.loader.signal });
      if (!response.ok) return false;
      this.url = URL.createObjectURL(await response.blob());
      await new Promise<void>((done, fail) => {
        video.addEventListener("loadeddata", () => done(), { once: true });
        video.addEventListener("error", () => fail(new Error("unreadable photos")), { once: true });
        // An iPhone decodes nothing until something plays: a muted play, stopped at once, is allowed.
        video.addEventListener("loadedmetadata", () => void video.play().then(() => video.pause(), () => undefined), { once: true });
        video.src = this.url;
      });
      video.pause();
      this.ready = true;
      return true;
    })().catch(() => false);
  }

  /** To the photo of a second; true once it is there. */
  seek(second: number): Promise<boolean> {
    return new Promise((done) => {
      const { video } = this;
      const end = (ok: boolean) => {
        window.clearTimeout(timer);
        video.removeEventListener("seeked", seeked);
        done(ok);
      };
      const seeked = () => end(true);
      const timer = window.setTimeout(() => end(false), 3000);
      video.addEventListener("seeked", seeked);
      video.currentTime = (second - this.part.start + 0.5) / 8;
    });
  }

  close(): void {
    this.loader.abort();
    this.video.removeAttribute("src");
    this.video.load();
    if (this.url) URL.revokeObjectURL(this.url);
  }
}

export class Photos {
  private days = new Map<number, Day>();
  private asking = new Map<number, Promise<void>>();
  private reels = new Lru<Reel>(4, (reel) => reel.close());
  private strips = new Lru<HTMLImageElement>(500);
  private thumbs = new Lru<HTMLCanvasElement>(500);
  // What the timeline wants a finer picture of, and whether one is being made.
  private queue: number[] = [];
  private making = false;
  private closed = false;
  /** The day on the screen: the server makes its photos first. */
  private open = -1;

  constructor(readonly camera: string, private changed: () => void) {}

  close(): void {
    this.closed = true;
    this.reels.clear();
  }

  private load(day: number, open: boolean): Promise<void> {
    const running = this.asking.get(day);
    if (running) return running;
    const date = fromMs(day * DAY_S * 1000).slice(0, 10);
    const ask = api.parts(this.camera, date, open).then(
      (parts) => {
        const seconds = parts.reduce((sum, p) => sum + p.length, 0);
        this.days.set(day, { parts, at: Date.now(), whole: seconds >= DAY_S - 60 });
        this.changed();
      },
      () => void this.days.set(day, { parts: this.days.get(day)?.parts ?? [], at: Date.now(), whole: false }),
    ).finally(() => this.asking.delete(day));
    this.asking.set(day, ask);
    return ask;
  }

  /** The part that shows a second; null: none; undefined: not known yet. */
  find(second: number, open = false): PhotoPart | null | undefined {
    const day = Math.floor(second / DAY_S);
    const known = this.days.get(day);
    if (open && this.open !== day) {
      this.open = day;
      void this.load(day, true);
    } else if (!known || (!known.whole && Date.now() - known.at > STALE)) {
      void this.load(day, open);
    }
    if (!known) return undefined;
    const { parts } = known;
    let low = 0;
    let high = parts.length;
    while (low < high) {
      const mid = (low + high) >> 1;
      if (parts[mid].start <= second) low = mid + 1;
      else high = mid;
    }
    // Two of the DVR's files can leave a second or two between them: the photo before is theirs.
    for (let n = low - 1; n >= Math.max(0, low - 3); n--) {
      if (second < parts[n].start + parts[n].length + 3) return parts[n];
    }
    return null;
  }

  known(second: number): Promise<void> {
    return this.load(Math.floor(second / DAY_S), true);
  }

  /** A part's photos, loaded; false when they can't be. */
  reel(part: PhotoPart): Reel {
    const kept = this.reels.get(part.name);
    if (kept) return kept;
    const reel = new Reel(this.camera, part);
    this.reels.set(part.name, reel);
    return reel;
  }

  /** A little picture near a second, at once if it is here; asks for it otherwise. */
  tile(second: number, step: number): Tile | null {
    const fine = this.thumbs.get(String(second));
    if (fine) return { img: fine, x: 0, y: 0, w: TILE.w, h: TILE.h };
    const part = this.find(second);
    if (part === undefined) return null;
    // Between two minutes the strip has nothing: one is made, from the photos or by the DVR.
    if (part === null || step < EVERY * 1000) this.want(second);
    if (!part) return null;
    let strip = this.strips.get(part.name);
    if (!strip) {
      strip = new Image();
      strip.onload = this.changed;
      strip.src = urls.strip(this.camera, part.name);
      this.strips.set(part.name, strip);
    }
    if (!strip.complete || !strip.naturalWidth) return null;
    const index = Math.min(Math.floor((second - part.start) / EVERY), Math.floor((part.length - 1) / EVERY));
    return { img: strip, x: Math.max(0, index) * TILE.w, y: 0, w: TILE.w, h: TILE.h };
  }

  private want(second: number): void {
    if (!this.queue.includes(second)) this.queue.push(second);
    // Moved on: what was wanted first is off the screen by now.
    if (this.queue.length > 24) this.queue.splice(0, this.queue.length - 24);
    if (!this.making) void this.make();
  }

  private async make(): Promise<void> {
    this.making = true;
    try {
      for (let second = this.queue.pop(); second !== undefined && !this.closed; second = this.queue.pop()) {
        const canvas = document.createElement("canvas");
        canvas.width = TILE.w;
        canvas.height = TILE.h;
        const part = this.find(second);
        if (part === undefined) continue;
        let source: CanvasImageSource | null = null;
        if (part) {
          // Its own reel: the one on the screen must not be moved.
          const reel = this.side(part);
          if ((await reel.loaded) && (await reel.seek(second))) source = reel.video;
        } else {
          await new Promise((done) => window.setTimeout(done, 250));
          if (this.queue.length > 23) continue; // still moving
          source = await picture(urls.frame(this.camera, fromMs(second * 1000)));
        }
        if (source) canvas.getContext("2d")?.drawImage(source, 0, 0, TILE.w, TILE.h);
        // A moment without a picture is kept too, empty: asking again would not help.
        this.thumbs.set(String(second), canvas);
        this.changed();
      }
    } finally {
      this.making = false;
    }
  }

  private sideReel: Reel | null = null;
  private side(part: PhotoPart): Reel {
    if (this.sideReel?.part.name !== part.name) {
      this.sideReel?.close();
      this.sideReel = new Reel(this.camera, part);
    }
    return this.sideReel;
  }
}

/** An image, loaded; null when it can't be. */
export function picture(url: string, signal?: AbortSignal): Promise<ImageBitmap | null> {
  return fetch(url, { signal }).then(
    async (response) => (response.ok ? await createImageBitmap(await response.blob()) : null),
  ).catch(() => null);
}

/**
 * Shows a camera's photo of a second on a canvas, whichever way it comes. Only
 * the last second asked for matters: what came in between is skipped, so a fast
 * finger never waits.
 */
export class PhotoScreen {
  private want = -1;
  private got = -1;
  private busy = false;
  private asked: AbortController | null = null;
  private later = 0;

  constructor(private canvas: HTMLCanvasElement, private photos: Photos, private waiting: (on: boolean) => void) {}

  close(): void {
    this.want = -1;
    this.asked?.abort();
    window.clearTimeout(this.later);
  }

  show(second: number): void {
    if (second === this.want) return;
    this.want = second;
    void this.pump();
  }

  private draw(source: CanvasImageSource, tile?: Tile): void {
    const { canvas } = this;
    const context = canvas.getContext("2d");
    if (!context) return;
    if (tile) context.drawImage(source, tile.x, tile.y, tile.w, tile.h, 0, 0, canvas.width, canvas.height);
    else context.drawImage(source, 0, 0, canvas.width, canvas.height);
  }

  private async pump(): Promise<void> {
    if (this.busy) return;
    this.busy = true;
    try {
      while (this.want >= 0 && this.want !== this.got) {
        const second = this.want;
        const part = this.photos.find(second, true);
        if (part === undefined) {
          await this.photos.known(second);
          if (this.photos.find(second) === undefined) return;
          continue;
        }
        this.asked?.abort();
        window.clearTimeout(this.later);
        if (!part) {
          this.fromDvr(second);
          this.got = second;
          continue;
        }
        const reel = this.photos.reel(part);
        if (!reel.ready) {
          // The minute's little picture, enlarged, while the part loads.
          const tile = this.photos.tile(second, 60_000);
          if (tile) this.draw(tile.img, tile);
          this.waiting(true);
          const ok = await reel.loaded;
          this.waiting(false);
          if (!ok) {
            this.fromDvr(second);
            this.got = second;
            continue;
          }
          if (this.want !== second && this.photos.find(this.want) !== part) continue;
        }
        const now = this.want;
        if (this.photos.find(now) !== part) continue;
        if (await reel.seek(Math.min(now, part.start + part.length - 1))) this.draw(reel.video);
        this.got = now;
      }
    } finally {
      this.busy = false;
    }
  }

  /** Asked of the DVR once the finger rests: it has one arm for everybody. */
  private fromDvr(second: number): void {
    const asked = new AbortController();
    this.asked = asked;
    this.waiting(true);
    this.later = window.setTimeout(() => {
      void picture(urls.frame(this.photos.camera, fromMs(second * 1000)), asked.signal).then((image) => {
        if (asked.signal.aborted) return;
        this.waiting(false);
        const canvas = this.canvas.getContext("2d");
        if (image) this.draw(image);
        else canvas?.clearRect(0, 0, this.canvas.width, this.canvas.height);
      });
    }, 180);
  }
}
