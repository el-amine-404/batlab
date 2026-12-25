/**
 * One camera's moving picture. Live: live.ts. From a past moment (and live
 * where the browser can't do better): HLS from the
 * server (player.py). The playlist dates what it shows, so `shown()` is the
 * real moment on the screen. Moments are wall times in ms (lib/time.ts).
 */
import type Hls from "hls.js";

import { api, errorText, type Quality } from "./api";
import { LiveFeed } from "./live";
import { fromMs } from "./time";

/** This page's own id: the server plays one thing for each. (Not randomUUID: it needs HTTPS.) */
const PAGE = Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, "0")).join("");
/** Paused this long, the server stops sending; playing again asks for the same moment. */
const LET_GO = 30_000;

type Calls = {
  /** The time now, as the server has it. */
  now: () => number;
  /** Its first picture is there; it waits for go(). */
  ready: () => void;
  waiting: (on: boolean) => void;
  /** What was asked for has played to its end (a gap, or an hour). */
  ended: (ms: number) => void;
  failed: (message: string) => void;
};

export class Stream {
  private hls: Hls | null = null;
  private feed: LiveFeed | null = null;
  private turn = 0;
  private open = false;
  private wanted = false;
  private letGo = 0;
  private last = 0;
  private readonly viewer: string;
  private readonly off: (() => void)[] = [];

  constructor(readonly video: HTMLVideoElement, private camera: string, private calls: Calls) {
    this.viewer = `${PAGE}-${camera}`;
    const on = (name: string, call: () => void) => {
      video.addEventListener(name, call);
      this.off.push(() => video.removeEventListener(name, call));
    };
    on("waiting", () => this.open && !video.paused && calls.waiting(true));
    on("playing", () => {
      window.clearTimeout(this.letGo);
      if (!this.feed) calls.waiting(false);
    });
    on("ended", () => this.open && calls.ended(this.last));
    const gone = () => this.leave();
    window.addEventListener("pagehide", gone);
    this.off.push(() => window.removeEventListener("pagehide", gone));
  }

  close(): void {
    this.stop();
    for (const off of this.off) off();
  }

  private leave(): void {
    if (this.open) void api.leave(this.viewer).catch(() => undefined);
    this.open = false;
  }

  private drop(): void {
    window.clearTimeout(this.letGo);
    this.feed?.stop();
    this.feed = null;
    this.hls?.destroy();
    this.hls = null;
    if (this.video.hasAttribute("src")) {
      this.video.removeAttribute("src");
      this.video.load();
    }
  }

  stop(): void {
    this.turn += 1;
    this.wanted = false;
    this.leave();
    this.drop();
  }

  /** From a moment, or live (null). `ready` is called with the first picture. */
  async start(ms: number | null, quality: Quality): Promise<void> {
    const mine = ++this.turn;
    this.open = false;
    this.wanted = true;
    this.drop();
    this.last = ms ?? 0;
    const { video } = this;
    const fail = (message: string) => {
      if (mine !== this.turn) return;
      this.stop();
      this.calls.failed(message);
    };
    if (ms === null && LiveFeed.works) {
      this.feed = new LiveFeed(video, this.camera, `${this.viewer}-live`, quality, {
        ready: () => mine === this.turn && this.calls.ready(),
        waiting: (on) => mine === this.turn && this.calls.waiting(on),
        failed: fail,
      });
      return;
    }
    try {
      const [session, { default: Player }] = await Promise.all([
        api.play(this.viewer, this.camera, ms === null ? null : fromMs(ms), quality),
        import("hls.js/light"),
      ]);
      if (mine !== this.turn) {
        // Stopped while it was starting; a newer start has already replaced it on the server.
        if (!this.wanted) void api.leave(this.viewer).catch(() => undefined);
        return;
      }
      this.open = true;
      const ready = () => mine === this.turn && this.calls.ready();
      if (Player.isSupported()) {
        // No worker: the page's policy refuses blob: scripts, and fMP4 needs none.
        const player = new Player({
          enableWorker: false, backBufferLength: 120, ...(ms === null ? { liveSyncDurationCount: 2 } : { startPosition: 0 }),
        });
        this.hls = player;
        player.on(Player.Events.ERROR, (_event, data) => {
          if (data.fatal) fail("The picture stopped coming. Press play to go on.");
        });
        video.addEventListener("canplay", ready, { once: true });
        player.loadSource(session.url);
        player.attachMedia(video);
      } else {
        // An older iPhone plays HLS itself, and loads nothing before play.
        video.src = session.url;
        ready();
      }
    } catch (error) {
      fail(errorText(error, "Couldn't play that moment."));
    }
  }

  /** The moment on the screen; null when there is none. */
  shown(): number | null {
    const { video, hls, feed } = this;
    if (feed) return video.readyState >= 2 ? (this.last = this.calls.now() - feed.late) : null;
    if (!hls && !video.hasAttribute("src")) return null;
    const date = hls ? hls.playingDate : (video as HTMLVideoElement & { getStartDate?: () => Date }).getStartDate?.();
    if (!date || Number.isNaN(date.getTime())) return null;
    const ms = hls ? date.getTime() : date.getTime() + video.currentTime * 1000;
    this.last = ms;
    return ms;
  }

  go(): void {
    void this.video.play().catch(() => undefined);
  }

  /** Whether playing can go on from here: not once the server was let go. */
  get here(): boolean {
    return this.open;
  }

  pause(): void {
    this.video.pause();
    window.clearTimeout(this.letGo);
    this.letGo = window.setTimeout(() => {
      // The picture stays on the screen; only what feeds it stops.
      this.hls?.stopLoad();
      this.leave();
    }, LET_GO);
  }

  /** To a moment already loaded; false when it isn't. */
  jump(ms: number): boolean {
    const now = this.open ? this.shown() : null;
    if (now === null) return false;
    const { video } = this;
    const to = video.currentTime + (ms - now) / 1000;
    for (let n = 0; n < video.buffered.length; n++) {
      if (to >= video.buffered.start(n) && to < video.buffered.end(n) - 0.5) {
        video.currentTime = to;
        return true;
      }
    }
    return false;
  }

  /** Keeps step with the other camera, which shows `ms`: a little faster or slower, or a jump. */
  follow(ms: number): void {
    const now = this.shown();
    if (now === null || this.video.paused) return;
    const late = ms - now;
    if (Math.abs(late) > 3000) this.jump(ms);
    this.video.playbackRate = Math.abs(late) > 150 && Math.abs(late) <= 3000 ? (late > 0 ? 1.12 : 0.88) : 1;
  }
}
