import "@/styles/photoview.css";
import { VideoLikelyChips, type Likely } from "@/components/VideoLikely";
import { VideoFaces, type PickerProps } from "@/components/VideoFaces";
import { Cake, Calendar, Camera, CircleAlert, CircleHelp, Folder, Check, RotateCw, Trash2, Network, UserRound, ChevronLeft, ChevronRight, ExternalLink, EyeOff, Film, Frame, ImageOff, Info, Landmark, Map as MapIcon, MapPin, Maximize, Users, Minus, Plus, RotateCcw, ScanFace, Search, Sparkles, UserMinus, UserX, X } from "lucide-react";
import { Fragment, lazy, Suspense, useCallback, useEffect, useId, useRef, useState, type ReactNode } from "react";

import { CopyPath, useCopyRoot } from "@/components/Actions";
import { faceSrc } from "@/components/TreeBits";
import { Problem } from "@/components/ui";
import { ApiError, post, request } from "@/lib/api";
import { usePersisted } from "@/lib/hooks";
import { ShownRow, type Shown } from "@/components/Shown";
import { WherePanel } from "@/components/Where";
import { DetailsPanel, VideoPlayer, fact, useDetails } from "@/components/Details";
import { Tip } from "@/components/Tip";

type Box = [number, number, number, number];
type Face = { id: number; box: Box; key: string; name: string; source: string; group: number; stranger: boolean };
export const FILTER_TEXT = "A filter or effect changed how this photo looks (like in Snapchat or Instagram: outlines, colours, a changed face), so the person may look different here.";
type InPhoto = { file_id: number; path: string; camera?: string; kind?: "photo" | "video"; duration?: number | null; faces: Face[]; turn?: number; said?: { key: string; name: string }[]; likely?: Likely[];
  ages?: Record<string, { age?: string; before?: boolean; born: number; name?: string }>; shown?: Shown[]; width: number | null; height: number | null;
  filter?: { filtered: boolean; found: boolean; by_hand: number | null }; gps?: { from: string; error_m: number | null } | null };
type Named = { key: string; name: string; faces: number[] };
type Look = { face: { box: Box; score: number; picture: string } | null; same: { id: number; name: string } | null; like: { key: string; name: string; score: number; from_video?: boolean }[] };
type Kind = "face" | "unseen";
const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
const ADDED: Record<string, string> = { hand: "drawn by hand", maybe: "from the maybe list", unseen: "face not visible", box: "kept as drawn" };
/** A box drawn (or found by Find more faces) waiting to be looked at and named: several at once. */
type Drawn = { id: number; box: Box; kind: Kind; found?: boolean };
type More = { box: Box; score: number; picture: string };
let drawnId = 0;
const clip = (v: number) => Math.min(1, Math.max(0, v));
// A box the finder made past the photo's edge (a chin cut off) is drawn up to the edge.
const place = (b: Box) => ({ left: `${clip(b[0]) * 100}%`, top: `${clip(b[1]) * 100}%`, width: `${(clip(b[2]) - clip(b[0])) * 100}%`, height: `${(clip(b[3]) - clip(b[1])) * 100}%` });
const MOST = 8;
/** Where a box's name goes: under it, else over it when it touches the bottom, else inside it (a box as tall as
 * the photo); on the right of it for a box in the right half, so the name stays in the photo. */
const labelAt = (b: Box) => {
  const room = 0.08;
  const side = 1 - b[3] >= room ? "below" : b[1] >= room ? "above" : "inside";
  return `lab-${side}${b[0] > 0.5 ? " lab-right" : ""}`;
};
/** A box (0-1 of the picture as the file shows it) where it is once the picture is turned q quarters right. */
export const turnBox = (b: Box, q: number): Box => {
  let out = b;
  for (let i = 0; i < ((q % 4) + 4) % 4; i++) out = [1 - out[3], out[0], 1 - out[1], out[2]];
  return out;
};
const unturnBox = (b: Box, q: number): Box => turnBox(b, 4 - (((q % 4) + 4) % 4));
type Zoom = { z: number; x: number; y: number };

/** Zoom into the photo: the wheel or a pinch (about the point under it), the buttons, and a drag to move round.
 * A drag isn't a click: the face under it isn't picked. */
function useZoom(view: React.RefObject<HTMLDivElement | null>, off: boolean) {
  const [zoom, setZoom] = useState<Zoom>({ z: 1, x: 0, y: 0 });
  const touches = useRef(new Map<number, [number, number]>());
  const last = useRef<{ at: [number, number]; gap: number } | null>(null);
  const moved = useRef(false);
  const at = useCallback((factor: number, cx?: number, cy?: number) => setZoom((now) => {
    const el = view.current;
    if (!el) return now;
    const w = el.clientWidth, h = el.clientHeight;
    const z = Math.min(MOST, Math.max(1, now.z * factor));
    const px = cx ?? w / 2, py = cy ?? h / 2;
    const x = px - (px - now.x) * (z / now.z), y = py - (py - now.y) * (z / now.z);
    return { z, x: Math.min(0, Math.max(w - w * z, x)), y: Math.min(0, Math.max(h - h * z, y)) };
  }), [view]);
  const by = useCallback((dx: number, dy: number) => setZoom((now) => {
    const el = view.current;
    if (!el || now.z === 1) return now;
    const w = el.clientWidth, h = el.clientHeight;
    return { ...now, x: Math.min(0, Math.max(w - w * now.z, now.x + dx)), y: Math.min(0, Math.max(h - h * now.z, now.y + dy)) };
  }), [view]);
  useEffect(() => {
    const el = view.current;
    if (!el) return;
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      const r = el.getBoundingClientRect();
      at(Math.exp(-e.deltaY * (e.deltaMode === 1 ? 0.05 : 0.0025)), e.clientX - r.left, e.clientY - r.top);
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  }, [view, at]);
  const where = () => {
    const p = [...touches.current.values()];
    const mid: [number, number] = p.length > 1 ? [(p[0][0] + p[1][0]) / 2, (p[0][1] + p[1][1]) / 2] : p[0];
    return { at: mid, gap: p.length > 1 ? Math.hypot(p[0][0] - p[1][0], p[0][1] - p[1][1]) : 0 };
  };
  const handlers = off ? {} : {
    onPointerDown: (e: React.PointerEvent) => {
      touches.current.set(e.pointerId, [e.clientX, e.clientY]);
      moved.current = false;
      last.current = where();
    },
    onPointerMove: (e: React.PointerEvent) => {
      if (!touches.current.has(e.pointerId) || !last.current) return;
      touches.current.set(e.pointerId, [e.clientX, e.clientY]);
      const now = where(), was = last.current;
      if (!moved.current && Math.hypot(now.at[0] - was.at[0], now.at[1] - was.at[1]) < 5 && !(now.gap && was.gap && Math.abs(now.gap - was.gap) > 5)) return;
      if (!moved.current) view.current?.setPointerCapture(e.pointerId);
      moved.current = true;
      const r = view.current!.getBoundingClientRect();
      if (now.gap && was.gap) at(now.gap / was.gap, now.at[0] - r.left, now.at[1] - r.top);
      by(now.at[0] - was.at[0], now.at[1] - was.at[1]);
      last.current = now;
    },
    onPointerUp: (e: React.PointerEvent) => { touches.current.delete(e.pointerId); last.current = touches.current.size ? where() : null; },
    onPointerCancel: (e: React.PointerEvent) => { touches.current.delete(e.pointerId); last.current = null; },
    onClickCapture: (e: React.MouseEvent) => { if (moved.current) { e.stopPropagation(); e.preventDefault(); moved.current = false; } },
  };
  /** The view moved so its middle is at (fx, fy) of the photo, 0-1: the small map's click. */
  const center = useCallback((fx: number, fy: number) => setZoom((now) => {
    const el = view.current;
    if (!el || now.z === 1) return now;
    const w = el.clientWidth, h = el.clientHeight;
    const x = w / 2 - fx * w * now.z, y = h / 2 - fy * h * now.z;
    return { ...now, x: Math.min(0, Math.max(w - w * now.z, x)), y: Math.min(0, Math.max(h - h * now.z, y)) };
  }), [view]);
  return { zoom, at, fit: () => setZoom({ z: 1, x: 0, y: 0 }), center, handlers };
}

/** The whole photo a face comes from, to see who is with whom and where: each face found in it framed, the
 * one looked at in colour, with its name when known. A frame can be hidden (Faces). A click on a face says
 * who it is (search, or someone new), or that it isn't a face (a statue, a poster, the TV), or not them. A face the finder missed can be added: a box drawn round it is looked at closely,
 * and what is found is shown before anything is kept; so can someone whose face can't be seen, by name. */
