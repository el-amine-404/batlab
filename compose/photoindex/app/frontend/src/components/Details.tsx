import { Camera, Info, Loader2, Play, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { Term } from "@/components/Tip";
import { Problem } from "@/components/ui";
import { ApiError, post, request } from "@/lib/api";

export type Row = { label: string; value: string; hint: string };
export type Geometry = { angles: { horizontal: number; vertical: number; diagonal: number } | null; pitch: number | null; tilt: number | null;
  direction: number | null; altitude: number | null; front: boolean; focal35: number | null; width: number | null; height: number | null };
export type FileDetails = { kind: "photo" | "video"; sections: { title: string; rows: Row[] }[]; geometry: Geometry | null;
  play?: { type: string; mime: string; copy: boolean } };

const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
const asked = new Map<number, Promise<FileDetails>>();

/** A file's details, asked once a page (the viewer, its place and its Details share them). */
export function useDetails(fileId: number) {
  const [data, setData] = useState<FileDetails | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    setData(null); setProblem(null);
    if (!asked.has(fileId)) {
      const p = request<FileDetails>(`/files/${fileId}/details`);
      asked.set(fileId, p);
      p.catch(() => asked.delete(fileId));
      if (asked.size > 200) asked.delete(asked.keys().next().value!);
    }
    let live = true;
    asked.get(fileId)!.then((d) => { if (live) setData(d); }, (e) => { if (live) setProblem(said(e)); });
    return () => { live = false; };
  }, [fileId]);
  return { data, problem };
}

/** A row's value, as a few words for the chips under the photo. */
export const fact = (d: FileDetails | null, section: string, label: string) =>
  d?.sections.find((s) => s.title === section)?.rows.find((r) => r.label === label)?.value ?? null;

/** Everything technical about the photo or video, each line with what it means. */
export function DetailsPanel({ fileId, onClose }: { fileId: number; onClose: () => void }) {
  const { data, problem } = useDetails(fileId);
  return (
    <div className="add-face details" role="region" aria-label="Details of the file" onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } }}>
      <div className="shown-pick-head">
        <b><Info size={15} aria-hidden /> Details</b>
        <button type="button" className="btn small ghost" onClick={onClose}><X size={14} aria-hidden />Close</button>
      </div>
      {!data && !problem && <div className="details-wait" aria-busy="true">{[0, 1, 2, 3].map((i) => <span key={i} className="text-wait" style={{ width: `${60 + i * 9}%` }} />)}</div>}
      {problem && <Problem text={problem} />}
      {data && (
        <div className="details-grid">
          {data.sections.map((s) => (
            <section key={s.title} className="details-sec">
              <h3>{s.title}</h3>
              <dl>
                {s.rows.map((r) => (
                  <div key={r.label}>
                    <dt>{r.hint ? <Term tip={r.hint}>{r.label}</Term> : r.label}</dt>
                    <dd>{r.value}</dd>
                  </div>
                ))}
              </dl>
            </section>
          ))}
          {data.geometry && (data.geometry.angles || data.geometry.pitch != null) && <CameraSketch g={data.geometry} />}
        </div>
      )}
    </div>
  );
}

// ---- the camera, drawn ----------------------------------------------------------------------------------------

const rad = (d: number) => (d * Math.PI) / 180;
const near = (n: number) => (n < 10 ? n.toFixed(1).replace(/\.0$/, "") : String(Math.round(n)));
const COMPASS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"];

/** Where the camera was and what it saw, drawn twice: from the side (the height it was held at, how far it was
 * tilted from the horizon, its angle up and down, and where the view meets the ground) and from above (where it
 * faced, its angle across, north). Phones don't record the height: it is set here (1.5 m, about eye level, to
 * start with), and the distances follow. */
