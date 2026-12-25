import "@videojs/react/video/skin.css";

import { useQuery } from "@tanstack/react-query";
import { type TextCueInit, useCreateTextTrack, useMedia } from "@videojs/react";
import { usePlayer, Video, VideoPlayer, VideoSkin } from "@videojs/react/video";
import { Loader2 } from "lucide-react";
import { type CSSProperties, useEffect, useMemo, useRef, useState } from "react";

import { api, type Moments } from "@/lib/api";
import { type Playback, playback } from "@/lib/playback";

/** What to play: the same address with another turn is asked for again; at: the second it goes on from. */
export type Source = { url: string; turn: number; at: number };
export type Why = "stalled" | "refused";

/** Nothing moved for this long: another way is tried (sooner once one has failed). Said on the video after SAY. */
const STUCK = 10, AGAIN = 7, SAY = 3;
/** Played this long without a hitch: what went wrong before is forgotten. */
const FINE = 20;

/**
 * Watches the video that plays, second by second: says why it waits, and
 * calls onTrouble when it is refused, or when nothing moves any more,
 * whatever the reason. A slow line that still brings something isn't that.
 */
function Watch({ source, onTrouble, onFine }: { source: Source; onTrouble: (why: Why, at: number) => void; onFine: () => void }) {
  const media = useMedia() as HTMLVideoElement | null;
  const store = usePlayer();
  const [note, setNote] = useState<string | null>(null);
  const told = useRef({ onTrouble, onFine });
  told.current = { onTrouble, onFine };

  useEffect(() => {
    if (!media) return;
    let wanted = true, still = 0, good = 0, asked = false;
    let time = source.at, end = 0;
    let target = source.at;
    const trouble = (why: Why) => {
      if (asked) return;
      asked = true;
      setNote("Trying another way…");
      told.current.onTrouble(why, media.currentTime || target);
    };
    const go = () => {
      if (target > 0 && Math.abs(media.currentTime - target) > 1) media.currentTime = target;
      // Not allowed to start by itself (a phone, minutes after the tap): the play button waits.
      media.play().catch((error: Error) => { if (error.name === "NotAllowedError") wanted = false; });
    };
    const events: [string, () => void][] = [
      ["play", () => { wanted = true; }],
      ["pause", () => { wanted = media.ended; }],
      ["error", () => {
        if (!media.error || media.error.code === MediaError.MEDIA_ERR_ABORTED) return;
        // Its own message stays away: another way is on its way.
        store.dismissError();
        // Offline, any answer is an error; it is asked again when the line is back.
        if (navigator.onLine) trouble("refused");
      }],
      ["loadedmetadata", go],
    ];
    events.forEach(([name, run]) => media.addEventListener(name, run));
    const online = () => {
      if (!wanted || media.readyState > 2) return;
      target = media.currentTime || target;
      media.load();
    };
    window.addEventListener("online", online);
    if (source.turn > 0) media.load();
    else if (media.readyState > 0) go();

    const timer = window.setInterval(() => {
      if (asked) return;
      if (!wanted || media.ended) {
        still = 0;
        setNote(null);
        return;
      }
      // Refused before anyone listened (a fast "no").
      if (media.error && navigator.onLine) {
        store.dismissError();
        trouble("refused");
        return;
      }
      const buffered = media.buffered.length ? media.buffered.end(media.buffered.length - 1) : 0;
      const moved = Math.abs(media.currentTime - time) > 0.05;
      const fed = media.readyState < 3 && Math.abs(buffered - end) > 0.05;
      time = media.currentTime;
      end = buffered;
      if (moved) {
        still = 0;
        good += 1;
        if (good === FINE) told.current.onFine();
        setNote(null);
        return;
      }
      good = 0;
      if (!navigator.onLine) {
        still = 0;
        setNote("No connection. It goes on when it's back.");
        return;
      }
      still = fed ? Math.min(still + 1, SAY) : still + 1;
      if (still >= SAY) setNote(fed ? "Slow connection…" : "Waiting for the video…");
      if (still >= (source.turn ? AGAIN : STUCK)) trouble("stalled");
    }, 1000);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("online", online);
      events.forEach(([name, run]) => media.removeEventListener(name, run));
    };
  }, [media, source, store]);

  return note && (
    <div role="status" className="pointer-events-none absolute inset-x-0 top-3 z-10 flex justify-center px-3">
      <span className="flex items-center gap-2 rounded-full bg-black/75 px-3 py-1.5 text-xs font-medium text-white">
        <Loader2 className="size-3.5 animate-spin" /> {note}
      </span>
    </div>
  );
}