type Near = { folder: string; at: number; total: number; prev: number | null; next: number | null };
type Step = { file_id: number; face_id?: number };
type Nav = { prev?: () => void; next?: () => void; bar: ReactNode; where: string; trash?: () => Promise<void> };

/** The photo view with arrows (and the arrow keys): through the photos of the page it was opened from (a
 * person's faces, to check them one after another), or through the photos of its folder, in order (an
 * event: the same people photo after photo, to name them all). The person's faces are framed in colour. */
/** A place in a few words: how sure (from GPSHPositioningError) and who said it. */
const placeShort = (g: { from: string; error_m: number | null }) => {
  const sure = g.error_m == null || g.error_m < 50 ? "exact spot" : g.error_m < 1000 ? `within ${Math.round(g.error_m)} m` : g.error_m < 5000 ? "about 1 km" : g.error_m < 50000 ? "about 5 km" : "about 50 km";
  return g.from === "set" ? `${sure}, set here` : sure;
};
const placeWords = (g: { from: string; error_m: number | null }) =>
  `${placeShort(g)}${g.from === "file" ? ", from the camera" : g.from === "sidecar" ? ", from a photo tool" : " (not in the file yet)"}`;

export function PhotoView({ fileId, faceId, mark, onClose, onChanged, list, person, onTrashed }: {
  fileId: number; faceId?: number; mark?: Box; onClose: () => void; onChanged?: () => void; list?: Step[]; person?: string;
  /** Given: a Delete button (and the Delete key) puts the photo in the trash, the next one shown; the page says it, with Undo. */
  onTrashed?: (text: string, change?: number | null) => void;
}) {
  const [mode, setMode] = usePersisted("photo:walk", "page", ["page", "folder"] as const);
  const walk = list && list.length > 1 ? mode : "folder";
  const [here, setHere] = useState<Step>({ file_id: fileId, face_id: faceId });
  const [near, setNear] = useState<Near | null>(null);
  useEffect(() => {
    setNear(null);
    request<Near>(`/photos/${here.file_id}/near`).then(setNear, () => setNear(null));
  }, [here.file_id]);
  const i = list ? list.findIndex((s) => s.file_id === here.file_id && (here.face_id === undefined || s.face_id === here.face_id)) : -1;
  let prev: (() => void) | undefined, next: (() => void) | undefined, where = "";
  // Where it was in the list: a photo gone from it (the page read again after a change: set to a place, its
  // date fixed) goes on from that place, never back to the first photo of the page.
  const lastAt = useRef(0);
  if (i >= 0) lastAt.current = i;
  if (walk === "page" && list) {
    const at = i >= 0 ? i : Math.min(lastAt.current, list.length) - 0.5;
    const before = Math.ceil(at) - 1, after = Math.floor(at) + 1;
    if (before >= 0 && list[before]) prev = () => setHere(list[before]);
    if (after < list.length && list[after]) next = () => setHere(list[after]);
    where = i >= 0 ? `${i + 1} of ${list.length} on the page` : "No longer on the page (changed): the arrows go on from where it was";
  } else if (near) {
    if (near.prev) prev = () => setHere({ file_id: near.prev! });
    if (near.next) next = () => setHere({ file_id: near.next! });
    where = `${near.at} of ${near.total} in ${near.folder.split("/").pop() || "the library"}`;
  }
  const bar = list && list.length > 1 ? (
    <label className="photo-walk"><span className="sr-only">The arrows go through</span>
      <select value={mode} onChange={(e) => setMode(e.target.value as "page" | "folder")} title="What the arrows (and ← →) go through">
        <option value="page">This page's photos</option>
        <option value="folder">Its folder</option>
      </select>
    </label>
  ) : null;
  const first = here.file_id === fileId && here.face_id === faceId;
  const trash = onTrashed ? async () => {
    const gone = here.file_id;
    const out = await post<{ what: string; change?: number | null }>("/files/trash", { files: [gone] });
    onTrashed(`${out.what}.`, out.change);
    if (next) next(); else if (prev) prev(); else onClose();
  } : undefined;
  return <OnePhoto key={`${here.file_id}:${here.face_id ?? ""}`} fileId={here.file_id} faceId={here.face_id} mark={first ? mark : undefined}
    person={person} nav={{ prev, next, bar, where, trash }} onClose={onClose} onChanged={onChanged} />;
}

