import { Camera, Info, Loader2, Play, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { CopyValue } from "@/components/Actions";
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
                    <dd>{r.value}{r.value && r.value.length > 1 && <CopyValue text={r.value} label={r.label} />}</dd>
                  </div>
                ))}
              </dl>
            </section>
          ))}
          {data.geometry && (data.geometry.angles || data.geometry.pitch != null) && <CameraSketch g={data.geometry} fileId={fileId} />}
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
export function CameraSketch({ g, fileId }: { g: Geometry; fileId: number }) {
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
        <Scene fileId={fileId} height={height} pitch={p} across={across ?? 63} upDown={upDown ?? 48} known={upDown != null} front={g.front} tilted={pitch != null} />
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
      {(
        <label className="sketch-height">
          <Term tip="Phones don't record how high they were held: the altitude in the file is above the sea, often 10–30 m off. Set the height to see where the view meets the ground.">Held at</Term>
          <input type="range" min={0.2} max={20} step={0.1} value={height} onChange={(e) => setHeight(Number(e.target.value))} aria-label="Height above the ground, in metres" />
          <b className="n">{near(height)} m</b><span className="sub">{height === 1.5 ? "a guess: about eye level" : "set by you"}</span>
        </label>
      )}
    </section>
  );
}

/** The scene in 3D, seen from the side and a little above: the ground (a grid of 1 m squares), the one
 * holding the camera (1.75 m, for scale; a pole when it was held higher), the view as a pyramid, and the photo
 * itself at its far end, as the camera saw it. The front camera faces the one holding it: they stand in it. */
