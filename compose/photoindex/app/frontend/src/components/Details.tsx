import { Camera, Info, Loader2, Play, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { CopyValue } from "@/components/Actions";
import { Term } from "@/components/Tip";
import { EYES, Scene3D, type Posture, type SceneDepth, type SceneFace } from "@/components/Scene3D";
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

/** Where the camera was and what it saw: in 3D (to turn round), and from above (where it faced, north).
 * Phones don't record how high they were held: it is worked out from the faces when there are some (each
 * face's distance from its size, its height above or below the camera from the tilt, and the eyes of someone
 * sitting at 1.2 m or standing at 1.6 m), else guessed at 1.5 m (about eye level); it can be set by hand, and
 * the distances on the ground follow. */
export function CameraSketch({ g, fileId }: { g: Geometry; fileId: number }) {
  const [manual, setManual] = useState<number | null>(null);
  const [scene, setScene] = useState<{ faces: SceneFace[]; depth: SceneDepth | null } | null>(null);
  const [postures, setPostures] = useState<Record<number, Posture>>({});
  useEffect(() => {
    let live = true;
    setScene(null); setPostures({}); setManual(null);
    request<{ faces: SceneFace[]; depth: SceneDepth | null }>(`/files/${fileId}/scene`).then((s) => { if (live) setScene(s); }).catch(() => {});
    return () => { live = false; };
  }, [fileId]);
  const across = g.angles?.horizontal ?? null, upDown = g.angles?.vertical ?? null;
  const pitch = g.pitch;
  const words = pitch == null ? "not recorded" : pitch >= 1 ? `${Math.round(pitch)}° up` : pitch <= -1 ? `${Math.round(-pitch)}° down` : "level";
  const v = upDown ?? 50, p = pitch ?? 0;
  const faces = scene?.faces ?? [];
  // The picture as shown, and its focal length in pixels (a usual phone's 26 mm when not recorded).
  const W = g.width ?? 4032, H = g.height ?? 3024;
  const F = ((g.focal35 ?? 26) * Math.hypot(W, H)) / Math.hypot(36, 24);
  // Sitting or standing: as said here, else as a camera at eye level would see them (a face well below it sits).
  const posture = (f: SceneFace): Posture => postures[f.id] ?? (1.5 + f.up < 1.4 ? "sitting" : "standing");
  const fromFaces = pitch != null && faces.length
    ? (() => { const all = faces.map((f) => EYES[posture(f)] - f.up).sort((a, b) => a - b); return Math.max(0.2, Math.min(20, all[Math.floor(all.length / 2)])); })()
    : null;
  const height = manual ?? fromFaces ?? 1.5;
  // Along the ground, ahead: where a ray at that angle (from the horizon, + up) from the camera meets it.
  const meets = (deg: number) => (deg < -0.3 ? height / Math.tan(rad(-deg)) : null);
  const middle = pitch != null ? meets(p) : null;
  const nearest = pitch != null && upDown != null ? meets(p - v / 2) : null;
  const farthest = pitch != null && upDown != null ? meets(p + v / 2) : null;
  const people = useMemo(() => faces.map((f, i) => ({ face: f, posture: posture(f), label: f.name || `Person ${i + 1}` })),
    [faces, postures]); // eslint-disable-line react-hooks/exhaustive-deps
  const sorted = [...faces].sort((a, b) => a.distance - b.distance);
  const d = scene?.depth;
  const depthRange = d ? (() => { const cm = d.cm.filter((x) => x > 0).sort((a, b) => a - b); return cm.length ? [cm[Math.floor(cm.length * 0.02)], cm[Math.floor(cm.length * 0.98)]] : null; })() : null;
  return (
    <section className="details-sec sketch">
      <h3><Camera size={15} aria-hidden /> How the camera saw it</h3>
      <div className="sketch-views">
        <Scene3D fileId={fileId} height={height} pitch={p} tilt={g.tilt ?? 0} tilted={pitch != null} front={g.front} direction={g.direction}
          width={W} heightPx={H} focal={F} known={upDown != null} people={people} depth={d ?? null} />
        {(g.direction != null || across != null) && <TopView direction={g.direction} across={across ?? 60} known={across != null} front={g.front} />}
      </div>
      <ul className="sketch-facts">
        <li><Term tip="How far above or below the horizon the camera pointed: from the phone's motion sensor, which feels which way is down (gravity). Straight up, gravity runs along the phone's edge; tipped forward, part of it goes through the screen: the tilt is the arc sine of that part.">Tilt</Term><b>{words}</b></li>
        <li><Term tip="How wide the camera saw. A 35 mm frame is 36 × 24 mm; with the lens's 35 mm equivalent focal length f, the angle across is 2 × arctan(width ÷ 2f), and the same up and down.">Angle of view</Term>
          <b>{across != null && upDown != null ? `${across}° across × ${upDown}° up and down` : "not recorded"}</b></li>
        {g.direction != null && <li><Term tip="Where the camera pointed, from the phone's compass: 0° north, 90° east, 180° south, 270° west">Facing</Term>
          <b>{COMPASS[Math.round(g.direction / 45) % 8]} ({Math.round(g.direction)}°)</b></li>}
        {middle != null && <li><Term tip="Where the middle of the picture meets the ground: the height ÷ tan(the tilt)">Middle of the picture</Term><b>{near(middle)} m ahead</b></li>}
        {nearest != null && <li><Term tip="The nearest ground in the picture (its bottom edge): the height ÷ tan(the tilt + half the angle up and down)">Nearest ground seen</Term><b>{near(nearest)} m ahead</b></li>}
        {pitch != null && upDown != null && <li><Term tip="The top of the picture: on the ground that far ahead, or above the horizon (the sky, the walls, the buildings)">Top of the picture</Term>
          <b>{farthest != null ? `ground ${near(farthest)} m ahead` : "above the horizon"}</b></li>}
        {d && depthRange && <li><Term tip={`Recent iPhones keep a depth image beside the photo: how near each part is (from the two lenses, or the LiDAR on Pro models). Apple marks its scale as not exact, so it is ${d.scaled === "faces" ? `scaled to the faces' distances (× ${d.scale})` : "taken as it is (no face to scale it to)"}. The sky is left out.`}>Depth image</Term>
          <b>{near(depthRange[0] / 100)} to {near(depthRange[1] / 100)} m</b><span className="sub">{d.scaled === "faces" ? "scaled to the faces" : "the phone's own scale"}</span></li>}
      </ul>
      {sorted.length > 0 && (
        <div className="sketch-people">
          <Term tip="From the size of each face: eyes about 6.3 cm apart (or, turned away, a face about 13.6 cm wide). With the focal length in pixels f, something W metres wide and w pixels wide is f × W ÷ w metres away. About ±20%; children look farther than they are.">How far each one was</Term>
          <ul>
            {sorted.map((f) => { const one = people.find((x) => x.face.id === f.id)!; return (
              <li key={f.id}>
                <span className="who">{one.label}</span><b className="n">{near(f.distance)} m</b>
                <span className="sub">{f.how === "eyes" ? "from the eyes" : "from the face's width"}{pitch != null ? `, ${near(Math.abs(f.up))} m ${f.up < 0 ? "below" : "above"} the camera` : ""}</span>
                {pitch != null && <select className="sel-sm" value={one.posture} aria-label={`${one.label}: standing or sitting`}
                  onChange={(e) => setPostures((all) => ({ ...all, [f.id]: e.target.value as Posture }))}>
                  <option value="sitting">sitting</option><option value="standing">standing</option></select>}
              </li>); })}
          </ul>
        </div>
      )}
      <label className="sketch-height">
        <Term tip={fromFaces != null ? "Worked out from the faces: each one's eyes are at 1.2 m sitting or 1.6 m standing, and the tilt says how far below or above the camera they were; the camera's height is the middle of what they say. Change who sits or stands above, or set it by hand." : "Phones don't record how high they were held: the altitude in the file is above the sea, often 10–30 m off. Set the height to see where the view meets the ground."}>Held at</Term>
        <input type="range" min={0.2} max={20} step={0.05} value={height} onChange={(e) => setManual(Number(e.target.value))} aria-label="Height above the ground, in metres" />
        <b className="n">{near(height)} m</b>
        <span className="sub">{manual != null ? "set by you" : fromFaces != null ? `worked out from ${faces.length === 1 ? "the face" : `${faces.length} faces`}` : "a guess: about eye level"}</span>
        {manual != null && fromFaces != null && <button type="button" className="link-btn" onClick={() => setManual(null)}>From the faces again</button>}
      </label>
    </section>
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