function OnePhoto({ fileId, faceId, mark, onClose, onChanged, person, nav }: {
  fileId: number; faceId?: number; mark?: Box; onClose: () => void; onChanged?: () => void; person?: string; nav: Nav;
}) {
  const [data, setData] = useState<InPhoto | null>(null);
  const who = usePeople(data);
  const [problem, setProblem] = useState<string | null>(null);
  const [boxes, setBoxes] = usePersisted("photo:boxes", "on", ["on", "off"] as const);
  const [minimap, setMinimap] = usePersisted("photo:minimap", "on", ["on", "off"] as const);
  const [drawing, setDrawing] = useState<Kind | null>(null);
  // The boxes drawn, each with its own panel to name it: many people in a photo are drawn one after the other.
  const [drawnList, setDrawnList] = useState<Drawn[]>([]);
  const [foundBoxes, setFoundBoxes] = useState<Record<number, Box | null>>({});
  const [more, setMore] = useState<"asking" | More[] | null>(null);
  const drawn = drawnList.length ? drawnList : null;
  const setDrawn = (v: null) => { if (v === null) { setDrawnList([]); setFoundBoxes({}); } };
  const addDrawn = (box: Box, kind: Kind, found = false) => setDrawnList((l) => [...l, { id: ++drawnId, box, kind, found }]);
  const dropDrawn = (id: number) => { setDrawnList((l) => l.filter((d) => d.id !== id)); setFoundBoxes((f) => { const n = { ...f }; delete n[id]; return n; }); };
  const [note, setNote] = useState<string | null>(null);
  const [picked, setPicked] = useState<number | null>(null);
  const [where, setWhere] = useState(false);
  const [about, setAbout] = useState(false);
  const [hint, setHint] = useState<string | null>(null);
  const [turning, setTurning] = useState(false);
  const [shows, setShows] = useState(false);
  const [kinOpen, setKinOpen] = useState(false);
  const det = useDetails(fileId);
  const [videoRatio, setVideoRatio] = useState<number | null>(null);
  useEffect(() => {
    document.body.classList.add("no-scroll");
    return () => document.body.classList.remove("no-scroll");
  }, []);
  // Strangers in the background: the faces picked to mark not family at once (null: not picking).
  const [crowd, setCrowd] = useState<Set<number> | null>(null);
  const root = useCopyRoot();
  const view = useRef<HTMLDivElement>(null);
  const { zoom, at, fit, center, handlers } = useZoom(view, drawing !== null);
  // The photo's shape, known before the picture comes (from the index; else from the picture once it has
  // come), so the room is kept and nothing below moves when it appears.
  const [natural, setNatural] = useState<number | null>(null);
  const [shown, setShownPic] = useState(false);
  // Sharper when zoomed in: the 2560 px picture, swapped in once it has come.
  const [srcBase, setSrc] = useState(`/api/v1/files/${fileId}/thumb.jpg?big=true`);
  const sharp = zoom.z > 1.4;
  useEffect(() => {
    if (!sharp) return;
    const huge = `/api/v1/files/${fileId}/thumb.jpg?huge=true`;
    const img = new Image();
    img.onload = () => setSrc(huge);
    img.src = huge;
  }, [sharp, fileId]);
  const q = data?.turn ?? 0;
  // The picture as turned here (the server turns it; ?turn= so the browser never shows an old one).
  const src = q ? `${srcBase}&v=2&turn=${q}` : srcBase;
  const onPic = (b: Box) => place(turnBox(b, q));
  const load = useCallback(() => {
    request<InPhoto>(`/photos/${fileId}/faces`).then(setData, (e) => setProblem(said(e)));
  }, [fileId]);
  useEffect(load, [load]);
  const busy = drawing !== null || drawn !== null || more !== null || picked !== null || where || about || turning || crowd !== null;
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const typing = e.target instanceof HTMLElement && /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName);
      if ((e.key === "ArrowLeft" || e.key === "ArrowRight") && !typing && drawing === null && drawn === null && more === null) {
        e.preventDefault();
        (e.key === "ArrowLeft" ? nav.prev : nav.next)?.();
        return;
      }
      if (e.key === "Delete" && !typing && !busy && nav.trash) { e.preventDefault(); nav.trash().catch((x: unknown) => setProblem(said(x))); return; }
      if (e.key !== "Escape") return;
      if (busy) { setDrawing(null); setDrawn(null); setMore(null); setPicked(null); setWhere(false); setAbout(false); setTurning(false); setCrowd(null); } else onClose();
    };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [onClose, busy, nav, drawing, drawn, more]);
  const start = (kind: Kind) => { setPicked(null); setCrowd(null); setNote(null); setMore(null); setDrawing(drawing === kind ? null : kind); };
  const findMore = async () => {
    setPicked(null); setCrowd(null); setDrawing(null); setWhere(false); setAbout(false); setNote(null); setMore("asking");
    try { setMore(await post<More[]>(`/photos/${fileId}/faces/more`, {})); } catch (e) { setMore(null); setProblem(said(e)); }
  };
  // Faces still to name, not of anyone: the ones a crowd can be. Tiny ones next to the biggest start picked.
  const loose = (data?.faces ?? []).filter((f) => !f.name && !f.stranger && f.source !== "unseen");
  // Who is in it with how old they were that day (ages.py, from the tree), each person once.
  const aged = Object.entries(data?.ages ?? {}).filter(([, a]) => a.name);
  // By first name (Karim, 12), or the whole name when two share one.
  const firsts = aged.map(([, a]) => (a.name ?? "").split(" ")[0]);
  const agesSaid = aged.flatMap(([, a], i) => (a.age ? [`${firsts.indexOf(firsts[i]) !== firsts.lastIndexOf(firsts[i]) ? a.name : firsts[i]}, ${a.age}`] : []));
  const early = aged.flatMap(([key, a]) => (a.before ? [{ key, name: a.name ?? "", born: a.born }] : []));
  const startCrowd = () => {
    const widest = Math.max(...(data?.faces ?? []).map((f) => f.box[2] - f.box[0]), 0.0001);
    setPicked(null); setDrawing(null); setDrawn(null); setWhere(false); setNote(null);
    setCrowd(new Set(loose.filter((f) => f.id !== faceId && (f.box[2] - f.box[0]) < widest * 0.5).map((f) => f.id)));
  };
  const crowdSave = async () => {
    if (!crowd?.size) return;
    try {
      const out = await post<{ what: string }>(`/photos/${fileId}/not-family`, { faces: [...crowd] });
      setCrowd(null); setNote(`${out.what}. History can undo it.`); load(); onChanged?.();
    } catch (e) { setProblem(said(e)); }
  };
  const sayFilter = async (yes: boolean) => {
    try {
      const out = await post<{ what: string }>(`/photos/${fileId}/filter`, { filtered: yes });
      setNote(`${out.what}. History can undo it.`); load(); onChanged?.();
    } catch (e) { setProblem(said(e)); }
  };
  const takeAway = async (id: number) => {
    if (!confirm("Take this face off the photo? (It can be undone in History.)")) return;
    try {
      await post(`/faces/${id}/remove`, {});
      setNote("Taken off the photo. History can undo it.");
      load();
      onChanged?.();
    } catch (e) { setProblem(said(e)); }
  };
  const others = faceId === undefined ? 0 : data?.faces.filter((f) => f.id !== faceId).length ?? 0;
  // The picture's own shape wins once it has come (the index may not know how it is turned).
  const ratio = natural ?? (data?.width && data?.height ? data.width / data.height : null);
  const video = data?.kind === "video";
  const name = data ? data.path.split("/").pop() ?? data.path : "";
  const folder = data ? data.path.split("/").slice(0, -1).join("/") : "";
  const taken = fact(det.data, "File", "Taken");
  const size = fact(det.data, data?.kind === "video" ? "Frame" : "Picture", "Resolution");
  const camera = fact(det.data, "Camera", "Camera");
  const length = fact(det.data, "Video", "Length");
  const open = (panel: "where" | "about" | "turn" | "shows" | "kin") => {
    setPicked(null); setCrowd(null); setDrawing(null); setDrawn(null); setMore(null);
    setWhere(panel === "where" ? !where : false); setAbout(panel === "about" ? !about : false); setTurning(panel === "turn" ? !turning : false);
    setShows(panel === "shows" ? !shows : false); setKinOpen(panel === "kin" ? !kinOpen : false);
  };
  const places = data?.shown ?? [];
  const turnBy = async (quarters: number) => {
    try {
      const out = await post<{ what: string }>("/files/turn", { files: [fileId], quarters, relative: true });
      setTurning(false); setNote(`${out.what}. Shown so now; written into the file in step 7. History can undo it.`); load(); onChanged?.();
    } catch (e) { setProblem(said(e)); }
  };
  // The size: as wide as the window allows, as high as the room under the top bar (see .lb-media in index.css).
  const sized = (r: number) => ({ "--r": r, aspectRatio: String(r) }) as React.CSSProperties;
  return (
    <div className="lightbox" role="dialog" aria-modal="true" aria-label={video ? "The video" : "The whole photo"} onClick={() => { if (!busy) onClose(); }}>
      <div className="lb-top" onClick={(e) => e.stopPropagation()}>
        <button className="lb-close" aria-label="Close" title="Close (Escape)" onClick={onClose}><X size={20} /></button>
        <span className="lb-where">{nav.where}</span>
        {nav.bar}
      </div>
      <figure onClick={(e) => e.stopPropagation()}>
        <div className="lb-stage">
        {video ? <VideoPlayer fileId={fileId} ratio={videoRatio ?? (data?.width && data?.height ? data.width / data.height : null)} onRatio={setVideoRatio} /> : (
        <div ref={view} className={`photo-zoom${zoom.z > 1 ? " zoomed" : ""}`} {...handlers}>
        <div className="photo-frame" style={{ transform: `translate(${zoom.x}px, ${zoom.y}px) scale(${zoom.z})`, "--z": zoom.z } as React.CSSProperties}>
          {data || natural ? <img src={src} alt="The whole photo" draggable={false} className={`lb-media${shown ? "" : " loading"}`}
            style={ratio ? sized(ratio) : undefined}
            onLoad={(e) => { const i = e.currentTarget; if (i.naturalWidth && i.naturalHeight) setNatural(i.naturalWidth / i.naturalHeight); setShownPic(true); }} />
            : <span className="photo-wait lb-media" style={sized(1.5)} aria-hidden />}
          {boxes === "on" && data?.faces.map((f) => {
            const mine = f.id === faceId || (!!person && f.key === person);
            const ageHere = f.name ? data.ages?.[f.key]?.age : undefined;
            const label = f.name ? (ageHere ? `${f.name}, ${ageHere}` : f.name) : (f.stranger ? "not family" : mine ? "this face" : "?");
            const cls = `face-box ${labelAt(turnBox(f.box, q))}${mine ? " mine" : ""}${f.source === "unseen" ? " unseen" : ""}${f.stranger ? " stranger" : ""}${crowd?.has(f.id) ? " crowd-on" : ""}${crowd && !crowd.has(f.id) ? " crowd-off" : ""}`;
            const added = ADDED[f.source] ? ` (added: ${ADDED[f.source]})` : "";
            return (
              <span key={f.id} className={`face-box-wrap${picked === f.id ? " picked" : ""}`} style={onPic(f.box)}>
                <button type="button" className={cls} disabled={drawing !== null || drawn !== null}
                  onClick={() => {
                    if (crowd) {
                      if (f.name || f.stranger || f.source === "unseen") return;
                      const next = new Set(crowd);
                      if (next.has(f.id)) next.delete(f.id); else next.add(f.id);
                      setCrowd(next);
                      return;
                    }
                    setNote(null); setWhere(false); setAbout(false); setPicked(picked === f.id ? null : f.id);
                  }}
                  title={(f.name ? `${f.name}: name it, or not them` : "Who is it? Name it, or not a face") + added}><span>{label}</span></button>
                {f.source && !busy && <button className="face-box-x" aria-label="Take this face off the photo" title="Take this face off the photo" onClick={() => takeAway(f.id)}><X size={12} /></button>}
              </span>
            );
          })}
          {drawing && <DrawLayer kind={drawing} onDrawn={(box) => addDrawn(unturnBox(box, q), drawing)} />}
          {drawnList.map((d, i) => <span key={d.id} className="face-box drawn" style={onPic(d.box)}><span className="drawn-n">{i + 1}</span></span>)}
          {Object.values(foundBoxes).filter((b): b is Box => !!b).map((b, i) => <span key={i} className="face-box found" style={onPic(b)} />)}
          {Array.isArray(more) && more.map((m, i) => <span key={`m${i}`} className="face-box maybe" style={onPic(m.box)} title={`Maybe a face (${Math.round(m.score * 100)}% sure)`} />)}
          {mark && <span className="face-box maybe" style={onPic(mark)} title="The maybe face" />}
        </div>
          <span className="zoom-tools" onPointerDown={(e) => e.stopPropagation()}>
            <button className="icon-btn" aria-label="Zoom in" title="Zoom in (or the wheel, or a pinch)" onClick={() => at(1.6)} disabled={zoom.z >= MOST}><Plus size={16} /></button>
            <button className="icon-btn" aria-label="Zoom out" title="Zoom out" onClick={() => at(1 / 1.6)} disabled={zoom.z <= 1}><Minus size={16} /></button>
            {zoom.z > 1 && <button className="icon-btn" aria-label="The whole photo" title="Back to the whole photo" onClick={fit}><Maximize size={16} /></button>}
            {zoom.z > 1 && <button className={`icon-btn${minimap === "on" ? " on" : ""}`} aria-pressed={minimap === "on"} aria-label="The small map of where you are"
              title={minimap === "on" ? "Hide the small map of where you are" : "Show a small map of where you are"} onClick={() => setMinimap(minimap === "on" ? "off" : "on")}><MapIcon size={16} /></button>}
            {zoom.z > 1 && <span className="zoom-at">{Math.round(zoom.z * 100)}%</span>}
          </span>
          {zoom.z > 1 && ratio && minimap === "on" && <ZoomMap fileId={fileId} turn={q} ratio={ratio} zoom={zoom} onAt={center}
            size={[view.current?.clientWidth || 1, view.current?.clientHeight || 1]} />}
        </div>)}
        {nav.prev && <button className="nav prev" aria-label="The one before" title="The one before (←)" onClick={nav.prev}><ChevronLeft size={24} /></button>}
        {nav.next && <button className="nav next" aria-label="The one after" title="The one after (→)" onClick={nav.next}><ChevronRight size={24} /></button>}
        </div>
        <div className="lb-info">
          <div className="lb-name">
            {!data ? <span className="text-wait" style={{ width: 280 }} aria-hidden /> : <>
              <b className="lb-title" title={root ? `${root}/${data.path}` : data.path}>{name}</b>
              <a className="sub lb-folder" href={`#/photos?folder=${encodeURIComponent(folder).replace(/%2F/g, "/")}`} onClick={() => onClose()}
                title={`See every photo and video of this folder: ${folder || "the library's top"}`}><Folder size={13} aria-hidden /><span>{folder ? folder.split("/").join(" › ") : "the library's top"}</span></a>
              <CopyPath path={data.path} root={root} />
            </>}
          </div>
          {data && (
            <ul className="lb-facts" aria-label="In short">
              <li><Calendar size={14} aria-hidden />{taken ?? (det.data ? "no date" : "…")}</li>
              <li><button className={`lb-fact${data.gps ? "" : " missing"}`} onClick={() => open("where")} aria-expanded={where}
                title={data.gps ? `Where it was taken: ${placeWords(data.gps)}` : "Nothing says where it was taken: add it"}>
                <MapPin size={14} aria-hidden />{data.gps ? placeShort(data.gps) : "No place · add it"}</button></li>
              {video ? <li><Film size={14} aria-hidden />{[length, size?.split(" pixels")[0]].filter(Boolean).join(" · ") || "video"}</li>
                : size && <li><Frame size={14} aria-hidden />{size.split(" (")[0].replace(" pixels", "")}</li>}
              {camera && <li className="lb-fact-link"><a href={`#/devices/${encodeURIComponent(data.camera ?? camera)}`} target="_blank" rel="noopener"
                title="What this camera or phone is, and every photo and video it took (a new tab)"><Camera size={14} aria-hidden />{camera}</a></li>}
              {(data.said ?? []).map((p) => <li key={p.key} className="lb-fact-link"><a href={`#/people/${p.key}`} title="Said to be in it, no box round the face">
                <UserRound size={14} aria-hidden />{p.name || "someone"}</a></li>)}
              {!video && <li><ScanFace size={14} aria-hidden />{data.faces.length === 1 ? "1 face" : `${data.faces.length} faces`}{others ? `, ${others} besides this one` : ""}</li>}
              {agesSaid.length > 0 && <li title="How old they were that day, from their birth date in the family tree"><Cake size={14} aria-hidden />{agesSaid.join(" · ")}</li>}
              {early.map((p) => <li key={p.key} className="warn" title="The family tree says they were born later: the date or the name is wrong">
                <CircleAlert size={14} aria-hidden />{p.name} not born yet ({p.born}): the date or the name is wrong</li>)}
              {data.filter?.filtered && <li className="warn"><Sparkles size={14} aria-hidden />filter or effect</li>}
            </ul>
          )}
          {data && video && !!data.likely?.length && <VideoLikelyChips fileId={data.file_id} likely={data.likely} onDone={() => { load(); onChanged?.(); }} />}
          {data && video && <VideoFaces fileId={data.file_id} Picker={VideoWhoPicker} keyOf={keyOf} onSaved={(text) => { setNote(text); load(); onChanged?.(); }} />}
          <div className="lb-tools" role="toolbar" aria-label="What to do with it"
            onPointerOver={(e) => { if (e.pointerType === "mouse") setHint((e.target as HTMLElement).closest("button[title]")?.getAttribute("title") ?? null); }}
            onPointerLeave={() => setHint(null)}
            onFocus={(e) => setHint((e.target as HTMLElement).closest("button[title]")?.getAttribute("title") ?? null)} onBlur={() => setHint(null)}>
            {data && <button className={`btn small${where ? " primary" : ""}`} onClick={() => open("where")} aria-expanded={where}
              title="Where it was taken: the point, how sure, a map; or add or change it"><MapPin size={15} aria-hidden />Place</button>}
            {!video && data && <button className={`btn small${turning ? " primary" : ""}`} onClick={() => open("turn")} aria-expanded={turning}
              title="Turn it to stand upright: the four ways are shown to pick from"><RotateCw size={15} aria-hidden />Turn{q ? " (turned here)" : ""}</button>}
            <button className={`btn small${about ? " primary" : ""}`} onClick={() => open("about")} aria-expanded={about}
              title="Everything technical: size, resolution, camera and its settings, video and sound, and how the camera was held"><Info size={15} aria-hidden />Details</button>
            {data && <button className={`btn small${shows ? " primary" : ""}`} onClick={() => open("shows")} aria-expanded={shows}
              title="A place the photo shows (a monument, a building, a beach), wherever it was taken from: not where it was taken (that is Place)">
              <Landmark size={15} aria-hidden /><span className="lb-tool-name">{places.length ? `Shows ${places[0].name}${places.length > 1 ? ` +${places.length - 1}` : ""}` : "What it shows"}</span></button>}
            {who.linked.length >= 2 && <button className={`btn small${kinOpen ? " primary" : ""}`} onClick={() => open("kin")} aria-expanded={kinOpen}
              title="Who each one is in the family tree and how the tree links them; say or change how two are related">
              <Network size={15} aria-hidden />Relations{who.kin.length ? ` (${who.kin.length})` : ""}</button>}
            {nav.trash && data && <button className="btn small" onClick={() => nav.trash?.().catch((x: unknown) => setProblem(said(x)))}
              title="Put it in the trash (Delete): shown nowhere at once, Undo puts it back; the file stays on disk until you empty the trash and step 7 deletes it"><Trash2 size={15} aria-hidden />Delete</button>}
            {!video && <>
              <button className={`btn small${drawing === "face" ? " primary" : ""}`} onClick={() => start("face")} aria-pressed={drawing === "face"}
                title="A face that wasn't found: draw a box round it"><ScanFace size={15} aria-hidden />Add a face</button>
              <button className={`btn small${more !== null ? " primary" : ""}`} onClick={() => (more !== null ? setMore(null) : findMore())} aria-pressed={more !== null}
                title="Look at the whole photo again, taking less sure faces and small ones at the back: you pick which to add"><Search size={15} aria-hidden />Find more faces</button>
              <button className={`btn small${drawing === "unseen" ? " primary" : ""}`} onClick={() => start("unseen")} aria-pressed={drawing === "unseen"}
                title="Someone whose face can't be seen (back turned, covered, blurred): draw a box round their head, where the face would be, and say who it is"><EyeOff size={15} aria-hidden />Someone unseen</button>
              {loose.length >= 2 && <button className={`btn small${crowd ? " primary" : ""}`} onClick={() => (crowd ? setCrowd(null) : startCrowd())} aria-pressed={crowd !== null}
                title="Mark many faces at once as strangers in the background (not family): you see and change the choice first"><Users size={15} aria-hidden />Strangers…</button>}
              <button className={`btn small toggle${boxes === "on" ? " on" : ""}`} aria-pressed={boxes === "on"} onClick={() => setBoxes(boxes === "on" ? "off" : "on")}
                title="A frame round each face found, with its name"><Frame size={15} aria-hidden />Frames</button>
              {data && <span className="lb-toggle">
                <button className={`btn small toggle${data.filter?.filtered ? " on" : ""}`} aria-pressed={!!data.filter?.filtered} onClick={() => sayFilter(!data.filter?.filtered)}>
                  <Sparkles size={15} aria-hidden />Filter or effect{data.filter?.filtered && data.filter.by_hand === null ? " (found)" : ""}</button>
                <Tip text={<>{FILTER_TEXT} Pressed: it has one{data.filter?.filtered && data.filter.by_hand === null ? " (the computer found it; press to say it hasn't)" : ""}. History can undo it.</>} label="Filter or effect" />
              </span>}
            </>}
          </div>
          {drawing && <p className="photo-hint">{drawing === "face" ? "Drag a box round each face, one after the other: roughly is enough, each is looked at closely and shown below to name." : "Drag a box round the head of each person whose face can't be seen (where the face would be, even from behind), then say who each is. Only the body shows? A box round what shows of them."}
            {" "}<button type="button" className="btn small" onClick={() => setDrawing(null)}><Check size={14} aria-hidden />Done drawing</button></p>}
          {hint && !drawing ? <p className="lb-hint sub lb-hint-tool" role="status"><Info size={13} aria-hidden /> {hint}</p>
            : !video && data && data.faces.length > 0 && !busy && <p className="lb-hint sub">Tap a face to name it, or to say it isn&apos;t one. Pinch or scroll to zoom.</p>}
        {!drawing && <PeopleStrip people={who.people} open={kinOpen} onOpen={() => open("kin")} />}
        {more === "asking" && <div className="add-face" aria-busy="true"><b>Looking at the whole photo again…</b> <span className="sub">Less sure faces, and small ones at the back.</span></div>}
        {Array.isArray(more) && (
          <div className="add-face more-faces" role="region" aria-label="Faces that may have been missed">
            <p><b>{more.length ? `${more.length} more ${more.length === 1 ? "face" : "faces"} maybe` : "No other face found."}</b>
              <span className="sub"> {more.length ? "Dotted on the photo. Add the ones that are faces: each is then looked at closely and named below." : "Draw a box round one the finder can't see (Add a face)."}</span></p>
            {more.length > 0 && <ul className="more-list">
              {more.map((m, i) => (
                <li key={i}>
                  <button type="button" className="more-pick" onClick={() => { addDrawn(m.box, "face", true); setMore(more.filter((_, j) => j !== i)); }} title="Add it">
                    <img src={m.picture} alt={`Maybe a face, ${Math.round(m.score * 100)}% sure`} width={72} height={72} /><span className="sub">{Math.round(m.score * 100)}%</span></button>
                </li>
              ))}
            </ul>}
            <span className="add-face-do">
              {more.length > 1 && <button className="btn small primary" onClick={() => { more.forEach((m) => addDrawn(m.box, "face", true)); setMore([]); }}><Plus size={14} aria-hidden />Add all {more.length}</button>}
              <button className="btn small ghost" onClick={() => setMore(null)}>Close</button>
            </span>
          </div>
        )}
        {drawnList.length > 1 && <p className="sub drawn-head">{drawnList.length} boxes to save: each below, numbered as on the photo.</p>}
        {drawnList.map((d, i) => <AddPanel key={d.id} n={drawnList.length > 1 ? i + 1 : undefined} fileId={fileId} box={d.box} kind={d.kind}
          onFound={(b) => setFoundBoxes((f) => ({ ...f, [d.id]: b }))}
          onAgain={() => { dropDrawn(d.id); setDrawing(d.kind); }} onCancel={() => dropDrawn(d.id)}
          onSaved={(text) => { dropDrawn(d.id); setNote(text); load(); onChanged?.(); }} />)}
        {crowd && (
          <div className="add-face crowd-bar" role="region" aria-label="Strangers in the background">
            <p><b>{crowd.size === 0 ? "No face picked" : `${crowd.size} ${crowd.size === 1 ? "face" : "faces"} will be marked Not family`}</b>
              <span className="sub"> (orange on the photo). Click a face to leave it out or put it in; named faces are never included. The small faces start picked.</span></p>
            <span className="add-face-do">
              <button className="btn primary small" onClick={crowdSave} disabled={!crowd.size}><Check size={14} aria-hidden />Confirm</button>
              {crowd.size < loose.length && <button className="btn small" onClick={() => setCrowd(new Set(loose.map((f) => f.id)))}>Pick all ({loose.length})</button>}
              {crowd.size > 0 && <button className="btn small" onClick={() => setCrowd(new Set())}>Clear selection</button>}
              <button className="btn small ghost" onClick={() => setCrowd(null)}>Cancel</button>
            </span>
          </div>
        )}
        {where && <WherePanel fileId={fileId} onClose={() => setWhere(false)} onSaved={(text) => { setWhere(false); setNote(text); load(); onChanged?.(); }} />}
        {about && <DetailsPanel fileId={fileId} onClose={() => setAbout(false)} />}
        {turning && (
          <div className="add-face turn-panel" role="region" aria-label="Turn it">
            <p><b>Which way stands upright?</b> <span className="sub">Pick one: it is shown so everywhere at once, and the file's orientation tag is
              written in step 7 (the pixels are never changed). {q ? "It is turned here already: the first is how it is now." : ""}</span></p>
            <ul className="turn-choices">
              {[0, 1, 2, 3].map((k) => (
                <li key={k}>
                  <button type="button" className={`turn-choice${k === 0 ? " now" : ""}`} onClick={() => (k === 0 ? setTurning(false) : turnBy(k))}
                    aria-label={["As it is now", "A quarter right", "Upside down", "A quarter left"][k]}>
                    <span className="turn-pic"><img src={`/api/v1/files/${fileId}/thumb.jpg?big=true${q ? `&v=2&turn=${q}` : ""}`} alt="" style={{ transform: `rotate(${k * 90}deg)` }} /></span>
                    <span className="sub">{["As it is", "↻ Right", "Upside down", "↺ Left"][k]}</span>
                  </button>
                </li>
              ))}
            </ul>
            {q > 0 && <button type="button" className="btn small ghost" onClick={() => turnBy(4 - q)}><RotateCcw size={14} aria-hidden />Back as the file has it</button>}
          </div>
        )}
        {picked !== null && data?.faces.find((f) => f.id === picked) && <FacePanel key={picked} face={data.faces.find((f) => f.id === picked)!}
          onCancel={() => setPicked(null)}
          onSaved={(text) => { setPicked(null); setNote(text); load(); onChanged?.(); }} />}
        {kinOpen && <RelationsPanel who={who} onClose={() => setKinOpen(false)} onSaved={(text) => setNote(text)} />}
        {shows && data && <ShownRow fileId={fileId} shown={places} onClose={() => setShows(false)} onChanged={(text) => { setNote(text); load(); onChanged?.(); }} />}
        {note && <p className="photo-note" role="status"><Check size={14} aria-hidden />{note}<button className="icon-btn" aria-label="Close" onClick={() => setNote(null)}><X size={14} /></button></p>}
        {problem && <Problem text={problem} />}
        </div>
      </figure>
    </div>
  );
}

