/**
 * A camera now, as close to now as the network lets it: one MP4 without end
 * (player.py, live), given to the video element piece by piece. It stays a
 * little behind the newest picture, so a hiccup of the network isn't seen;
 * more behind after each hiccup, and closer again when they stop.
 *
 * When the pictures stop coming it connects again by itself.
 */
import { errorText, type Quality, urls } from "./api";
import { countLive } from "./usage";

type Source = typeof MediaSource;
/** iPhones have only the "managed" one, since iOS 17.1. */
const Media = (window.MediaSource ?? (window as { ManagedMediaSource?: Source }).ManagedMediaSource) as Source | undefined;

/** Seconds behind the newest picture: at first, at best, at most. In between, as much as the pictures' arrival varies. */
const BEHIND = 0.4;
const CLOSEST = 0.2;
const FURTHEST = 2;
/** How much of the past the arrivals are judged by (ms), and what part of them must be in time. */
const JUDGED = 20_000;
const IN_TIME = 0.97;
/** Further behind than this over the aim, it jumps; under it, it plays a little faster. */
const JUMP = 1.5;
/** Less than this left: it stops until there is enough again, once, rather than stutter. */
const EMPTY = 0.08;
/** A stop this long is said (ms). */
const SAID = 700;
/** No data for this long: the connection is dead (ms). */
const SILENT = 5000;
/** Between two tries (ms). After the last, it says so. */
const TRIES = [300, 1000, 2000, 4000, 8000, 8000];
/** From the camera's lens to the newest picture here (ms), besides `behind`. */
const ON_THE_WAY = 250;

type Calls = { ready: () => void; waiting: (on: boolean) => void; failed: (message: string) => void };

/** "avc1.640028", from the avcC box of the stream's own header. */
function codecOf(bytes: Uint8Array): string | null {
  for (let n = 0; n + 8 < bytes.length; n++) {
    if (bytes[n] === 0x61 && bytes[n + 1] === 0x76 && bytes[n + 2] === 0x63 && bytes[n + 3] === 0x43) {
      return `avc1.${Array.from(bytes.subarray(n + 5, n + 8), (b) => b.toString(16).padStart(2, "0")).join("")}`;
    }
  }
  return null;
}

const pause = (ms: number) => new Promise((done) => window.setTimeout(done, ms));

export class LiveFeed {
  static readonly works = Media !== undefined;
  private stopped = false;
  private abort = new AbortController();
  private url = "";
  private behind = BEHIND;
  /** When each piece came (ms), and how late against its own time (s, from an unknown zero). */
  private arrivals: [number, number][] = [];
  private judged = 0;
  /** Since when it waits for enough pictures; null while it plays. */
  private filling: number | null = performance.now();
  /** Whether this connection's first picture was announced. */
  private shown = false;
  private readonly timer: number;

  constructor(private video: HTMLVideoElement, private camera: string, private viewer: string, private quality: Quality,
              private calls: Calls) {
    this.timer = window.setInterval(this.keepUp, 100);
    void this.run();
  }

  stop(): void {
    this.stopped = true;
    this.abort.abort();
    window.clearInterval(this.timer);
    this.video.playbackRate = 1;
    URL.revokeObjectURL(this.url);
  }

  /** How long ago what is on the screen happened (ms). */
  get late(): number {
    return Math.max(0, this.newest() - this.video.currentTime) * 1000 + ON_THE_WAY;
  }

  private newest(): number {
    const { buffered } = this.video;
    return buffered.length ? buffered.end(buffered.length - 1) : 0;
  }

  /** Once a second: more reserve at once when the network needs it, less little by little. */
  private judge(): void {
    const now = performance.now();
    if (now - this.judged < 1000) return;
    this.judged = now;
    this.arrivals = this.arrivals.filter(([at]) => now - at < JUDGED);
    if (this.arrivals.length < 20) return;
    const late = this.arrivals.map(([, by]) => by).sort((a, b) => a - b);
    const need = Math.min(FURTHEST, Math.max(CLOSEST, 0.12 + late[Math.floor(late.length * IN_TIME)] - late[0]));
    this.behind = need > this.behind ? need : Math.max(need, this.behind - 0.03);
  }