export function CameraSketch({ g }: { g: Geometry }) {
  const [height, setHeight] = useState(1.5);
  const across = g.angles?.horizontal ?? null, upDown = g.angles?.vertical ?? null;
  const pitch = g.pitch;
  const words = pitch == null ? "not recorded" : pitch >= 1 ? `${Math.round(pitch)}° up` : pitch <= -1 ? `${Math.round(-pitch)}° down` : "level";
  const v = upDown ?? 50, p = pitch ?? 0;
  // Along the ground, ahead: where a ray at that angle (from the horizon, + up) from the camera meets it.
  const meets = (deg: number) => (deg < -0.3 ? height / Math.tan(rad(-deg)) : null);
  const middle = pitch != null ? meets(p) : null;
  const nearest = pitch != null && upDown != null ? meets(p - v / 2) : null;
  const farthest = pitch != null && upDown != null ? meets(p + v / 2) : null;
  return (
    <section className="details-sec sketch">
      <h3><Camera size={15} aria-hidden /> How the camera saw it</h3>
      <div className="sketch-views">
        {pitch != null && <SideView height={height} pitch={p} upDown={v} known={upDown != null} />}
        {(g.direction != null || across != null) && <TopView direction={g.direction} across={across ?? 60} known={across != null} front={g.front} />}
      </div>
      <ul className="sketch-facts">
        <li><Term tip="How far above or below the horizon the camera pointed, from the phone's motion sensor (the dashed line is level)">Tilt</Term><b>{words}</b></li>
        <li><Term tip="How wide the camera saw: from side to side, and from top to bottom (worked out from the focal length)">Angle of view</Term>
          <b>{across != null && upDown != null ? `${across}° across × ${upDown}° up and down` : "not recorded"}</b></li>
        {g.direction != null && <li><Term tip="Where the camera pointed, from the phone's compass: 0° north, 90° east, 180° south, 270° west">Facing</Term>
          <b>{COMPASS[Math.round(g.direction / 45) % 8]} ({Math.round(g.direction)}°)</b></li>}
        {middle != null && <li><Term tip="Where the middle of the picture meets the ground, if the camera was held at the height set below">Middle of the picture</Term><b>{near(middle)} m ahead</b></li>}
        {nearest != null && <li><Term tip="The nearest ground in the picture (its bottom edge), at that height">Nearest ground seen</Term><b>{near(nearest)} m ahead</b></li>}
        {pitch != null && upDown != null && <li><Term tip="The top of the picture: on the ground that far ahead, or above the horizon (the sky, the buildings)">Top of the picture</Term>
          <b>{farthest != null ? `ground ${near(farthest)} m ahead` : "above the horizon"}</b></li>}
      </ul>
      {pitch != null && (
        <label className="sketch-height">
          <Term tip="Phones don't record how high they were held: the altitude in the file is above the sea, often 10–30 m off. Set the height to see where the view meets the ground.">Held at</Term>
          <input type="range" min={0.2} max={20} step={0.1} value={height} onChange={(e) => setHeight(Number(e.target.value))} aria-label="Height above the ground, in metres" />
          <b className="n">{near(height)} m</b><span className="sub">{height === 1.5 ? "a guess: about eye level" : "set by you"}</span>
        </label>
      )}
    </section>
  );
}

/** From the side: the ground, the camera at its height, the horizon (dashed), the view's top and bottom edges
 * and its middle, to where they meet the ground; the tilt as an arc. */