/** Where the view is on the photo, zoomed in: the whole photo small, the part seen framed. A click or a drag
 * on it moves there. */
function ZoomMap({ fileId, turn, ratio, zoom, onAt, size }: { fileId: number; turn: number; ratio: number; zoom: Zoom; onAt: (fx: number, fy: number) => void; size: [number, number] }) {
  const box = useRef<HTMLDivElement>(null);
  const [dragging, setDragging] = useState(false);
  // At most 120 px on its long side; in the corner away from where you look (looking bottom right, it sits
  // top left), so it never hides what you zoomed in to see. See-through until the pointer is on it.
  const long = 120, w = ratio >= 1 ? long : Math.round(long * ratio), h = Math.round(w / ratio);
  const v = { left: (100 * -zoom.x) / (size[0] * zoom.z), top: (100 * -zoom.y) / (size[1] * zoom.z) };
  const mid = { x: v.left + 50 / zoom.z, y: v.top + 50 / zoom.z };
  const [corner, setCorner] = useState({ right: true, bottom: true });
  if (!dragging && (corner.right !== mid.x <= 50 || corner.bottom !== mid.y <= 50)) setCorner({ right: mid.x <= 50, bottom: mid.y <= 50 });
  const go = (e: React.PointerEvent) => {
    const r = box.current!.getBoundingClientRect();
    onAt(Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (e.clientY - r.top) / r.height)));
  };
  return (
    <div ref={box} className="zoom-map" style={{ width: w, height: h, ...(corner.right ? { right: 8 } : { left: 8 }), ...(corner.bottom ? { bottom: 8 } : { top: corner.right ? 8 : 52 }) }} aria-label="Where you are on the photo" role="img"
      onPointerDown={(e) => { e.stopPropagation(); try { box.current?.setPointerCapture(e.pointerId); } catch { /* not a live pointer */ } setDragging(true); go(e); }}
      onPointerMove={(e) => { e.stopPropagation(); if (dragging) go(e); }}
      onPointerUp={(e) => { e.stopPropagation(); setDragging(false); }} onClickCapture={(e) => e.stopPropagation()}>
      <img src={`/api/v1/files/${fileId}/thumb.jpg?big=true${turn ? `&v=2&turn=${turn}` : ""}`} alt="" draggable={false} width={w} height={h} />
      <span className="zoom-view" style={{ left: `${v.left}%`, top: `${v.top}%`, width: `${100 / zoom.z}%`, height: `${100 / zoom.z}%` }} />
    </div>
  );
}

