import "@/styles/placepick.css";
import { Bookmark, Lock, Plus, Search } from "lucide-react";
import { useMemo, useState } from "react";

import { fmt } from "@/lib/hooks";

export type Mine = { id: number; name: string; lat: number; lon: number; private?: boolean; used?: number };
/** What was picked: one of one's places, a new one (named here), or nothing yet. */
export type Picked = { id: number } | { new: string } | null;

const SHOWN = 8;
const far = (m: number) => (m < 1000 ? `${fmt(Math.round(m))} m` : `${fmt(Math.round(m / 100) / 10)} km`);
const plain = (s: string) => s.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase();

/** One of one's places for some photos, the nearest first: a search over their names (all of them, not only the
 * nearest), each with how far it is; or a new place, named here, at this point. A pick never sets anything: the
 * button beside it does. */
export function PlacePick({ places, lat, lon, value, onChange, allowNew = true }: {
  places: Mine[]; lat: number; lon: number; value: Picked; onChange: (p: Picked) => void; allowNew?: boolean;
}) {
  const [q, setQ] = useState("");
  const sorted = useMemo(() => places.map((m) => ({ ...m, d: Math.hypot((m.lat - lat) * 111320, (m.lon - lon) * 111320 * Math.cos((lat * Math.PI) / 180)) }))
    .sort((a, b) => a.d - b.d), [places, lat, lon]);
  const words = plain(q.trim()).split(/\s+/).filter(Boolean);
  const hits = words.length ? sorted.filter((m) => words.every((w) => plain(m.name).includes(w))) : sorted;
  const isNew = value !== null && "new" in value;
  const pickedId = value !== null && "id" in value ? value.id : null;
  return (
    <div className="place-pick">
      <label className="place-pick-search"><Search size={15} aria-hidden />
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={`Search your ${fmt(places.length)} places`} aria-label="Search your places" maxLength={80} /></label>
      <ul className="place-pick-list" role="listbox" aria-label="Your places, the nearest first">
        {allowNew && (
          <li role="option" aria-selected={isNew}>
            <button type="button" className={`place-pick-row${isNew ? " on" : ""}`} onClick={() => onChange({ new: q.trim() })}>
              <Plus size={15} aria-hidden /><span className="place-pick-name">{q.trim() ? `A new place: “${q.trim()}”` : "A new place, here"}</span><span className="sub">at this spot</span></button>
          </li>
        )}
        {hits.slice(0, SHOWN).map((m) => (
          <li key={m.id} role="option" aria-selected={pickedId === m.id}>
            <button type="button" className={`place-pick-row${pickedId === m.id ? " on" : ""}`} onClick={() => onChange({ id: m.id })}>
              {m.private ? <Lock size={14} aria-label="private" /> : <Bookmark size={14} aria-hidden />}
              <span className="place-pick-name">{m.name}</span><span className="sub">{far(m.d)} away</span></button>
          </li>
        ))}
        {hits.length > SHOWN && <li className="sub place-pick-more">{fmt(hits.length - SHOWN)} more: type part of the name.</li>}
        {hits.length === 0 && <li className="sub place-pick-more">None of your places is called that{allowNew ? ": keep it as a new place above." : "."}</li>}
      </ul>
      {isNew && (
        <input className="place-pick-new" value={value.new} onChange={(e) => onChange({ new: e.target.value })} placeholder="Its name: Home in …, Cap …" maxLength={80}
          aria-label="The new place's name" autoFocus />
      )}
    </div>
  );
}
