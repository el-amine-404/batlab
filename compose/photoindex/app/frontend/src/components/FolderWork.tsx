/** A folder's photos with no place, worked through: every file, split into its events (folderplaces.events_of),
 * picked by a tap, a drag across them, a whole event or all (nothing is picked at first); then where they were
 * taken on the shared map: a guess of the folder to start from, one of your places, a search, a tap or the pin
 * moved; one press sets the picked ones (one change in the History). */
import { Check, Eye, MapPin, Play, X } from "lucide-react";
import { Suspense, lazy, useEffect, useMemo, useRef, useState } from "react";

import { PhotoView } from "@/components/LazyPhotoView";
import { EXACTNESS, exactness, type Chosen } from "@/components/PlaceMap";
import { Problem, Skeleton } from "@/components/ui";
import { ApiError, post, request } from "@/lib/api";
import { fmt, type Palette } from "@/lib/hooks";

const PlaceMap = lazy(() => import("@/components/PlaceMap"));

export type Guess = { how: string; level: string; label: string; lat: number; lon: number; error_m: number; saved: number | null; why: string };
type File = { id: number; name: string; kind: string; when: string | null };
type Event = { first: string | null; last: string | null; files: File[] };
const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function eventTitle(e: Event) {
  if (!e.first) return "No time";
  const d = new Date(`${e.first}:00`);
  const day = `${DAYS[d.getDay()]} ${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
  const a = e.first.slice(11, 16), b = e.last?.slice(11, 16);
  return `${day}, ${a}${b && b !== a ? `–${b}` : ""}`;
}
const fromGuess = (g: Guess): Chosen => ({ lat: g.lat, lon: g.lon, error_m: exactness(g.error_m).m, label: g.label, saved: g.saved });

export function FolderWork({ folder, guesses, dark, p, onSet, onClose }: {
  folder: string; guesses: Guess[]; dark: boolean; p: Palette; onSet: (text: string, change: number | null, left: number) => void; onClose: () => void;
}) {
  const [events, setEvents] = useState<Event[] | null>(null);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [to, setTo] = useState<Chosen | null>(guesses[0] ? fromGuess(guesses[0]) : null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [viewing, setViewing] = useState<number | null>(null);
  const load = () => request<{ events: Event[] }>(`/places/folders/events?folder=${encodeURIComponent(folder)}`).then((r) => setEvents(r.events), (e) => setProblem(said(e)));
  useEffect(() => { void load(); }, [folder]); // eslint-disable-line react-hooks/exhaustive-deps
  const all = useMemo(() => (events ?? []).flatMap((e) => e.files), [events]);
  const flip = (ids: number[], on: boolean) => setPicked((was) => { const n = new Set(was); for (const id of ids) { if (on) n.add(id); else n.delete(id); } return n; });

  // A drag across the photos (a mouse, or a pen): the first one pressed says whether it picks or unpicks.
  const drag = useRef<{ on: boolean; moved: boolean } | null>(null);
  // A mouse or pen picks on its press (so a drag goes on from it); a finger or a key on the click.
  const by = useRef<string>("");
  useEffect(() => { const up = () => { drag.current = null; }; window.addEventListener("pointerup", up); return () => window.removeEventListener("pointerup", up); }, []);

  const set = async () => {
    if (!to || !picked.size) return;
    setBusy(true); setProblem(null);
    try {
      const files = [...picked];
      const out = await post<{ what: string; change?: number | null }>("/files/place", { files, lat: to.lat, lon: to.lon, error_m: to.error_m, label: to.label,
        how: to.saved !== null || to.label ? "place" : "map", saved: to.saved });
      if (to.saved !== null) post(`/saved-places/${to.saved}/used`, {}).catch(() => undefined);
      const left = all.length - files.length;
      setPicked(new Set());
      onSet(`${fmt(files.length)} ${files.length === 1 ? "file" : "files"} set to ${to.label || `${to.lat.toFixed(5)}, ${to.lon.toFixed(5)}`}${left ? `; ${fmt(left)} left in the folder` : ""}.`, out.change ?? null, left);
      await load();
    } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };

  if (!events) return problem ? <Problem text={problem} /> : <Skeleton height={260} />;
  if (!all.length) return <p className="sub">No photo of this folder is left with no place.</p>;
  const n = picked.size;
  return (
    <div className="fw">
      <div className="fw-top">
        <span className="sub">{fmt(all.length)} with no place, in {fmt(events.length)} {events.length === 1 ? "event" : "events"}. Tap the ones taken at one place, drag across them, or pick an event.</span>
        <span className="fw-top-do">
          <button type="button" className="btn small" onClick={() => flip(all.map((f) => f.id), n !== all.length)}>{n === all.length ? "Unpick all" : `Pick all ${fmt(all.length)}`}</button>
          <button type="button" className="btn small ghost" onClick={onClose}><X size={14} aria-hidden />Close</button>
        </span>
      </div>
      {events.map((e, k) => {
        const ids = e.files.map((f) => f.id);
        const on = ids.filter((id) => picked.has(id)).length;
        return (
          <section key={k} className="fw-event" aria-label={eventTitle(e)}>
            <div className="fw-event-head">
              <label className="fw-event-pick">
                <input type="checkbox" checked={on === ids.length} ref={(el) => { if (el) el.indeterminate = on > 0 && on < ids.length; }} onChange={() => flip(ids, on !== ids.length)} />
                <b>{eventTitle(e)}</b></label>
              <span className="sub">{fmt(ids.length)} {ids.length === 1 ? "file" : "files"}{on ? ` · ${fmt(on)} picked` : ""}</span>
            </div>
            <ul className="fw-files">
              {e.files.map((f) => {
                const isOn = picked.has(f.id);
                return (
                  <li key={f.id} className={isOn ? "on" : undefined}>
                    <button type="button" className="fw-thumb" aria-pressed={isOn} aria-label={`${f.name}${f.when ? `, ${f.when.slice(11, 16)}` : ""}: ${isOn ? "picked" : "not picked"}`}
                      onPointerDown={(ev) => { by.current = ev.pointerType; if (ev.pointerType === "touch") return; drag.current = { on: !isOn, moved: false }; flip([f.id], !isOn); ev.preventDefault(); }}
                      onPointerEnter={() => { if (drag.current) { drag.current.moved = true; flip([f.id], drag.current.on); } }}
                      onClick={(ev) => { if (ev.detail === 0 || (by.current !== "mouse" && by.current !== "pen")) flip([f.id], !isOn); by.current = ""; }}>
                      <img src={`/api/v1/files/${f.id}/thumb.jpg`} alt="" loading="lazy" decoding="async" width={96} height={96} draggable={false} />
                      {f.kind === "video" && <span className="photo-video" aria-hidden><Play size={10} fill="currentColor" />Video</span>}
                      {isOn && <span className="fw-check" aria-hidden><Check size={14} /></span>}
                      {f.when && <span className="fw-time" aria-hidden>{f.when.slice(11, 16)}</span>}
                    </button>
                    <button type="button" className="icon-btn fw-open" onClick={() => setViewing(f.id)} aria-label={`Open ${f.name}`} title="Open it"><Eye size={14} /></button>
                  </li>
                );
              })}
            </ul>
          </section>
        );
      })}
      <section className="fw-where" aria-label="Where the picked ones were taken">
        <b className="fw-where-head"><MapPin size={15} aria-hidden />Where they were taken</b>
        {guesses.length > 0 && (
          <div className="fw-guesses" role="radiogroup" aria-label="The folder's guesses">
            <span className="sub">Guesses:</span>
            {guesses.map((g, i) => {
              const on = !!to && to.lat === g.lat && to.lon === g.lon;
              return <button key={i} type="button" role="radio" aria-checked={on} className={`fchip${on ? " on" : ""}`} title={g.why} onClick={() => setTo(fromGuess(g))}>{g.label || `${g.lat.toFixed(4)}, ${g.lon.toFixed(4)}`}</button>;
            })}
          </div>
        )}
        <Suspense fallback={<Skeleton height={340} />}>
          <PlaceMap dark={dark} p={p} height={340} folder={folder} value={to} onChange={setTo} />
        </Suspense>
        {!to && <p className="sub">Search a place above the map, or tap the map and press Put the place here.</p>}
      </section>
      {problem && <Problem text={problem} />}
      <div className="fw-bar" role="region" aria-label="Set the picked ones">
        <span><b>{fmt(n)}</b> picked{to ? <> · to <b>{to.label || `${to.lat.toFixed(5)}, ${to.lon.toFixed(5)}`}</b> <span className="sub">({EXACTNESS.find((x) => x.m === exactness(to.error_m).m)?.label.toLowerCase()})</span></> : ""}</span>
        <span className="fw-bar-do">
          <button type="button" className="btn primary" disabled={busy || !n || !to} onClick={() => void set()}><Check size={15} aria-hidden />
            {busy ? "Setting…" : !to ? "Choose where first" : !n ? "Pick photos first" : `Set ${fmt(n)} here`}</button>
          {n > 0 && <button type="button" className="btn ghost" onClick={() => setPicked(new Set())}>Unpick</button>}
        </span>
      </div>
      {viewing !== null && <PhotoView fileId={viewing} list={all.map((f) => ({ file_id: f.id }))} onClose={() => setViewing(null)} />}
    </div>
  );
}