function Scene({ fileId, height, pitch, across, upDown, known, front, tilted }: {
  fileId: number; height: number; pitch: number; across: number; upDown: number; known: boolean; front: boolean; tilted: boolean;
}) {
  // World: x ahead (the way the camera faced), y to its left, z up, in metres; the camera at (0, 0, height).
  const yaw = rad(32), el = rad(18);
  const P = (x: number, y: number, z: number): [number, number] => {
    const x1 = x * Math.cos(yaw) - y * Math.sin(yaw), y1 = x * Math.sin(yaw) + y * Math.cos(yaw);
    return [x1 * 40, -(z * Math.cos(el) + y1 * Math.sin(el)) * 40];
  };
  const f = [Math.cos(rad(pitch)), 0, Math.sin(rad(pitch))], r = [0, -1, 0], u = [-Math.sin(rad(pitch)), 0, Math.cos(rad(pitch))];
  // Where the middle of the view meets the ground, if it does.
  const hit = pitch < -0.5 ? height / Math.tan(rad(-pitch)) : null;
  const D = front ? 1.6 : Math.min(4, Math.max(1.8, hit != null ? hit * 0.7 : 3.2));
  const hw = D * Math.tan(rad(across / 2)), hh = D * Math.tan(rad(upDown / 2));
  const at = (a: number, b: number): [number, number, number] =>
    [D * f[0] + a * hw * r[0] + b * hh * u[0], a * hw * r[1], height + D * f[2] + a * hw * r[2] + b * hh * u[2]];
  const corners = [at(-1, 1), at(1, 1), at(1, -1), at(-1, -1)];
  const cam = P(0, 0, height);
  const reach = Math.max(5, Math.min(12, (hit ?? 4) * 1.25, D + 2));
  const xs = Array.from({ length: Math.floor(reach) + 3 }, (_, i) => i - 2);
  const ys = [-3, -2, -1, 0, 1, 2, 3];
  const pts = [...corners.map((c) => P(...c)), cam, P(-2, -3, 0), P(-2, 3, 0), P(reach, -3, 0), P(reach, 3, 0), P(0, 0, Math.max(1.9, height + 0.3))];
  const minX = Math.min(...pts.map((p) => p[0])) - 14, maxX = Math.max(...pts.map((p) => p[0])) + 14;
  const minY = Math.min(...pts.map((p) => p[1])) - 14, maxY = Math.max(...pts.map((p) => p[1])) + 14;
  // The photo on the pyramid's far end: a rectangle seen at a slant is a parallelogram, which an affine
  // transform draws exactly.
  const tl = P(...corners[0]), tr = P(...corners[1]), bl = P(...corners[3]);
  const matrix = `matrix(${tr[0] - tl[0]},${tr[1] - tl[1]},${bl[0] - tl[0]},${bl[1] - tl[1]},${tl[0]},${tl[1]})`;
  const poly = (list: [number, number][]) => list.map((p) => p.join(",")).join(" ");
  // The one holding it: behind the camera, or in front of it (a selfie), facing it.
  const px = front ? 0.55 : -0.35;
  const held = height <= 2.1;
  const person = (x: number) => {
    const hip = P(x, 0, 0.95), neck = P(x, 0, 1.5), head = P(x, 0, 1.63);
    const legL = P(x, 0.14, 0), legR = P(x, -0.14, 0);
    const hand = P(front ? 0.05 : 0, 0, height);
    return (
      <g className="sk-person">
        <line x1={hip[0]} y1={hip[1]} x2={legL[0]} y2={legL[1]} /><line x1={hip[0]} y1={hip[1]} x2={legR[0]} y2={legR[1]} />
        <line x1={hip[0]} y1={hip[1]} x2={neck[0]} y2={neck[1]} />
        {held && <line x1={(neck[0] * 3 + hip[0]) / 4} y1={(neck[1] * 3 + hip[1]) / 4} x2={hand[0]} y2={hand[1]} />}
        <circle cx={head[0]} cy={head[1]} r={5.5} />
        <title>Someone 1.75 m tall, for scale</title>
      </g>
    );
  };
  const g0 = P(hit ?? 0, 0, 0);
  return (
    <figure className="sketch-view sketch-scene">
      <svg viewBox={`${minX} ${minY} ${maxX - minX} ${maxY - minY}`} role="img"
        aria-label={`The camera ${near(height)} m above the ground, ${tilted ? `pointing ${Math.abs(Math.round(pitch))}° ${pitch < 0 ? "down" : "up"}` : "its tilt not recorded"}, seeing ${Math.round(across)}° across${front ? ", the front camera, facing the one holding it" : ""}`}>
        <defs>
          <linearGradient id={`sky${fileId}`} x1="0" y1="0" x2="0" y2="1"><stop offset="0" className="sk-sky1" /><stop offset="1" className="sk-sky2" /></linearGradient>
        </defs>
        <rect x={minX} y={minY} width={maxX - minX} height={maxY - minY} fill={`url(#sky${fileId})`} />
        <polygon className="sk-floor" points={poly([P(-2, -3, 0), P(reach, -3, 0), P(reach, 3, 0), P(-2, 3, 0)])} />
        {xs.map((x) => { const a = P(x, -3, 0), b = P(x, 3, 0); return <line key={`x${x}`} className="sk-grid" x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} />; })}
        {ys.map((y) => { const a = P(-2, y, 0), b = P(reach, y, 0); return <line key={`y${y}`} className="sk-grid" x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} />; })}
        {!held && (() => { const a = P(0, 0, 0); return <line className="sk-pole" x1={a[0]} y1={a[1]} x2={cam[0]} y2={cam[1]} />; })()}
        {front && person(px)}
        <polygon className="sk-view" points={poly([cam, P(...corners[0]), P(...corners[1])])} />
        <polygon className="sk-view" points={poly([cam, P(...corners[1]), P(...corners[2])])} />
        <polygon className="sk-view" points={poly([cam, P(...corners[3]), P(...corners[0])])} />
        <polygon className="sk-frame" points={poly(corners.map((c) => P(...c)))} />
        {corners.map((c, i) => { const p = P(...c); return <line key={i} className={known ? "sk-edge" : "sk-edge guess"} x1={cam[0]} y1={cam[1]} x2={p[0]} y2={p[1]} />; })}
        <polygon className="sk-view lower" points={poly([cam, P(...corners[2]), P(...corners[3])])} />
        <image href={`/api/v1/files/${fileId}/thumb.jpg`} x={0} y={0} width={1} height={1} preserveAspectRatio="none" transform={matrix} />
        <polygon className="sk-frame" points={poly(corners.map((c) => P(...c)))} />
        {hit != null && hit < reach && <><line className="sk-mid" x1={cam[0]} y1={cam[1]} x2={g0[0]} y2={g0[1]} /><circle className="sk-dot" cx={g0[0]} cy={g0[1]} r={3.5} /></>}
        {!front && person(px)}
        <circle className="sk-cam" cx={cam[0]} cy={cam[1]} r={4} />
      </svg>
      <figcaption>{held ? "Someone 1.75 m tall holds the camera" : `The camera ${near(height)} m up`}; squares of 1 m
        {hit != null && hit < reach ? "; the dot is where the middle of the photo meets the ground" : ""}{tilted ? "" : " (the tilt isn't recorded: drawn level)"}</figcaption>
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
