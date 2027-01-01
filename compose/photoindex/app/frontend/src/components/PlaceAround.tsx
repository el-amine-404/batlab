import "@/styles/placearound.css";
import { Check, MapPin, MapPinPlus, Move, X } from "lucide-react";
import { Suspense, lazy, useEffect, useMemo, useState } from "react";

import { PhotoView } from "@/components/LazyPhotoView";
import { FIT_M, metres, type Other, type Point } from "@/components/PlaceAroundMap";
import { said } from "@/components/FoundPlaces";
import { copyText } from "@/components/Actions";
import { Problem } from "@/components/ui";
import { post, request } from "@/lib/api";
import { fmt, type Palette } from "@/lib/hooks";

const PlaceAroundMap = lazy(() => import("@/components/PlaceAroundMap"));

type Around = { place: { id: number; name: string; lat: number; lon: number }; near: Point[]; own: Point[]; own_total: number; others: Other[]; near_m: number };

const count = (n: number) => (n === 1 ? "1 photo" : `${fmt(n)} photos`);
const when = (pt: Point) => (!pt.first ? "" : pt.first === pt.last ? pt.first : `${pt.first} to ${pt.last}`);

/** A point's photos as small pictures; a tap opens it in the viewer, which goes through all of `list`. */
function PointPhotos({ pt, onOpen }: { pt: Point; onOpen: (id: number) => void }) {
  const [shown, setShown] = useState(12);
  return (
    <span className="around-thumbs">
      {pt.ids.slice(0, shown).map((id) => (
        <button key={id} type="button" className="around-thumb" onClick={() => onOpen(id)} aria-label="Open this photo">
          <img src={`/api/v1/files/${id}/thumb.jpg`} alt="" loading="lazy" decoding="async" width={64} height={64} /></button>
      ))}
      {pt.ids.length > shown && <button type="button" className="btn small ghost" onClick={() => setShown(shown + 24)}>{fmt(pt.ids.length - shown)} more</button>}
    </span>
  );
}

/** A point's coordinates, and a button that copies them. */
function CopyAt({ pt }: { pt: { lat: number; lon: number } }) {
  const [done, setDone] = useState(false);
  const text = `${pt.lat.toFixed(6)}, ${pt.lon.toFixed(6)}`;
  return <button type="button" className="link-btn mono around-copy" title="Copy these coordinates" onClick={() => copyText(text).then(() => setDone(true), () => undefined)}>
    {done ? "Copied ✓" : text}</button>;
}

/** A place of one's own on its map with what is round it: the photos near it set to no place, picked point by
 * point and set to it or to a new place made at them; its own photos where their files say (is the pin right?),
 * the pin moved by dragging it (its photos go with it); the other places near. */