function DrawLayer({ kind, onDrawn }: { kind: Kind; onDrawn: (box: Box) => void }) {
  const layer = useRef<HTMLDivElement>(null);
  const [start, setStart] = useState<[number, number] | null>(null);
  const [now, setNow] = useState<[number, number] | null>(null);
  const at = (e: React.PointerEvent): [number, number] => {
    const r = layer.current!.getBoundingClientRect();
    return [Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (e.clientY - r.top) / r.height))];
  };
  const box: Box | null = start && now ? [Math.min(start[0], now[0]), Math.min(start[1], now[1]), Math.max(start[0], now[0]), Math.max(start[1], now[1])] : null;
  return (
    <div ref={layer} className={`draw-layer ${kind}`} aria-label="Drag a box on the photo"
      onPointerDown={(e) => { e.preventDefault(); layer.current?.setPointerCapture(e.pointerId); const p = at(e); setStart(p); setNow(p); }}
      onPointerMove={(e) => { if (start) setNow(at(e)); }}
      onPointerUp={() => {
        if (box && box[2] - box[0] > 0.01 && box[3] - box[1] > 0.01) onDrawn(box);
        setStart(null); setNow(null);
      }}>
      {box && <span className="face-box drawn" style={place(box)} />}
    </div>
  );
}

function AddPanel({ n, fileId, box, kind, onFound, onAgain, onCancel, onSaved }: {
  n?: number; fileId: number; box: Box; kind: Kind; onFound: (b: Box | null) => void; onAgain: () => void; onCancel: () => void; onSaved: (text: string) => void;
}) {
  const [asDrawn, setAsDrawn] = useState(false);
  const [look, setLook] = useState<Look | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [named, setNamed] = useState<Named[] | null>(null);
  const [who, setWho] = useState<Who | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    request<{ people: Named[] }>("/people").then((d) => setNamed(d.people.filter((p) => p.name)), () => setNamed([]));
    if (kind === "face") post<Look>(`/photos/${fileId}/faces/look`, { box }).then((l) => { setLook(l); onFound(l.face && !l.same ? l.face.box : null); }, (e) => setProblem(said(e)));
  }, [fileId, box, kind]); // eslint-disable-line react-hooks/exhaustive-deps
  const save = async () => {
    setBusy(true);
    try {
      const key = who ? await keyOf(who) : undefined;
      await post(`/photos/${fileId}/faces`, { box, kind: asDrawn ? "box" : kind, person: key, name: who && !key ? who.name : undefined });
      onSaved(`${kind === "face" ? (asDrawn ? "Face kept as drawn" : "Face added") : "Added"}${who ? `: ${who.name}` : ""}. History can undo it.`);
    } catch (e) { setProblem(said(e)); setBusy(false); }
  };
  const found = look?.face;
  const ready = kind === "unseen" ? !!who : asDrawn || (!!found && !look?.same);
  return (
    <div className="add-face" role="region" aria-label={kind === "face" ? "The face found in the box" : "Who is in the box"}>
      {n !== undefined && <span className="drawn-n in-panel" aria-label={`Box ${n}`}>{n}</span>}
      {kind === "face" && !look && !problem && (
        <div className="add-face-found" aria-busy="true">
          <span className="face-wait" aria-hidden />
          <div><b>Looking closely at the box…</b><p className="sub">The face in it is found, then shown here before anything is kept.</p></div>
        </div>
      )}
      {kind === "face" && look && !found && (
        <div className="add-face-none">
          <p><b>The finder sees no face in that box</b> <span className="sub">(even looked at closely, shrunk, and taking unsure faces). It happens with a face very close,
            very blurred, or half hidden by a scarf or a hand.</span></p>
          <label className="check-row"><input type="checkbox" checked={asDrawn} onChange={(e) => setAsDrawn(e.target.checked)} />
            Keep my box as the face <span className="sub">: it is named like any face, but not grouped with faces like it (nothing to compare)</span></label>
        </div>
      )}
      {kind === "face" && look?.same && <p><b>That face is there already</b>{look.same.name ? `: ${look.same.name}` : " (not named yet)"}. <span className="sub">Nothing to add.</span></p>}
      {found && !look?.same && (
        <div className="add-face-found">
          <img src={found.picture} alt="The face found" width={96} height={96} />
          <div>
            <b>This face was found in the box</b> <span className="sub">(framed in green on the photo).</span>
            <p className="sub">The finder is {Math.round(found.score * 100)}% sure of it; by itself it keeps faces from 50%. Not the right face? Draw again.</p>
          </div>
        </div>
      )}
      {(kind === "unseen" || asDrawn || (found && !look?.same)) && <WhoPicker named={named} like={kind === "unseen" ? undefined : look?.like ?? []} who={who} setWho={setWho} required={kind === "unseen"} />}
      {kind === "face" && !look && !problem && <div className="pick-wait" aria-hidden />}
      {problem && <Problem text={problem} />}
      <div className="add-face-do">
        <button className="btn primary small" onClick={save} disabled={!ready || busy}><Plus size={14} aria-hidden />{busy ? "Saving…" : who ? `Save as ${who.name}` : "Save the face"}</button>
        <button className="btn small" onClick={onAgain} disabled={busy}><RotateCcw size={14} aria-hidden />Draw again</button>
        <button className="btn small ghost" onClick={onCancel} disabled={busy}>Cancel</button>
      </div>
    </div>
  );
}

