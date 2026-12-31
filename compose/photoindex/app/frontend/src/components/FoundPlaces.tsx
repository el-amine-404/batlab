import { Check, EyeOff, Lock, MapPin, Merge, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";

import { Problem } from "@/components/ui";
import { ApiError, post, request } from "@/lib/api";
import { fmt } from "@/lib/hooks";

export type Name = { name: string; why: string; kind?: string; join?: number; metres?: number };
export type Group = {
  key: string; lat: number; lon: number; radius_m: number; photos: number; by_hand: number; days: number;
  first: string | null; last: string | null; folders: { path: string; photos: number }[]; previews: number[]; names: Name[];
};
export type SavedCount = { id: number; name: string; photos: number; radius_m: number; previews: number[] };
export type Found = { saved: SavedCount[]; groups: Group[]; groups_total: number; in_groups: number; lone: number; radius_m: number };

const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
const PAGE = 5;

export const photosAt = (at: string, name: string) => `#/photos?at=${encodeURIComponent(at)}&atname=${encodeURIComponent(name)}`;

/** A few of the photos taken there, and a link to all of them. */
export function Previews({ ids, total, at, name }: { ids: number[]; total: number; at: string; name: string }) {
  if (!ids.length) return null;
  const more = total - ids.length;
  return (
    <a className="found-previews" href={photosAt(at, name)} title={`See the ${fmt(total)} photos taken at ${name}`}>
      {ids.map((id) => <img key={id} src={`/api/v1/files/${id}/thumb.jpg`} alt="" loading="lazy" decoding="async" width={64} height={64} />)}
      {more > 0 && <span className="found-more">+{fmt(more)}</span>}
    </a>
  );
}

function span(g: Group) {
  if (!g.first) return "";
  const y = (d: string) => d.slice(0, 4);
  return g.first === g.last ? g.first : y(g.first) === y(g.last ?? "") ? `${g.first} – ${g.last?.slice(5)}` : `${y(g.first)} – ${y(g.last ?? "")}`;
}

/** Places: the spots the photos were taken at that no saved place takes in, grouped (a home whose GPS wanders
 * is one), the most photos first, each with a few of its photos and names to give it. Saved, it is a circle:
 * its photos keep their own GPS and are at it, as are the ones taken there later. */
export function FoundPlaces({ data, onSaved }: { data: Found | null; onSaved: (text: string) => void }) {
  // The first ones come with the page; more are asked 5 at a time (each spot's names read from lab2's map).
  const [more, setMore] = useState<Group[]>([]);
  const [asking, setAsking] = useState(false);
  useEffect(() => setMore([]), [data]);
  if (!data || data.groups.length === 0) return null;
  const done = (text: string) => onSaved(text);
  const groups = [...data.groups, ...more];
  const next = async () => {
    setAsking(true);
    try { const r = await request<Found>(`/places/found?offset=${groups.length}&limit=${PAGE}`); setMore([...more, ...r.groups]); } catch { /* the button stays */ } finally { setAsking(false); }
  };
  return (
    <section className="found-places" aria-labelledby="found-h">
      <div className="found-head">
        <h2 id="found-h"><Sparkles size={17} aria-hidden />Found in your photos, not named yet<span className="n">{fmt(data.groups_total)}</span></h2>
        <p className="sub">{fmt(data.in_groups)} photos were taken at {fmt(data.groups_total)} spots that none of your places takes in. Photos within {data.radius_m} m of each other are one spot
          (a phone&apos;s GPS wanders round a house). Name one to save it: its photos keep their own GPS and are at that place, as are the ones taken there later.
          Names come from the folders and lab2&apos;s own map; nothing is asked of another server.</p>
      </div>
      <ul className="found-list">
        {groups.map((g) => <FoundRow key={g.key} g={g} onDone={done} />)}
      </ul>
      {data.groups_total > groups.length && <button type="button" className="btn small" onClick={() => void next()} disabled={asking} aria-busy={asking}>
        {asking ? "Reading lab2's map…" : `Show ${fmt(Math.min(PAGE, data.groups_total - groups.length))} more of the ${fmt(data.groups_total - groups.length)} left`}</button>}
    </section>
  );
}

function FoundRow({ g, onDone }: { g: Group; onDone: (text: string) => void }) {
  const first = g.names.find((n) => !n.join);
  const [name, setName] = useState(first?.name ?? "");
  const [priv, setPriv] = useState(first?.kind === "home");
  const [radius, setRadius] = useState(g.radius_m + 15);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const join = g.names.find((n) => n.join);
  const act = async (what: () => Promise<string>) => {
    setBusy(true); setProblem(null);
    try { onDone(await what()); } catch (e) { setProblem(said(e)); setBusy(false); }
  };
  const save = () => act(async () => {
    const made = await post<{ id: number; name: string; photos: number }>("/places/found/save", { key: g.key, name, private: priv, radius_m: radius, kind: priv ? "home" : "" });
    return `Saved ${made.name}: its ${fmt(made.photos)} photos are at it.`;
  });
  const folder = g.folders[0]?.path ?? "";
  return (
    <li className="found-row">
      <Previews ids={g.previews} total={g.photos} at={`g${g.key}`} name={name || "this spot"} />
      <div className="found-body">
        <p className="found-facts"><b>{fmt(g.photos)} photos</b>{g.days > 1 ? ` on ${fmt(g.days)} days` : ""}{span(g) ? ` · ${span(g)}` : ""}
          {g.by_hand === g.photos ? " · placed by hand" : g.by_hand ? ` · ${fmt(g.by_hand)} placed by hand` : " · from the camera's GPS"}
          <span className="sub"> · within {g.radius_m} m</span></p>
        {folder && <p className="sub found-folder" title={g.folders.map((f) => `${f.path} (${f.photos})`).join("\n")}>{folder}{g.folders.length > 1 ? ` and ${g.folders.length - 1} more folders` : ""}</p>}
        {g.names.length > 0 && (
          <div className="found-names" role="group" aria-label="Names to give it">
            {g.names.map((n) => n.join
              ? <button key={n.name} type="button" className="fchip join" disabled={busy} title={n.why}
                onClick={() => void act(async () => { const r = await post<{ name: string; radius_m: number }>("/places/found/join", { key: g.key, place: n.join }); return `${r.name} now takes them in (within ${r.radius_m} m).`; })}>
                <Merge size={13} aria-hidden />Part of {n.name}<span className="sub"> · {n.metres} m</span></button>
              : <button key={n.name} type="button" className={`fchip${name === n.name ? " on" : ""}`} title={n.why} aria-pressed={name === n.name}
                onClick={() => { setName(n.name); if (n.kind === "home") setPriv(true); }}>{n.name}</button>)}
          </div>
        )}
        <div className="found-do">
          <label className="found-name"><span className="sr-only">Its name</span>
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Its name: Home in …, Cap …" maxLength={80}
              onKeyDown={(e) => { if (e.key === "Enter" && name.trim()) void save(); }} /></label>
          <label className="found-check" title="A home: only its town and country go into the photos"><input type="checkbox" checked={priv} onChange={(e) => setPriv(e.target.checked)} /><Lock size={13} aria-hidden />Private</label>
          <label className="found-radius" title="How far round it a photo is at it">within
            <select value={radius} onChange={(e) => setRadius(Number(e.target.value))}>
              {[...new Set([25, 40, 60, 100, 150, 250, 500, radius])].sort((a, b) => a - b).map((r) => <option key={r} value={r}>{r} m</option>)}
            </select></label>
          <button type="button" className="btn small primary" disabled={busy || !name.trim()} onClick={() => void save()}><Check size={14} aria-hidden />Save as a place</button>
          <button type="button" className="btn small ghost" disabled={busy} title="A road, a stop on the way: not offered again"
            onClick={() => void act(async () => { await post("/places/found/dismiss", { key: g.key }); return "That spot won't be offered again."; })}><EyeOff size={14} aria-hidden />Not a place</button>
        </div>
        {join && <p className="sub"><MapPin size={12} aria-hidden /> {join.why}.</p>}
        {problem && <Problem text={problem} />}
      </div>
    </li>
  );
}
