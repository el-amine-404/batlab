import { Check, Images, Map as MapIcon, Merge, Pencil, Sparkles } from "lucide-react";
import { Suspense, lazy, useEffect, useState } from "react";

import { NameChips, PhotoPick, said, type SavedCount } from "@/components/FoundPlaces";
import { PlaceAround } from "@/components/PlaceAround";
import { Problem } from "@/components/ui";
import { post, request } from "@/lib/api";
import { fmt, type Palette } from "@/lib/hooks";

const PinMap = lazy(() => import("@/components/PinMap"));

type Names = { town: string | null; map: { name: string; about: string; metres: number }[] };
type Place = { id: number; name: string; lat: number; lon: number; error_m: number };

/** A place of one's own opened in its row: where it is, its photos, the photos near it set to no place (to set
 * to it), and better names for it (lab2's map, the internet when asked). */
export function PlaceDetails({ place, counts, dark, p, onChanged, onEdit }: {
  place: Place; counts?: SavedCount; dark: boolean; p: Palette; onChanged: (text: string) => void; onEdit: () => void;
}) {
  const [show, setShow] = useState<"photos" | "near" | "map" | null>(null);
  const [names, setNames] = useState<Names | null>(null);
  const [chosen, setChosen] = useState("");
  const [ids, setIds] = useState<number[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => { request<Names>(`/saved-places/${place.id}/names`).then(setNames, () => setNames({ town: null, map: [] })); }, [place.id]);
  const act = async (what: () => Promise<string>) => {
    setBusy(true); setProblem(null);
    try { onChanged(await what()); setShow(null); } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  const near = counts?.near ?? 0;
  const local = (names?.map ?? []).filter((n) => n.name !== place.name).map((n) => ({ name: n.name, why: `${n.about || "on the map"}, ${fmt(n.metres)} m` }));
  return (
    <div className="place-details">
      <div className="place-details-grid">
        <div className="place-details-map">
          <Suspense fallback={<span className="pin-map pic-wait" />}><PinMap pin={{ lat: place.lat, lon: place.lon, error_m: place.error_m }} dark={dark} p={p} label={`Map: ${place.name}`} /></Suspense>
          <p className="sub mono">{place.lat.toFixed(6)}, {place.lon.toFixed(6)}{names?.town ? <span> · {names.town}</span> : null}
            <button type="button" className="link-btn" onClick={onEdit}><Pencil size={12} aria-hidden /> Move it or change it</button></p>
        </div>
        <div className="place-details-side">
          <div className="found-step">
            <p className="found-step-title"><Images size={15} aria-hidden /> Its photos</p>
            <p className="sub">{counts?.photos ? (counts.photos === 1 ? "1 photo is set to it." : `${fmt(counts.photos)} photos are set to it.`) : "No photo is set to it yet."}
              {near ? ` ${fmt(near)} more were taken within 150 m and are set to no place.` : ""}</p>
            <div className="found-toggles">
              <button type="button" className={`btn small${show === "map" ? " primary" : ""}`} aria-expanded={show === "map"} onClick={() => setShow(show === "map" ? null : "map")}
                title="Its pin, its photos where their files say, the photos near it by their points (pick them there), your other places">
                <MapIcon size={14} aria-hidden />{near ? "Pick them on the map" : "See it on the map"}</button>
              {!!counts?.photos && <button type="button" className={`btn small${show === "photos" ? " primary" : ""}`} aria-expanded={show === "photos"} onClick={() => setShow(show === "photos" ? null : "photos")}>
                <Images size={14} aria-hidden />See {counts.photos === 1 ? "it" : `its ${fmt(counts.photos)} photos`}</button>}
              {near > 0 && <button type="button" className={`btn small${show === "near" ? " primary" : ""}`} aria-expanded={show === "near"} onClick={() => setShow(show === "near" ? null : "near")}>
                <Merge size={14} aria-hidden />{fmt(near)} near it, set to none</button>}
            </div>
          </div>
          <div className="found-step">
            <p className="found-step-title"><Sparkles size={15} aria-hidden /> A better name?</p>
            {names === null ? <p className="sub">Reading lab2&apos;s map…</p> : (
              <NameChips local={local} lat={place.lat} lon={place.lon} chosen={chosen} onChoose={(n) => setChosen(n)} onlineUrl={`/saved-places/${place.id}/names?online=true`} />
            )}
            {chosen && chosen !== place.name && (
              <div className="found-do">
                <input className="found-input" value={chosen} onChange={(e) => setChosen(e.target.value)} maxLength={80} aria-label="The new name" />
                <button type="button" className="btn small primary" disabled={busy || !chosen.trim()}
                  onClick={() => void act(async () => { await post(`/saved-places/${place.id}/edit`, { name: chosen.trim(), auto_name: false }); return `Renamed ${place.name} to ${chosen.trim()}.`; })}>
                  <Check size={14} aria-hidden />Rename it</button>
              </div>
            )}
          </div>
        </div>
      </div>
      {show === "map" && <PlaceAround placeId={place.id} dark={dark} p={p} onChanged={onChanged} />}
      {show === "photos" && counts && <PhotoPick at={`p${place.id}`} total={counts.photos} label={place.name} />}
      {show === "near" && (<>
        <PhotoPick at={`n${place.id}`} total={near} label={`near ${place.name}`} onIds={setIds} />
        <div className="found-do">
          <button type="button" className="btn small primary" disabled={busy || ids?.length === 0}
            onClick={() => void act(async () => { const r = await post<{ photos: number }>(`/places/${place.id}/assign`, { from: `n${place.id}`, ...(ids ? { ids } : {}) }); return `${fmt(r.photos)} photos set to ${place.name}. History can undo it.`; })}>
            <Check size={14} aria-hidden />Set {fmt(ids ? ids.length : near)} photos to {place.name}</button>
          <span className="sub">Each then has its point, exactly; its GPS tags are not removed, and what it had stays in its own history of places.</span>
          {problem && <Problem text={problem} />}
        </div>
      </>)}
      {problem && show !== "near" && <Problem text={problem} />}
    </div>
  );
}
