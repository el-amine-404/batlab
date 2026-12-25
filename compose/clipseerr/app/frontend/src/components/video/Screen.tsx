import { ExternalLink, Loader2, RotateCw } from "lucide-react";
import { lazy, type ReactNode, Suspense, useCallback, useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { ApiError, api, type VideoDetail } from "@/lib/api";
import { listen, playback } from "@/lib/playback";
import { findStream } from "@/lib/queries";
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
  | { name: "finding"; note: string }
  | { name: "direct"; source: Source }
  | { name: "youtube"; at: number }
  | { name: "failed"; detail: string };

/** What is tried, in order, when the video stops: the same address again, a new one, YouTube's own player. */
type Step = "again" | "fresh" | "youtube";

/**
 * Plays a video, one way or another. First straight from YouTube's servers,
 * in our own player; whatever goes wrong, the next way goes on from the same
 * second. When none is left, it says so, with what to do. Never a black
 * picture that says nothing.
 */
export function Screen({ video, mode, id, start, title }: {
  video: VideoDetail;
  mode: "video" | "audio" | "preview";
  /** The YouTube video; none for Apple's preview. */
  id: string | null;
  start: number;
  title: string;
}) {
  const [stage, setStage] = useState<Stage>({ name: "finding", note: "Getting the video…" });
  const steps = useRef<Step[]>([]);
  const whys = useRef<string[]>([]);
  const turn = useRef(0);
  const alive = useRef(0);
  const plan = useCallback((): Step[] => {
    if (!id) return ["again"];
    // The official audio plays anywhere; a video may not.
    return mode === "audio" || video.embeddable ? ["again", "fresh", "youtube"] : ["again", "fresh"];
  }, [id, mode, video.embeddable]);

  const next = useCallback(async (at: number, why?: Why) => {
    const run = alive.current;
    const gone = () => run !== alive.current;
    // An address that was refused is refused again.
    if (why === "refused" && id) steps.current = steps.current.filter((step) => step !== "again");
    const step = steps.current.shift();
    if (!step) {
      setStage({ name: "failed", detail: whys.current.at(-1) ?? "" });
      if (id) report("player", whys.current.join(" · "), { video: id, title });
      return;
    }
    if (step === "youtube") {
      setStage({ name: "youtube", at });
      return;
    }
    if (step === "again") {
      setStage((now) => now.name === "direct" ? { name: "direct", source: { ...now.source, turn: ++turn.current, at } } : now);
      return;
    }
    // Our own server doesn't answer: the line is down, and nothing else would play either. Waited for.
    for (;;) {
      try {
        const url = await findStream(id!, true);
        if (!gone()) setStage({ name: "direct", source: { url, turn: ++turn.current, at } });
        return;
      } catch (error) {
        if (gone()) return;
        if (error instanceof ApiError && error.status === 0) {
          setStage({ name: "finding", note: "No connection. It goes on when it's back." });
          await new Promise((done) => window.setTimeout(done, 3000));
          if (gone()) return;
          continue;
        }
        whys.current.push(error instanceof Error ? error.message : String(error));
        void next(at);
        return;
      }
    }
  }, [id, title]);

  const begin = useCallback(async (at: number) => {
    const run = ++alive.current;
    steps.current = plan();
    whys.current = [];
    turn.current = 0;
    if (!id) {
      setStage({ name: "direct", source: { url: api.applePreview(video.id), turn: 0, at: 0 } });
      return;
    }
    setStage({ name: "finding", note: "Getting the video…" });
    try {
      const url = await findStream(id);
      if (run === alive.current) setStage({ name: "direct", source: { url, turn: 0, at } });
    } catch (error) {
      if (run !== alive.current) return;
      const down = error instanceof ApiError && error.status === 0;
      if (!down) whys.current.push(error instanceof Error ? error.message : String(error));
      // YouTube said no a moment ago: its own player next, not the same question.
      steps.current = steps.current.filter((step) => step === "youtube" || (down && step === "fresh"));
      void next(at);
    }
  }, [id, next, plan, video.id]);

  useEffect(() => {
    void begin(start);
    return () => {
      alive.current += 1;
      playback.attach(null);
    };
    // A new start or video is a new Screen (its key).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (stage.name === "finding") {
    return <Over video={video}><Loader2 className="size-8 animate-spin" />{stage.note}</Over>;
  }
  if (stage.name === "failed") {
    return (
      <Over video={video}>
        <p className="text-base font-semibold">{id ? "This video doesn't play here" : "The preview doesn't play"}</p>
        {stage.detail && <p className="max-w-sm text-white/75">{stage.detail}</p>}
        <div className="flex flex-wrap justify-center gap-2">
          <Button size="sm" onClick={() => void begin(start)}><RotateCw /> Try again</Button>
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
                 void next(stage.at);
               }} />
    );
  }
  if (stage.name !== "direct") return null;
  return (
    <Suspense fallback={<Over video={video}><Loader2 className="size-8 animate-spin" />Getting the player…</Over>}>
      <Direct source={stage.source} id={id ?? video.id} mode={mode} title={title}
              moments={mode === "video" ? video.id : undefined}
              onFine={() => {
                steps.current = plan();
                whys.current = [];
              }}
              onTrouble={(why, at) => {
                whys.current.push(why === "refused" ? "YouTube refused the direct video." : "The direct video stopped coming.");
                void next(at, why);
              }} />
    </Suspense>
  );
}