function SideView({ height, pitch, upDown, known }: { height: number; pitch: number; upDown: number; known: boolean }) {
  const W = 320, H = 190, left = 34, bottom = 26, top = 14;
  const meets = (deg: number) => (deg < -0.3 ? height / Math.tan(rad(-deg)) : Infinity);
  const ends = [meets(pitch - upDown / 2), meets(pitch), meets(pitch + upDown / 2)];
  const finite = ends.filter((x) => Number.isFinite(x));
  // How far ahead to draw: past the farthest point on the ground, at least 3 heights, at most 60 m.
  const reach = Math.min(60, Math.max(height * 3, ...finite.map((x) => x * 1.15), 2));
  const k = Math.min((W - left - 12) / reach, (H - bottom - top) / Math.max(height * 1.6, reach * 0.35));
  const X = (m: number) => left + m * k, Y = (m: number) => H - bottom - m * k;
  const cam = [X(0), Y(height)] as const;
  // A ray from the camera at that angle, to the ground or to the drawing's edge.
  const ray = (deg: number) => {
    const t = Math.min(meets(deg), reach);
    const len = Math.min(t / Math.max(Math.cos(rad(deg)), 0.02), reach * 2);
    return [X(len * Math.cos(rad(deg))), Y(Math.max(0, height + len * Math.sin(rad(deg))))] as const;
  };
  const lo = ray(pitch - upDown / 2), mid = ray(pitch), hi = ray(pitch + upDown / 2);
  const arcR = 34;
  const arc = (a: number) => [cam[0] + arcR * Math.cos(rad(a)), cam[1] - arcR * Math.sin(rad(a))] as const;
  const a0 = arc(0), a1 = arc(pitch);
  const step = reach > 30 ? 10 : reach > 12 ? 5 : reach > 5 ? 2 : 1;
  const ticks = Array.from({ length: Math.floor(reach / step) + 1 }, (_, i) => i * step);
  return (
    <figure className="sketch-view">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`From the side: the camera ${near(height)} m above the ground, pointing ${Math.abs(Math.round(pitch))}° ${pitch < 0 ? "down" : "up"}`}>
        <rect className="sk-sky" x={0} y={0} width={W} height={Y(0)} />
        <line className="sk-ground" x1={0} y1={Y(0)} x2={W} y2={Y(0)} />
        {ticks.map((t) => <g key={t}><line className="sk-tick" x1={X(t)} y1={Y(0)} x2={X(t)} y2={Y(0) + 4} /><text className="sk-small" x={X(t)} y={Y(0) + 15} textAnchor="middle">{t} m</text></g>)}
        <path className="sk-view" d={`M${cam[0]},${cam[1]} L${lo[0]},${lo[1]} L${hi[0]},${hi[1]} Z`} />
        {known && <><line className="sk-edge" x1={cam[0]} y1={cam[1]} x2={lo[0]} y2={lo[1]} /><line className="sk-edge" x1={cam[0]} y1={cam[1]} x2={hi[0]} y2={hi[1]} /></>}
        <line className="sk-mid" x1={cam[0]} y1={cam[1]} x2={mid[0]} y2={mid[1]} />
        <line className="sk-level" x1={cam[0]} y1={cam[1]} x2={W} y2={cam[1]} />
        <path className="sk-arc" d={`M${a0[0]},${a0[1]} A${arcR},${arcR} 0 0 ${pitch < 0 ? 1 : 0} ${a1[0]},${a1[1]}`} />
        <text className="sk-text" x={cam[0] + arcR + 6} y={cam[1] + (pitch < 0 ? 14 : -6)}>{Math.abs(Math.round(pitch))}°</text>
        <line className="sk-height" x1={cam[0]} y1={cam[1]} x2={cam[0]} y2={Y(0)} />
        <text className="sk-small" x={cam[0] - 6} y={(cam[1] + Y(0)) / 2 + 4} textAnchor="end">{near(height)} m</text>
        <g transform={`translate(${cam[0]},${cam[1]}) rotate(${-pitch})`}><rect className="sk-cam" x={-12} y={-7} width={14} height={14} rx={3} /><path className="sk-cam" d="M2,-4 L8,-6 L8,6 L2,4 Z" /></g>
        {Number.isFinite(ends[1]) && ends[1] <= reach && <circle className="sk-dot" cx={X(ends[1])} cy={Y(0)} r={3.5} />}
      </svg>
      <figcaption>From the side</figcaption>
    </figure>
  );
}

/** From above, north up: the camera, the way it faced and how wide it saw. */
function TopView({ direction, across, known, front }: { direction: number | null; across: number; known: boolean; front: boolean }) {
  const S = 190, c = S / 2, r = 72;
  const facing = direction ?? 0;
  const point = (deg: number, len: number) => [c + len * Math.sin(rad(deg)), c - len * Math.cos(rad(deg))] as const;
  const a = point(facing - across / 2, r), b = point(facing + across / 2, r), m = point(facing, r + 8);
  return (
    <figure className="sketch-view">
      <svg viewBox={`0 0 ${S} ${S}`} role="img" aria-label={`From above: facing ${Math.round(facing)}°, ${Math.round(across)}° wide`}>
        <circle className="sk-ring" cx={c} cy={c} r={r} />
        {direction != null && COMPASS.filter((_, i) => i % 2 === 0).map((n, i) => { const [x, y] = point(i * 90, r + 12); return <text key={n} className={`sk-small${n === "N" ? " sk-n" : ""}`} x={x} y={y + 4} textAnchor="middle">{n}</text>; })}
        <path className="sk-view" d={`M${c},${c} L${a[0]},${a[1]} A${r},${r} 0 ${across > 180 ? 1 : 0} 1 ${b[0]},${b[1]} Z`} />
        {known && <><line className="sk-edge" x1={c} y1={c} x2={a[0]} y2={a[1]} /><line className="sk-edge" x1={c} y1={c} x2={b[0]} y2={b[1]} /></>}
        <line className="sk-mid" x1={c} y1={c} x2={m[0]} y2={m[1]} />
        <circle className="sk-cam" cx={c} cy={c} r={6} />
        <text className="sk-text" x={c} y={c + 22} textAnchor="middle">{Math.round(across)}°</text>
      </svg>
      <figcaption>From above{direction == null ? " (the way it faced isn't recorded)" : ", north up"}{front ? " · the front camera: it faced the one holding it" : ""}</figcaption>
    </figure>
  );
}