  private keepUp = (): void => {
    const { video } = this;
    const { buffered } = video;
    if (!buffered.length) return;
    this.judge();
    const start = buffered.start(buffered.length - 1);
    if (video.currentTime < start) video.currentTime = start;
    const late = this.newest() - video.currentTime;
    if (this.filling === null && late < EMPTY) {
      this.filling = performance.now();
      this.behind = Math.min(FURTHEST, this.behind + 0.2);
      video.playbackRate = 0;
    }
    if (this.filling !== null) {
      if (late < this.behind) {
        if (this.shown && performance.now() - this.filling > SAID) this.calls.waiting(true);
        return;
      }
      this.filling = null;
      this.calls.waiting(false);
      if (!this.shown) {
        this.shown = true;
        this.calls.ready();
      }
    }
    if (late > this.behind + JUMP) {
      video.currentTime = Math.max(start, this.newest() - this.behind);
      video.playbackRate = 1;
    } else {
      const over = late - this.behind;
      const rate = over > 0.5 ? 1.15 : over > 0.12 ? 1.06 : over < -0.12 ? 0.95 : 1;
      if (video.playbackRate !== rate) video.playbackRate = rate;
    }
  };

  private async run(): Promise<void> {
    let failures = 0;
    while (!this.stopped) {
      const began = performance.now();
      let message = "";
      try {
        await this.connect();
      } catch (error) {
        message = errorText(error, "");
      }
      if (this.stopped) return;
      if (performance.now() - began > 15_000) failures = 0;
      if (failures === TRIES.length) {
        this.calls.failed(message && !/abort|network|fetch/i.test(message) ? message : "The live picture stopped. Press Live to see it again.");
        return;
      }
      // The last picture stays on the screen meanwhile.
      this.calls.waiting(true);
      await pause(TRIES[failures++]);
    }
  }

  /** One connection, until it ends. */
  private async connect(): Promise<void> {
    const abort = (this.abort = new AbortController());
    let silence = window.setTimeout(() => abort.abort(), SILENT * 3);
    try {
      const response = await fetch(urls.live(this.camera, this.viewer, this.quality), { signal: abort.signal });
      if (!response.ok || !response.body) {
        const said = (await response.json().catch(() => null)) as { detail?: string } | null;
        throw new Error(said?.detail ?? "");
      }
      const reader = response.body.getReader();
      let head = new Uint8Array();
      let buffer: SourceBuffer | null = null;
      for (;;) {
        const { done, value } = await reader.read();
        if (done || this.stopped) return;
        countLive(value.length);
        window.clearTimeout(silence);
        silence = window.setTimeout(() => abort.abort(), SILENT);
        let bytes: Uint8Array = value;
        if (!buffer) {
          const joined: Uint8Array<ArrayBuffer> = new Uint8Array(head.length + value.length);
          joined.set(head);
          joined.set(value, head.length);
          head = joined;
          const codec = codecOf(head);
          if (!codec) continue;
          buffer = await this.open(codec);
          bytes = head;
        }
        await this.append(buffer, bytes);
      }
    } finally {
      window.clearTimeout(silence);
      abort.abort();
    }
  }

  private async open(codec: string): Promise<SourceBuffer> {
    const { video } = this;
    const media = new Media!();
    const opened = new Promise((done) => media.addEventListener("sourceopen", done, { once: true }));
    URL.revokeObjectURL(this.url);
    this.url = URL.createObjectURL(media);
    video.disableRemotePlayback = true;
    video.src = this.url;
    this.filling = performance.now();
    this.shown = false;
    this.arrivals = [];
    await opened;
    return media.addSourceBuffer(`video/mp4; codecs="${codec}"`);
  }

  private async append(buffer: SourceBuffer, bytes: Uint8Array): Promise<void> {
    const settled = () => new Promise((done) => buffer.addEventListener("updateend", done, { once: true }));
    const added = settled();
    buffer.appendBuffer(bytes as Uint8Array<ArrayBuffer>);
    await added;
    const now = performance.now();
    this.arrivals.push([now, now / 1000 - this.newest()]);
    // Far back: what is removed goes up to the next key picture, which come every ten seconds.
    const old = this.video.currentTime - 25;
    if (buffer.buffered.length && old - buffer.buffered.start(0) > 10) {
      const removed = settled();
      buffer.remove(0, old);
      await removed;
    }
  }
}
