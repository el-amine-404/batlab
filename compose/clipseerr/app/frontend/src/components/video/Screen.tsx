import { ExternalLink, Loader2, RotateCw } from "lucide-react";
import { lazy, type ReactNode, Suspense, useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { ApiError, api, type VideoDetail } from "@/lib/api";
import { listen, playback } from "@/lib/playback";
import { findHd, findStream } from "@/lib/queries";
import { report } from "@/lib/trouble";

import type { Source, Why } from "./Direct";
import { Thumb } from "./Thumb";

const code = () => import("./Direct");
const Direct = lazy(code);

/** The player's code, fetched when a video's page opens: play starts at once, and a line that drops then doesn't stop it. */
export const prepare = () => void code().catch(() => undefined);

/** YouTube's player gets this long to move, before it is given up. */
const PATIENCE = 20;

function embed(id: string, start: number) {
  // enablejsapi: the player tells its time (lib/playback.ts), for the lyrics to follow.
  const params = new URLSearchParams({ autoplay: "1", rel: "0", playsinline: "1", modestbranding: "1", iv_load_policy: "3",
                                       enablejsapi: "1", origin: window.location.origin });
  if (start > 0) params.set("start", String(Math.floor(start)));
  return `https://www.youtube-nocookie.com/embed/${id}?${params}`;
}

/** The video's picture, dimmed, with what is happening on it. */
function Over({ video, children }: { video: VideoDetail; children: ReactNode }) {
  return (
    <div className="relative">
      <Thumb src={video.thumbnail} youtubeId={video.youtube_id} size="maxres" eager />
      <div role="status" className="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-black/65 p-5 text-center text-sm text-white">
        {children}
      </div>
    </div>
  );
}

function YouTube({ id, mode, start, title, onTrouble }: {
  id: string; mode: "video" | "audio"; start: number; title: string; onTrouble: () => void;
}) {
  const told = useRef(onTrouble);
  told.current = onTrouble;
  useEffect(() => {
    let time = -1, still = 0;
    const timer = window.setInterval(() => {
      const now = playback.get();
      // Paused, over, or waiting for a click: nothing has to move.
      const resting = now.state === 2 || now.state === 0 || now.state === 5;
      still = resting || now.time !== time || !navigator.onLine ? 0 : still + 1;
      time = now.time;
      if (still < PATIENCE) return;
      window.clearInterval(timer);
      told.current();
    }, 1000);
    return () => {
      window.clearInterval(timer);
      playback.attach(null);
    };
  }, []);
  return (
    <iframe
      onLoad={(event) => listen(event.currentTarget, mode, id)}
      src={embed(id, start)}
      title={title}
      className="aspect-video w-full"
      allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
      referrerPolicy="strict-origin-when-cross-origin"
      allowFullScreen
    />
  );
}

type Stage =
  | { name: "finding" }
  | { name: "direct"; source: Source }
  | { name: "youtube"; at: number }
  | { name: "failed"; detail: string };

/**
 * The ways to play a YouTube video, best first: at any quality, through
 * clipseerr (HLS, found in about 2 s); again, with what clipseerr finds anew;
 * the one 360p file, straight from YouTube's servers; at a new address;
 * YouTube's own player.
 */
type Step = "hd" | "again" | "file" | "fresh" | "youtube";
const STEPS: Step[] = ["hd", "again", "file", "fresh", "youtube"];
const words = (error: unknown) => (error instanceof Error ? error.message : String(error));
const isDown = (error: unknown) => error instanceof ApiError && error.status === 0;

/**
 * Plays a video, one way or another. Whatever goes wrong, the next way goes
 * on from the same second. When none is left, it says so, with what to do.
 * Never a black picture that says nothing.
 */
export function Screen({ video, mode, id, start, title }: {
  video: VideoDetail;
  mode: "video" | "audio" | "preview";
  /** The YouTube video; none for Apple's preview. */
  id: string | null;
  start: number;
  title: string;
}) {
  const [stage, setStage] = useState<Stage>({ name: "finding" });
  const [waiting, setWaiting] = useState<string | null>(null);
  const steps = useRef<Step[]>([]);
  const current = useRef<Step>("hd");
  const whys = useRef<string[]>([]);
  const turn = useRef(0);
  const run = useRef(0);
  // YouTube's player: the official audio plays anywhere, a video may not.
  const framed = mode === "audio" || video.embeddable;
  const after = (step: Step) => STEPS.slice(STEPS.indexOf(step) + 1).filter((next) => next !== "youtube" || framed);

  /** Waits for clipseerr to answer, when the line is down: nothing else would play either. False: the page has moved on. */
  const line = async (mine: number): Promise<{ waited: boolean } | null> => {
    for (let waited = false; ; waited = true) {
      const up = await api.up();
      if (mine !== run.current) return null;
      if (up) {
        setWaiting(null);
        return { waited };
      }
      setWaiting("No connection. It goes on when it's back.");
      await new Promise((done) => window.setTimeout(done, 3000));
      if (mine !== run.current) return null;
    }
  };

  const play = async (at: number, why?: Why) => {
    const mine = ++run.current;
    if (!id) {
      if (why && why !== "back") setStage({ name: "failed", detail: "" });
      else setStage({ name: "direct", source: { url: api.applePreview(video.id), kind: "file", turn: turn.current++, at } });
      return;
    }
    if (why) {
      const found = await line(mine);
      if (!found) return;
      // It was the line: what played plays again.
      if (found.waited || why === "back") steps.current = [current.current, ...after(current.current)];
      else whys.current.push(`${current.current === "hd" || current.current === "again" ? "HD" : "The direct video"} ${
        why === "refused" ? "was refused." : "stopped coming."}`);
    }
    for (;;) {
      const step = steps.current.shift();
      if (!step) {
        setStage({ name: "failed", detail: whys.current.at(-1) ?? "" });
        report("player", [...new Set(whys.current)].join(" · "), { video: id, title });
        return;
      }
      current.current = step;
      if (step === "youtube") {
        setStage({ name: "youtube", at });
        return;
      }
      try {
        const hd = step === "hd" || step === "again";
        const url = hd ? await findHd(id) : await findStream(id, step === "fresh");
        if (mine !== run.current) return;
        setStage({ name: "direct", source: { url, kind: hd ? "hd" : "file", turn: turn.current++, at } });
        return;
      } catch (error) {
        if (mine !== run.current) return;
        if (isDown(error)) {
          const found = await line(mine);
          if (!found) return;
          // The line was down: the same again. It wasn't: that way is broken, and the next is tried.
          if (found.waited) {
            steps.current.unshift(step);
            continue;
          }
        }
        whys.current.push(words(error));
        // Not in HD: asked again, the answer would be the same. Nor for the file.
        const same: Step[] = step === "hd" ? ["again"] : step === "file" ? ["fresh"] : [];
        steps.current = steps.current.filter((next) => !same.includes(next));
      }
    }
  };

  const begin = (at: number) => {
    steps.current = ["hd", ...after("hd")];
    whys.current = [];
    turn.current = 0;
    setStage({ name: "finding" });
    void play(at);
  };

  useEffect(() => {
    begin(start);
    return () => {
      run.current += 1;
      playback.attach(null);
    };
    // A new start or video is a new Screen (its key).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (stage.name === "finding") {
    return <Over video={video}><Loader2 className="size-8 animate-spin" />{waiting ?? "Getting the video…"}</Over>;
  }
  if (stage.name === "failed") {
    return (
      <Over video={video}>
        <p className="text-base font-semibold">{id ? "This video doesn't play here" : "The preview doesn't play"}</p>
        {stage.detail && <p className="max-w-sm text-white/75">{stage.detail}</p>}
        <div className="flex flex-wrap justify-center gap-2">
          <Button size="sm" onClick={() => begin(start)}><RotateCw /> Try again</Button>
          {id && (
            <Button size="sm" variant="ghost" asChild>
              <a href={`https://www.youtube.com/watch?v=${id}`} target="_blank" rel="noreferrer"><ExternalLink /> Open on YouTube</a>
            </Button>
          )}
        </div>
      </Over>
    );
  }
  if (stage.name === "youtube" && id && mode !== "preview") {
    return (
      <YouTube id={id} mode={mode} start={stage.at} title={title}
               onTrouble={() => {
                 whys.current.push("YouTube's own player didn't start either.");
                 void play(Math.max(stage.at, playback.get().time));
               }} />
    );
  }
  if (stage.name !== "direct") return null;
  return (
    <Suspense fallback={<Over video={video}><Loader2 className="size-8 animate-spin" />Getting the player…</Over>}>
      <Direct source={stage.source} id={id ?? video.id} mode={mode} title={title}
              moments={mode === "video" ? video.id : undefined}
              waiting={waiting}
              onFine={() => {
                steps.current = [...(current.current === "again" ? ["again" as const] : []), ...after(current.current)];
                whys.current = [];
              }}
              onTrouble={(why, at) => void play(at, why)} />
    </Suspense>
  );
}