// ---- videos ------------------------------------------------------------------------------------------------

type Copy = { state: "waiting" | "making" | "paused" | "ready" | "failed"; progress: number; problem?: string; ahead?: number };

/** The video: the file itself when this browser can play it, else a copy made on lab2 that it can (iPhone
 * videos are HEVC: Safari plays them, most other browsers don't). It starts at once and can be skipped
 * through: only the parts watched are sent. */
export function VideoPlayer({ fileId, ratio, onRatio }: { fileId: number; ratio: number | null; onRatio: (r: number) => void }) {
  const { data, problem } = useDetails(fileId);
  const [src, setSrc] = useState<string | null>(null);
  const [copy, setCopy] = useState<Copy | null>(null);
  const [error, setError] = useState<string | null>(null);
  const video = useRef<HTMLVideoElement>(null);
  const canPlay = useMemo(() => {
    if (!data?.play) return false;
    const v = document.createElement("video");
    return !!data.play.type && v.canPlayType(data.play.type) !== "";
  }, [data]);
  const ask = async () => {
    setError(null);
    try {
      const now = await post<Copy>(`/files/${fileId}/play`, {});
      setCopy(now);
      if (now.state === "ready") setSrc(`/api/v1/files/${fileId}/play.mp4`);
    } catch (e) { setError(said(e)); }
  };
  useEffect(() => {
    if (!data?.play) return;
    if (canPlay) setSrc(`/api/v1/files/${fileId}/video`);
    else if (data.play.copy) setSrc(`/api/v1/files/${fileId}/play.mp4`);
    else void ask();
  }, [data, canPlay]); // eslint-disable-line react-hooks/exhaustive-deps
  // While the copy is made: asked again every 1.5 s.
  useEffect(() => {
    if (!copy || copy.state === "ready" || copy.state === "failed") return;
    const t = setTimeout(ask, 1500);
    return () => clearTimeout(t);
  }, [copy]); // eslint-disable-line react-hooks/exhaustive-deps
  // The file itself would not play after all (a browser that said maybe), or played sound with no picture.
  const fallBack = () => { if (src?.endsWith("/video")) { setSrc(null); void ask(); } else setError("This video can't be played here."); };
  const style = { "--r": ratio ?? 16 / 9, aspectRatio: String(ratio ?? 16 / 9) } as React.CSSProperties;
  if (src) {
    return (
      <video ref={video} key={src} className="lb-video lb-media" src={src} controls playsInline preload="metadata" poster={`/api/v1/files/${fileId}/thumb.jpg?big=true`}
        style={style} onError={fallBack}
        onLoadedMetadata={(e) => { const v = e.currentTarget; if (v.videoWidth && v.videoHeight) onRatio(v.videoWidth / v.videoHeight); }}
        onLoadedData={(e) => { if (!e.currentTarget.videoWidth) fallBack(); }} />
    );
  }
  const pct = Math.round((copy?.progress ?? 0) * 100);
  return (
    <div className="lb-video lb-media wait" style={style}>
      <img src={`/api/v1/files/${fileId}/thumb.jpg?big=true`} alt="" />
      <div className="video-wait" role="status">
        {problem || error || copy?.state === "failed" ? (
          <><b>This video can't be played here</b><span>{problem || error || copy?.problem}</span>
            {copy?.state === "failed" && <button className="btn small" onClick={ask}><Play size={14} aria-hidden />Try again</button>}</>
        ) : !data ? <><Loader2 className="spin" size={22} aria-hidden /><span>Opening the video…</span></> : (
          <>
            <Loader2 className="spin" size={22} aria-hidden />
            <b>{copy?.state === "paused" ? "Paused: lab2 is too hot, it goes on once cooler" : copy?.state === "waiting" && copy.ahead ? `Waiting: ${copy.ahead} other video${copy.ahead === 1 ? "" : "s"} first` : `Making a copy this browser can play: ${pct}%`}</b>
            <span>The file is {fact(data, "Video", "Video codec") ?? "a format"} this browser can't play (iPhones film in HEVC; Safari plays it). The copy is made on lab2 once, then kept.</span>
            <progress max={100} value={pct} aria-label="Copy made" />
          </>
        )}
      </div>
    </div>
  );
}