/** Tells the page where the video is (lyrics, moments), and lets it move it. */
function Tell({ mode, id }: { mode: Playback["mode"]; id: string }) {
  const media = useMedia() as HTMLVideoElement | null;
  useEffect(() => {
    if (!media) return;
    playback.attach((seconds) => {
      media.currentTime = seconds;
      void media.play().catch(() => undefined);
    });
    const tell = () => playback.set({ mode, videoId: id, time: media.currentTime, playing: !media.paused && !media.ended });
    const events = ["timeupdate", "play", "pause", "seeking", "ended"];
    events.forEach((name) => media.addEventListener(name, tell));
    return () => {
      playback.attach(null);
      events.forEach((name) => media.removeEventListener(name, tell));
    };
  }, [media, mode, id]);
  return null;
}

const VOLUME = "clipseerr:volume";

/** The volume chosen last, for every video. */
function Volume() {
  const media = useMedia() as HTMLVideoElement | null;
  useEffect(() => {
    if (!media) return;
    try {
      const saved = JSON.parse(localStorage.getItem(VOLUME) ?? "null") as { volume?: number; muted?: boolean } | null;
      if (typeof saved?.volume === "number") media.volume = Math.min(1, Math.max(0, saved.volume));
      if (typeof saved?.muted === "boolean") media.muted = saved.muted;
    } catch {
      // no storage: the browser's own volume
    }
    const save = () => {
      try {
        localStorage.setItem(VOLUME, JSON.stringify({ volume: media.volume, muted: media.muted }));
      } catch {
        // not kept, then
      }
    };
    media.addEventListener("volumechange", save);
    return () => media.removeEventListener("volumechange", save);
  }, [media]);
  return null;
}

/** The player's keys work wherever the page is, not only once the video was clicked; never while typing. */
const KEYS = /^( |[kmfcijl<>0-9]|Arrow(Left|Right|Up|Down))$/;

function Keys() {
  const media = useMedia() as HTMLVideoElement | null;
  useEffect(() => {
    const player = media?.closest<HTMLElement>("[data-player]");
    if (!player) return;
    const onKey = (event: KeyboardEvent) => {
      // Something else has the keyboard: a button, a field, a dialog.
      if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey || !KEYS.test(event.key)) return;
      if (event.target !== document.body && event.target !== document.documentElement) return;
      event.preventDefault();
      player.focus({ preventScroll: true });
      player.dispatchEvent(new KeyboardEvent("keydown", { key: event.key, code: event.code, shiftKey: event.shiftKey,
                                                         repeat: event.repeat, bubbles: true, cancelable: true }));
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [media]);
  return null;
}

/** The pictures over the time bar: the video's moments (Moments.tsx), each for its stretch. */
function Pictures({ id, moments }: { id: string; moments: Moments }) {
  const cues = useMemo<TextCueInit[]>(() => {
    const { frames, tile } = moments;
    if (!tile) return [];
    return frames.map((frame, n) => ({
      startTime: n ? (frames[n - 1].t + frame.t) / 2 : 0,
      endTime: n + 1 < frames.length ? (frame.t + frames[n + 1].t) / 2 : frame.t * 2,
      value: { url: api.frameSheet(id, frame.sheet), width: tile.width, height: tile.height,
               coords: { x: frame.col * tile.width, y: frame.row * tile.height } },
    }));
  }, [id, moments]);
  useCreateTextTrack({ kind: "metadata", label: "thumbnails", cues });
  return null;
}

/**
 * A video file in Video.js's player: its controls, keys, gestures and menus
 * (https://videojs.org). What to play, and what to do when it doesn't, is
 * Screen's.
 */
export default function Direct({ source, id, mode, title, moments, onTrouble, onFine }: {
  source: Source;
  id: string;
  mode: Playback["mode"];
  title: string;
  /** The clipseerr id of the video whose moments show over the time bar. */
  moments?: string;
  onTrouble: (why: Why, at: number) => void;
  onFine: () => void;
}) {
  const { data } = useQuery({
    queryKey: ["frames", moments], queryFn: ({ signal }) => api.frames(moments!, signal),
    enabled: !!moments, staleTime: Infinity, retry: false,
  });
  return (
    <VideoPlayer title={title}>
      <VideoSkin data-player className="aspect-video w-full"
                 style={{ "--media-border-radius": "0px", "--media-border-color": "transparent", "--media-controls-before-start": "visible" } as CSSProperties}>
        <Video src={source.url} autoPlay playsInline preload="auto" />
        <Watch source={source} onTrouble={onTrouble} onFine={onFine} />
        <Tell mode={mode} id={id} />
        <Volume />
        <Keys />
        {!!data?.frames.length && <Pictures key={id} id={id} moments={data} />}
      </VideoSkin>
    </VideoPlayer>
  );
}