type Done = { key: string; change: number | null; what: string };
const MATES = 23;  // the other faces of a group shown with a face (three rows)

/** A face of the photo: who it is (only this face, or its whole group), or not them, or not a face at all. */
function FacePanel({ face, onCancel, onSaved }: { face: Face; onCancel: () => void; onSaved: (text: string) => void }) {
  const [named, setNamed] = useState<Named[] | null>(null);
  const [like, setLike] = useState<Look["like"] | null>(null);
  const [who, setWho] = useState<Who | null>(null);
  const [whole, setWhole] = useState(false);
  const [mates, setMates] = useState<{ id: number; path: string | null }[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const here = useRef<HTMLDivElement>(null);
  useEffect(() => { here.current?.scrollIntoView({ block: "nearest", behavior: "smooth" }); }, []);
  useEffect(() => {
    request<{ people: Named[] }>("/people").then((d) => setNamed(d.people.filter((p) => p.name)), () => setNamed([]));
    request<Look["like"]>(`/faces/${face.id}/like`).then(setLike, () => setLike([]));
  }, [face.id]);
  const group = face.key.startsWith("g") && face.group > 1 ? face.group : 0;
  useEffect(() => {
    if (!group) return;
    request<{ faces: { id: number; path: string | null }[] }>(`/people/${face.key}?offset=0&limit=${MATES + 1}`)
      .then((d) => setMates(d.faces.filter((f) => f.id !== face.id).slice(0, MATES)), () => setMates([]));
  }, [face.key, face.id, group]);
  const act = async (work: () => Promise<Done>) => {
    setBusy(true); setProblem(null);
    try {
      const out = await work();
      onSaved(`${out.what || "Done"}. History can undo it.`);
    } catch (e) { setProblem(said(e)); setBusy(false); }
  };
  const save = () => act(async () => {
    if (!who) throw new Error();
    const key = await keyOf(who);
    if (whole && group) {
      return key
        ? post<Done>("/people-merge", { keys: [face.key, key], into: key })
        : request<Done>(`/people/${face.key}`, { method: "PUT", body: JSON.stringify({ name: who.name })});
    }
    return post<Done>(`/faces/${face.id}/who`, key ? { person: key } : { name: who.name });
  });
  const all = whole && group > 0;
  const notFace = () => act(() => post<Done>(`/faces/${face.id}/remove`, { group: all }));
  const notFamily = () => act(() => post<Done>(`/faces/${face.id}/not-family`, { group: all }));
  const notThem = () => act(() => post<Done>(`/people/${face.key}/remove`, { faces: [face.id] }));
  return (
    <div ref={here} className="add-face" role="region" aria-label="This face">
      <div className="add-face-found">
        <img src={faceSrc(face.id)} alt="The face" width={96} height={96} />
        <div>
          <b>{face.name ? face.name : face.stranger ? "Not family" : "Not named yet"}</b>
          <p className="sub">{face.name ? "Not them? Say who it is, or Not " + face.name + "."
            : face.stranger ? "Someone in the background: not among the faces to name. Know them after all? Say who it is."
            : group ? `In a group of ${group} faces alike, not named yet.` : "In no group yet."}</p>
          {face.key && !face.stranger && <a className="btn small ghost" href={`#/people/${face.key}`} target="_blank" rel="noopener"
            title="Opens in a new tab"><ExternalLink size={14} aria-hidden />{face.name ? `Open ${face.name}` : "Open its group"}</a>}
        </div>
      </div>
      <WhoPicker named={named} like={like} who={who} setWho={setWho} required />
      {group > 0 && (
        <div className={`add-face-group${whole ? " on" : ""}`}>
          <fieldset className="add-face-scope">
            <legend className="sub">What you choose below is for</legend>
            <label><input type="radio" checked={!whole} onChange={() => setWhole(false)} />Only this face</label>
            <label><input type="radio" checked={whole} onChange={() => setWhole(true)} />This face and the {group - 1} {group - 1 === 1 ? "other" : "others"} of its group, below</label>
          </fieldset>
          <div className="mates" aria-label="The other faces of its group">
            {Array.from({ length: Math.min(group - 1, MATES) }, (_, i) => {
              const m = mates?.[i];
              return m ? <img key={m.id} src={faceSrc(m.id)} alt="" width={56} height={56} title={m.path ?? ""} loading="lazy" />
                : <span key={`w${i}`} className="mate-wait" aria-hidden />;
            })}
            {group - 1 > MATES && <a className="mates-more" href={`#/people/${face.key}`} target="_blank" rel="noopener">+{group - 1 - MATES} more</a>}
          </div>
        </div>
      )}
      {problem && <Problem text={problem} />}
      <div className="add-face-do">
        <button className="btn primary small" onClick={save} disabled={!who || busy}><Check size={14} aria-hidden />{busy ? "Saving…" : who ? `It is ${who.name}${all ? ` (${group} faces)` : ""}` : "Pick who it is"}</button>
        {face.name && <button className="btn small" onClick={notThem} disabled={busy} title={`This face isn't ${face.name}: taken from them, and not suggested to them again`}><UserX size={14} aria-hidden />Not {face.name}</button>}
        {!face.stranger && <button className="btn small" onClick={notFamily} disabled={busy} title="Someone not of the family, in the background: kept as a face, but not among the faces to name, and given to no one"><UserMinus size={14} aria-hidden />Not family{all ? ` (${group} faces)` : ""}</button>}
        <button className="btn small" onClick={notFace} disabled={busy} title="Not a face, or no one who was there: a statue, a poster or painting, someone on TV, an animal. It goes from the photo and the groups."><ImageOff size={14} aria-hidden />Not a person here{all ? ` (${group} faces)` : ""}</button>
        <button className="btn small ghost" onClick={onCancel} disabled={busy}>Cancel</button>
      </div>
    </div>
  );
}

/** The people named in the photo: each one's face (in this photo), name and who they are in the family tree,
 * and how the tree links them (fetched again by `reload`, after a change). */
const RelateDialog = lazy(() => import("@/components/Relate"));
type Kin = { a: string; b: string; word: string; text: string };
/** Pairs that say one thing together (Karim, Salma and Lina are siblings): pairs are indexes in the kin list. */
type KinGroup = { text: string; ids: string[]; pairs: number[] };
type InPerson = { key: string; name: string; face?: number; tree?: TreeName };
function usePeople(data: InPhoto | null) {
  const tree = useTreeNames(data);
  const byKey = new Map(tree.filter((t) => t.key).map((t) => [t.key!, t]));
  const seen = new Map<string, InPerson>();
  for (const f of data?.faces ?? []) if (f.name && f.key && !f.stranger && !seen.has(f.key)) seen.set(f.key, { key: f.key, name: f.name, face: f.id });
  for (const x of data?.said ?? []) if (x.name && !seen.has(x.key)) seen.set(x.key, { key: x.key, name: x.name });
  const people = [...seen.values()].map((p) => ({ ...p, tree: byKey.get(p.key) }));
  const linked = people.filter((p) => p.tree);
  const ids = linked.map((p) => p.tree!.id).join(",");
  const [kin, setKin] = useState<Kin[]>([]);
  const [groups, setGroups] = useState<KinGroup[]>([]);
  const [again, setAgain] = useState(0);
  useEffect(() => {
    setKin([]); setGroups([]);
    if (linked.length < 2) return;
    request<{ kin: Kin[]; groups?: KinGroup[] }>(`/tree-kin?ids=${encodeURIComponent(ids)}`)
      .then((d) => { setKin(d.kin); setGroups(d.groups ?? []); }, () => { setKin([]); setGroups([]); });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ids, again]);
  return { people, linked, kin, groups, reload: () => setAgain((n) => n + 1) };
}
type People = ReturnType<typeof usePeople>;

function faceOf(p: { face?: number; name: string } | undefined, size = 40) {
  return p?.face !== undefined
    ? <img className="itp-face" src={faceSrc(p.face)} alt="" width={size} height={size} />
    : <span className="itp-face itp-none" style={{ width: size, height: size }} aria-hidden>{p?.name.slice(0, 1)}</span>;
}

/** Who is in the photo, always shown under the tools: a face and a name each; a tap opens the People panel. */
function PeopleStrip({ people, open, onOpen }: { people: People["people"]; open: boolean; onOpen: () => void }) {
  if (!people.length) return null;
  return (
    <div className="itp-strip" aria-label="Who is in it">
      <ul>{people.map((p) => (
        <li key={p.key}>
          <button type="button" className={`itp-chip${open ? " on" : ""}`} onClick={onOpen} aria-expanded={open}
            title={p.tree?.about ? `${p.name}: ${p.tree.about}` : `${p.name}: who they are and how they are related`}>
            {faceOf(p, 28)}<span>{p.name}</span>
          </button>
        </li>
      ))}</ul>
    </div>
  );
}

/** The People panel (its "Relations" tool and the faces above open it): who each is in the family tree, how the
 * tree links them, and adding or changing that (the tree's own dialog, fetched when asked). */
function RelationsPanel({ who, onClose, onSaved }: { who: People; onClose: () => void; onSaved: (text: string) => void }) {
  const { people, linked, kin, groups, reload } = who;
  const grouped = new Set(groups.flatMap((g) => g.pairs));
  const alone = kin.filter((_, i) => !grouped.has(i));
  const [pair, setPair] = useState<string[]>([]);
  const [open, setOpen] = useState<{ a: string; b: string; word?: string } | null>(null);
  const byId = new Map(linked.map((p) => [p.tree!.id, p]));
  const toggle = (id: string) => setPair((now) => (now.includes(id) ? now.filter((x) => x !== id) : [...now.slice(-1), id]));
  const known = (a: string, b: string) => kin.find((k) => (k.a === a && k.b === b) || (k.a === b && k.b === a));
  const pairLine = (k: Kin) => (
    <li key={`${k.a}-${k.b}`}>
      <span className="itp-pair">{faceOf(byId.get(k.a), 26)}{faceOf(byId.get(k.b), 26)}</span>
      <span>{k.text}</span>
      <button type="button" className="btn small ghost" onClick={() => setOpen({ a: k.a, b: k.b, word: k.word })} aria-label={`Change: ${k.text}`}>Change</button>
    </li>
  );
  const start = () => {
    const [a, b] = pair;
    const k = known(a, b);
    setOpen(k ? { a: k.a, b: k.b, word: k.word } : { a, b });
  };
  return (
    <section className="itp" aria-labelledby="itp-h">
      <div className="itp-head">
        <h3 id="itp-h">Who they are <span className="sub">{people.length}</span></h3>
        <button type="button" className="btn small ghost" onClick={onClose}><X size={14} aria-hidden />Close</button>
      </div>
      <ul className="itp-people">
        {people.map((p) => {
          const id = p.tree?.id;
          const on = !!id && pair.includes(id);
          return (
            <li key={p.key}>
              {id ? (
                <button type="button" className={`itp-person${on ? " on" : ""}`} aria-pressed={on} onClick={() => toggle(id)}
                  title={linked.length > 1 ? "Pick two to say how they are related" : undefined}>
                  <span className="itp-in">{faceOf(p)}<span className="itp-text"><b>{p.name}</b><span className="sub">{p.tree?.about || "in the family tree"}</span></span>
                    {linked.length > 1 && <span className={`itp-check${on ? " on" : ""}`} aria-hidden>{on && <Check size={13} />}</span>}</span>
                </button>
              ) : (
                <span className="itp-person loose">
                  <span className="itp-in">{faceOf(p)}<span className="itp-text"><b>{p.name}</b><span className="sub">not in the family tree yet · <a href="#/tree">link them</a></span></span></span>
                </span>
              )}
            </li>
          );
        })}
      </ul>
      {linked.length > 1 && (
        <div className="itp-kin">
          <h4>How they are related</h4>
          {kin.length > 0 ? (
            <ul>
              {groups.map((g) => (
                <li key={g.ids.join("-")} className="itp-group">
                  <span className="itp-pair">{g.ids.map((id) => <Fragment key={id}>{faceOf(byId.get(id), 26)}</Fragment>)}</span>
                  <span>{g.text}</span>
                  <details className="itp-pairs">
                    <summary className="btn small ghost">Each pair ({g.pairs.length})</summary>
                    <ul>{g.pairs.map((i) => kin[i]).map(pairLine)}</ul>
                  </details>
                </li>
              ))}
              {alone.map(pairLine)}
            </ul>
          ) : <p className="sub">The family tree doesn&apos;t say how they are related yet.</p>}
          <div className="itp-do">
            <button type="button" className="btn small primary" disabled={pair.length !== 2} onClick={start}><Network size={15} aria-hidden />
              {pair.length === 2 ? (known(pair[0], pair[1]) ? "Change how these two are related" : "Say how these two are related") : "Pick two people above"}</button>
            {pair.length > 0 && <button type="button" className="btn small ghost" onClick={() => setPair([])}>Clear</button>}
          </div>
        </div>
      )}
      {open && (
        <Suspense fallback={<span className="sub">Opening the family tree…</span>}>
          <RelateDialog a={open.a} b={open.b} word={open.word} onClose={() => setOpen(null)}
            onSaved={(text) => { setOpen(null); setPair([]); reload(); onSaved(text); }} />
        </Suspense>
      )}
    </section>
  );
}

/** Who a face is: someone here (key), someone of the family tree with no photo yet (gramps), or a new name. */
type Who = { key?: string; gramps?: string; name: string };
/** The person's key; someone of the tree becomes a person here (linked) only now, when the face is saved. */
async function keyOf(who: Who) {
  if (who.key || !who.gramps) return who.key;
  treeNames = null;
  return (await post<{ key: string }>("/people/from-tree", { gramps_id: who.gramps })).key;
}

type TreeName = { id: string; name: string; about: string; key: string | null };
let treeNames: Promise<TreeName[]> | null = null;
/** The family tree's people (fetched once per page; [] while it comes or when there is no tree). */
function useTreeNames(again?: unknown) {
  const [names, setNames] = useState<TreeName[]>([]);
  useEffect(() => {
    treeNames ??= request<{ people: TreeName[] }>("/tree-names").then((d) => d.people, () => { treeNames = null; return []; });
    void treeNames.then(setNames);
  }, [again]);
  return names;
}

/** WhoPicker for a video's faces: the people named here, fetched once it opens; each guess says how alike. */
function VideoWhoPicker({ like, who, setWho }: PickerProps) {
  const [named, setNamed] = useState<Named[] | null>(null);
  useEffect(() => { request<{ people: Named[] }>("/people").then((d) => setNamed(d.people.filter((p) => p.name)), () => setNamed([])); }, []);
  return <WhoPicker named={named} like={like} who={who} setWho={setWho} required scores />;
}

function WhoPicker({ named, like, who, setWho, required, scores }: {
  named: Named[] | null; like?: Look["like"] | null; who: Who | null; setWho: (w: Who | null) => void; required: boolean; scores?: boolean;
}) {
  const [text, setText] = useState("");
  const inputId = useId();
  const typed = text.trim().replace(/\s+/g, " ");
  const plain = (s: string) => s.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  const words = plain(typed).split(" ").filter(Boolean);
  const matches = (name: string) => words.every((w) => plain(name).includes(w));
  const shown = typed ? (named ?? []).filter((p) => matches(p.name)).slice(0, 8) : [];
  // Someone the family tree has and the photos don't yet: named so, they are linked to the tree at once.
  const tree = useTreeNames();
  const listed = new Set((named ?? []).map((p) => p.key));
  const inTree = typed ? tree.filter((t) => !(t.key && listed.has(t.key)) && matches(t.name)).slice(0, 6) : [];
  const pickTree = (t: TreeName) => setWho({ gramps: t.id, name: t.name });
  const aboutOf = new Map(tree.filter((t) => t.key).map((t) => [t.key!, t.about]));
  const exact = (named ?? []).some((p) => p.name.toLowerCase() === typed.toLowerCase());
  if (who) return <p className="add-face-who">Who: <b>{who.name}</b>{who.key ? "" : who.gramps ? " (from the family tree)" : " (someone new)"} <button className="btn small ghost" onClick={() => setWho(null)}>Change</button></p>;
  return (
    <div className="add-face-pick">
      <label className="sub" htmlFor={inputId}>{required ? "Who is it?" : "Who is it? Or leave it: the face joins the group of faces like it."}</label>
      {like !== undefined && (
        // Its room kept while asked (grey chips), and kept when no one is alike: nothing below moves.
        <div className="add-face-like" aria-busy={like === null}>
          {like === null && [0, 1, 2].map((i) => <span key={i} className="chip-wait" aria-hidden />)}
          {like?.length === 0 && <span className="sub">No one named looks like this face.</span>}
          {(like ?? []).map((l) => {
            const p = named?.find((n) => n.key === l.key);
            return <button key={l.key} className="btn small" onClick={() => setWho({ key: l.key, name: l.name })} title={`${Math.round(l.score * 100)}% alike, by the closest of their faces${l.from_video ? ": one named in another video" : ""}`}>
              {p?.faces[0] !== undefined && <img src={faceSrc(p.faces[0])} alt="" width={22} height={22} />}{scores ? `Maybe ${l.name} · ${Math.round(l.score * 100)}%` : `Looks like ${l.name}`}
              {l.from_video && <span className="sub"> · like a video</span>}</button>;
          })}
        </div>
      )}
      <input id={inputId} value={text} onChange={(e) => setText(e.target.value)} maxLength={120} placeholder="Search a name, or type a new one" autoComplete="off" />
      {typed && (
        <ul className="name-list in-pop" aria-label="Who it may be">
          {shown.map((p) => (
            <li key={p.key}>
              <button type="button" onClick={() => setWho({ key: p.key, name: p.name })}>
                {p.faces[0] !== undefined && <img src={faceSrc(p.faces[0])} alt="" width={28} height={28} />}<span><b>{p.name}</b>{aboutOf.get(p.key) && <span className="sub">{aboutOf.get(p.key)}</span>}</span>
              </button>
            </li>
          ))}
          {inTree.length > 0 && <li className="name-list-head">In the family tree, no photo here yet</li>}
          {inTree.map((t) => (
            <li key={t.id}>
              <button type="button" onClick={() => pickTree(t)} title="Linked to them in the family tree">
                <Network size={16} aria-hidden /><span><b>{t.name}</b><span className="sub">{t.about || "nothing else known in the tree"}</span></span>
              </button>
            </li>
          ))}
          {!exact && <li><button type="button" onClick={() => setWho({ name: typed })}><Plus size={14} aria-hidden /><span><b>Someone new: “{typed}”</b></span></button></li>}
          {!exact && !/name not known/i.test(typed) && (
            <li><button type="button" onClick={() => setWho({ name: `${typed} (name not known)` })} title="For someone you know by who they are, not by name: “Karim's wife”, “the neighbour”. Marked, not written into the photos; renamed once the name is known.">
              <CircleHelp size={14} aria-hidden /><span><b>Known only as “{typed}”</b><span className="sub"> name not known</span></span></button></li>
          )}
        </ul>
      )}
    </div>
  );
}
