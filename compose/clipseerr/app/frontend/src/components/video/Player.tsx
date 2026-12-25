import { ExternalLink, Film, Keyboard, Music2, Play, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";

import type { VideoDetail } from "@/lib/api";
import { playback } from "@/lib/playback";
import { useStream } from "@/lib/queries";
import { cn } from "@/lib/utils";

import { BrandIcon, SITE_NAMES } from "@/components/ui/brand";
import { Hint } from "@/components/ui/hint";

import { prepare, Screen } from "./Screen";
import { Thumb } from "./Thumb";

type Mode = "video" | "audio" | "preview";

/** The player's keys (Video.js's own; Direct.tsx makes them work from anywhere on the page). */
const SHORTCUTS = [["Space or K", "play, pause"], ["← →  or J L", "10 s back, forward"], ["↑ ↓", "volume"], ["M", "mute"],
                   ["F", "full screen"], ["I", "small window"], ["0 – 9", "jump to 0 – 90 %"], ["< >", "slower, faster"]];

function Shortcuts() {
  return (
    <span className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
      {SHORTCUTS.map(([keys, does]) => [<b key={keys} className="font-semibold">{keys}</b>, <span key={does}>{does}</span>])}
    </span>
  );
}

/**
 * Watch the video, or listen to the song (its official audio on YouTube
 * Music), or Apple's 30 s preview. Nothing plays until play is pressed; only
 * where it plays from is found ahead (a few seconds' work), so that it
 * starts at once. How it plays, and what else is tried, is Screen's.
 */
export function Player({ video }: { video: VideoDetail }) {
  const modes: Mode[] = [];
  if (video.youtube_id) modes.push("video");
  if (video.audio) modes.push("audio");
  if (video.preview_url) modes.push("preview");
  const [mode, setMode] = useState<Mode | null>(modes[0] ?? null);
  const [playing, setPlaying] = useState(false);

  useEffect(() => {
    setMode(modes[0] ?? null);
    setPlaying(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [video.id]);

  // The details came: the video may turn out not to play elsewhere, or a song to be found.
  useEffect(() => {
    if (mode && !modes.includes(mode)) setMode(modes[0] ?? null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [modes.join()]);

  // Each press of play is a new Screen: from this second, with every way to play it ahead.
  const [from, setFrom] = useState({ start: 0, turn: 0 });
  const choose = (next: Mode, start = 0) => {
    setMode(next);
    setFrom((last) => ({ start, turn: last.turn + 1 }));
    setPlaying(true);
  };

  // A moment clicked (Moments): the video from there.
  useEffect(() => {
    const jump = (event: Event) => {
      const seconds = (event as CustomEvent<number>).detail;
      if (!modes.includes("video")) return;
      if (!(playing && mode === "video" && playback.seek(seconds))) choose("video", seconds);
      window.scrollTo({ top: 0, behavior: "smooth" });
    };
    window.addEventListener("clipseerr:jump", jump);
    return () => window.removeEventListener("clipseerr:jump", jump);
  });

  const source = (mode === "audio" ? video.audio?.youtube_id : mode === "video" ? video.youtube_id : null) ?? null;
  useStream(source);
  useEffect(prepare, []);

  // Nothing plays any more: whoever follows the player stops.
  useEffect(() => () => {
    playback.attach(null);
    playback.set({ mode: null, playing: false, time: 0, videoId: null });
  }, [video.id]);

  return (
    <div className="flex flex-col gap-3">
      <div className="relative overflow-hidden rounded-2xl bg-black shadow-2xl shadow-black/50 ring-1 ring-white/10">
        {playing && mode && (source || mode === "preview") ? (
          <Screen key={`${mode}-${source}-${from.turn}`} video={video} mode={mode} id={source} start={from.start}
                  title={`${video.artist} – ${video.title}`} />
        ) : (
          <button
            type="button"
            disabled={!mode}
            onClick={() => mode && choose(mode)}
            className="group relative block w-full text-left disabled:cursor-default"
            aria-label={mode ? `Play ${video.title}` : undefined}
          >
            <Thumb src={video.thumbnail} youtubeId={video.youtube_id} size="maxres" eager />
            <span className="absolute inset-0 bg-gradient-to-t from-black/70 via-black/10 to-transparent" />
            {mode ? (
              <span className="absolute top-1/2 left-1/2 flex size-16 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full bg-white text-black shadow-2xl transition-transform group-hover:scale-110 sm:size-20">
                <Play className="ml-1 size-7 fill-current sm:size-8" />
              </span>
            ) : (
              <span className="absolute inset-x-0 bottom-0 p-5 text-sm text-white/85">There is nothing to play yet.</span>
            )}
          </button>
        )}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2">
        {modes.length > 0 && (
          <div className="inline-flex rounded-xl border border-border bg-black/20 p-1" role="tablist" aria-label="What to play">
            {modes.map((item) => {
              const Icon = item === "video" ? Film : item === "audio" ? Music2 : Sparkles;
              const label = item === "video" ? "Video" : item === "audio" ? "Song" : "30 s preview";
              return (
                <button
                  key={item}
                  type="button"
                  role="tab"
                  aria-selected={mode === item}
                  onClick={() => choose(item)}
                  className={cn(
                    "flex h-8 items-center gap-1.5 rounded-lg px-3 text-sm font-medium text-muted-foreground transition",
                    mode === item ? "bg-accent text-foreground shadow-sm" : "hover:text-foreground",
                  )}
                >
                  <Icon className="size-4" /> {label}
                </button>
              );
            })}
          </div>
        )}
        <div className="flex flex-wrap items-center gap-1">
          {playing && (
            <Hint wide text={<Shortcuts />} className="pointer-coarse:hidden">
              <button type="button" aria-label="Keyboard shortcuts"
                      className="flex size-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-accent hover:text-foreground">
                <Keyboard className="size-4" />
              </button>
            </Hint>
          )}
          {Object.entries(video.links ?? {}).map(([name, href]) => (
            <a key={name} href={href} target="_blank" rel="noreferrer"
               className="flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-xs font-medium text-muted-foreground hover:bg-accent hover:text-foreground">
              <BrandIcon name={name} className="size-4" />
              {SITE_NAMES[name] ?? name}
              <ExternalLink className="size-3 opacity-60" />
            </a>
          ))}
        </div>
      </div>
    </div>
  );
}