export function PlaceAround({ placeId, dark, p, onChanged }: { placeId: number; dark: boolean; p: Palette; onChanged: (text: string) => void }) {
  const [data, setData] = useState<Around | null>(null);
  const [failed, setFailed] = useState(false);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [ownOpen, setOwnOpen] = useState<number | null>(null);
  const [moveTo, setMoveTo] = useState<{ lat: number; lon: number } | null>(null);
  const [newName, setNewName] = useState<string | null>(null);
  const [open, setOpen] = useState<{ id: number; list: number[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const load = () => request<Around>(`/saved-places/${placeId}/around`).then((r) => { setData(r); setFailed(false); }, () => setFailed(true));
  useEffect(() => { void load(); }, [placeId]); // eslint-disable-line react-hooks/exhaustive-deps

  const chosen = useMemo(() => (data ? [...picked].sort((a, b) => a - b).map((i) => data.near[i]).filter(Boolean) : []), [data, picked]);
  const ids = chosen.flatMap((pt) => pt.ids);
  const middle = chosen.length ? { lat: chosen.reduce((s, pt) => s + pt.lat * pt.ids.length, 0) / ids.length, lon: chosen.reduce((s, pt) => s + pt.lon * pt.ids.length, 0) / ids.length } : null;
  // From the set as it is then: taps quicker than a redraw each count.
  const flip = (i: number) => { setPicked((was) => { const n = new Set(was); if (n.has(i)) n.delete(i); else n.add(i); return n; }); setProblem(null); };

  const act = async (what: () => Promise<string>) => {
    setBusy(true); setProblem(null);
    try {
      const text = await what();
      setPicked(new Set()); setNewName(null); setMoveTo(null);
      await load();
      onChanged(text);
    } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  const setHere = () => act(async () => {
    const r = await post<{ photos: number; name: string }>(`/places/${placeId}/assign`, { from: `n${placeId}`, ids });
    return `${count(r.photos)} set to ${r.name}. History can undo it.`;
  });
  const makeNew = () => act(async () => {
    if (!middle || !newName) return "";
    const made = await post<{ id: number; name: string }>("/saved-places", { name: newName.trim(), lat: middle.lat, lon: middle.lon, error_m: 10, only_new: true });
    const r = await post<{ photos: number }>(`/places/${made.id}/assign`, { ids });
    return `${made.name} made here, ${count(r.photos)} set to it. History can undo it.`;
  });
  const move = () => act(async () => {
    if (!moveTo || !data) return "";
    const r = await post<{ moved?: number }>(`/saved-places/${placeId}/edit`, { lat: moveTo.lat, lon: moveTo.lon });
    return `${data.place.name} moved ${fmt(metres(data.place, moveTo))} m${r.moved ? `, its ${count(r.moved)} with it` : ""}. History can undo the photos' move.`;
  });

  if (failed) return <Problem text="The map of this place could not be read." />;
  if (!data) return <span className="pin-map place-around-map pic-wait" />;
  const pin = moveTo ?? data.place;
  const own = ownOpen !== null ? data.own[ownOpen] : null;
  const nearTotal = data.near.reduce((s, pt) => s + pt.ids.length, 0);
  const ownWithGps = data.own.reduce((s, pt) => s + pt.ids.length, 0);
  const farOff = data.own.filter((pt) => metres(data.place, pt) > FIT_M);
  const far = farOff.reduce((s, pt) => s + pt.ids.length, 0);
  return (
    <div className="place-around">
      <p className="sub place-around-key">
        <span><i className="key-dot near" aria-hidden /> {nearTotal ? `${count(nearTotal)} near it, set to no place, at ${fmt(data.near.length)} points: tap one to pick it` : "No photo near it is left to set"}</span>
        <span><i className="key-dot own" aria-hidden /> Its {count(data.own_total)}, where their files say{data.own_total > ownWithGps ? ` (${fmt(data.own_total - ownWithGps)} have no GPS of their own)` : ""}
          {far > 0 && <button type="button" className="link-btn" onClick={() => setOwnOpen(data.own.indexOf(farOff[0]))}>{far === 1 ? "1 says" : `${fmt(far)} say`} more than {fmt(FIT_M / 1000)} km off: see</button>}</span>
        {data.others.length > 0 && <span><i className="key-dot other" aria-hidden /> Your other places</span>}
        <span><MapPin size={13} aria-hidden /> The place: drag it to move it · dashed: {fmt(data.near_m)} m round it</span>
      </p>
      <Suspense fallback={<span className="pin-map place-around-map pic-wait" />}>
        <PlaceAroundMap pin={pin} near={data.near} own={data.own} others={data.others} picked={picked} nearM={data.near_m} dark={dark} p={p}
          label={`Map of ${data.place.name} and the photos round it`} onNear={flip} onOwn={(i) => setOwnOpen(ownOpen === i ? null : i)}
          onMove={(lat, lon) => { setMoveTo({ lat, lon }); setProblem(null); }} />
      </Suspense>

      {moveTo && (
        <div className="around-bar" role="group" aria-label="Move the place">
          <b><Move size={14} aria-hidden /> Move {data.place.name} {fmt(metres(data.place, moveTo))} m, to {moveTo.lat.toFixed(6)}, {moveTo.lon.toFixed(6)}?</b>
          <span className="sub">Its {count(data.own_total)} go with it (each is at the place&apos;s point).</span>
          <span className="found-do">
            <button type="button" className="btn small primary" disabled={busy} onClick={() => void move()}><Check size={14} aria-hidden />Move it here</button>
            <button type="button" className="btn small ghost" disabled={busy} onClick={() => setMoveTo(null)}>Put it back</button>
          </span>
        </div>
      )}

      {own && (
        <div className="around-point">
          <p className="around-point-head"><b>{count(own.ids.length)} of its own</b>
            <span className="sub">its files say here, {fmt(metres(data.place, own))} m from the pin{when(own) ? ` · ${when(own)}` : ""}</span>
            <CopyAt pt={own} />
            <button type="button" className="icon-btn" onClick={() => setOwnOpen(null)} aria-label="Close"><X size={15} /></button></p>
          <PointPhotos pt={own} onOpen={(id) => setOpen({ id, list: own.ids })} />
        </div>
      )}

      {chosen.length > 0 ? (
        <div className="around-picked">
          <p className="around-point-head"><b>{fmt(chosen.length)} {chosen.length === 1 ? "point" : "points"} picked · {count(ids.length)}</b>
            <button type="button" className="btn small ghost" onClick={() => setPicked(new Set())}>Unpick all</button></p>
          {chosen.map((pt) => {
            const i = data.near.indexOf(pt);
            return (
              <div key={`${pt.lat},${pt.lon}`} className="around-point">
                <p className="around-point-head"><b>{count(pt.ids.length)}</b>
                  <span className="sub">{fmt(metres(data.place, pt))} m from {data.place.name}{when(pt) ? ` · ${when(pt)}` : ""}</span>
                  <CopyAt pt={pt} />
                  <button type="button" className="icon-btn" onClick={() => flip(i)} aria-label="Unpick this point"><X size={15} /></button></p>
                <PointPhotos pt={pt} onOpen={(id) => setOpen({ id, list: ids })} />
              </div>
            );
          })}
          <div className="found-do">
            <button type="button" className="btn small primary" disabled={busy} onClick={() => void setHere()}>
              <Check size={14} aria-hidden />Set {count(ids.length)} to {data.place.name}</button>
            {newName === null ? (
              <button type="button" className="btn small" disabled={busy} onClick={() => setNewName("")}><MapPinPlus size={14} aria-hidden />A new place at these points…</button>
            ) : (<>
              <input className="found-input" value={newName} onChange={(e) => setNewName(e.target.value)} maxLength={80} placeholder="Its name" aria-label="The new place's name" autoFocus />
              <button type="button" className="btn small primary" disabled={busy || !newName.trim()} onClick={() => void makeNew()}>Make it, set {count(ids.length)}</button>
              <button type="button" className="btn small ghost" disabled={busy} onClick={() => setNewName(null)}>Cancel</button>
            </>)}
          </div>
          <span className="sub">Each then has the place&apos;s point; its GPS tags are not removed, and what it had stays in its own history of places.</span>
        </div>
      ) : nearTotal > 0 ? (
        <p className="sub">Tap the numbered points taken at this place, then set them to it, or make a new place at them.
          <button type="button" className="link-btn" onClick={() => setPicked(new Set(data.near.map((_, i) => i)))}>Pick all {fmt(data.near.length)}</button></p>
      ) : null}
      {problem && <Problem text={problem} />}
      {open && <PhotoView fileId={open.id} list={open.list.map((file_id) => ({ file_id }))} onClose={() => setOpen(null)} onChanged={() => void load()} />}
    </div>
  );
}
