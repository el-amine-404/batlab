import "@/styles/shown.css";
import { ArrowLeft, Combine, ExternalLink, Map as MapIcon, Globe, Landmark, MapPin, Plus, Save, Search, Trash2, X } from "lucide-react";
import { PlacesTabs } from "@/components/PlacesTabs";
import { Crumbs } from "@/components/Crumbs";
import { useEffect, useState } from "react";

import type { Done } from "@/components/History";
import { Pager } from "@/components/Pager";
import { PhotoView } from "@/components/LazyPhotoView";
import { Problem, Skeleton } from "@/components/ui";
import { ApiError, post, request } from "@/lib/api";
import { fmt, useData } from "@/lib/hooks";

export type Shown = { id: number; name: string; city: string; country: string };
type Place = Shown & { note: string; photos: number; cover: number | null; wikidata?: string };
type Photos = { total: number; offset: number; photos: { file_id: number; path: string }[] };

const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
const where = (p: { city: string; country: string }) => [p.city, p.country].filter(Boolean).join(", ");
const LAST = "photos:last-shown";
const lastUsed = (): Shown | null => { try { return JSON.parse(sessionStorage.getItem(LAST) || "null"); } catch { return null; } };

/** Places matching what is typed (name, town or country), asked as it is typed. */
function usePlaces(text: string) {
  const [found, setFound] = useState<Place[] | null>(null);
  useEffect(() => {
    const t = setTimeout(() => request<Place[]>(`/shown?q=${encodeURIComponent(text.trim())}&limit=12`).then(setFound, () => setFound([])), 180);
    return () => clearTimeout(t);
  }, [text]);
  return found;
}

type Known = { key: string; source: "wikipedia" | "osm" | "map"; qid: string; metres?: number; ahead?: boolean | null; name: string; about: string; picture: string | null;
  lat: number; lon: number; url: string; city: string; country: string; place: number | null };
type Lookup = { suggestion: string; found: Known[]; problem?: string };
type KnownPlace = { qid: string; name: string; city: string; country: string; lat: number | null; lon: number | null; url: string };
export type NewPlace = { name: string; city: string; country: string; wikidata?: string; lat?: number | null; lon?: number | null };

/** The places a photo shows (not where it was taken: that is its GPS): a chip each, and one to add. The
 * place put last is offered again, for the photos after it. Its room is kept while the photo is read. */
/** What the photo shows, as the viewer's panel (its "What it shows" tool): the places said, each with a way to
 * take it off, the one put on the photo before, and adding another (the picker opens at once when none is said). */
export function ShownRow({ fileId, shown, ready = true, onChanged, onClose }: { fileId: number; shown: Shown[]; ready?: boolean; onChanged: (text: string) => void; onClose?: () => void }) {
  const [open, setOpen] = useState(!!onClose && shown.length === 0);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const last = lastUsed();
  const act = async (work: () => Promise<Done>, used?: Shown) => {
    setBusy(true); setProblem(null);
    try {
      const out = await work();
      if (used) sessionStorage.setItem(LAST, JSON.stringify(used));
      setOpen(false);
      onClose?.();  // as the viewer's panel, closed when done, as Place is
      onChanged(`${out.what}. History can undo it.`);
    } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  const put = (p: Shown) => act(() => post<Done>("/shown/label", { files: [fileId], place: p.id }), p);
  const make = (p: NewPlace) => act(async () => {
    const out = await post<Done & { place: number }>("/shown/label", { files: [fileId], ...p });
    sessionStorage.setItem(LAST, JSON.stringify({ id: out.place, name: p.name, city: p.city, country: p.country }));
    return out;
  });
  const off = (p: Shown) => act(() => post<Done>(`/photos/${fileId}/shown/${p.id}/remove`, {}));
  // As the viewer's panel, the picker is the panel while it is open; its Cancel closes the panel when nothing is said.
  if (onClose && open) return (
    <div className="shown-panel">
      <PlacePick fileId={fileId} exclude={shown.map((p) => p.id)} busy={busy} onPick={put} onNew={make} onCancel={() => (shown.length ? setOpen(false) : onClose())} />
      {problem && <Problem text={problem} />}
    </div>
  );
  return (
    <div className={`shown-row${onClose ? " add-face shown-panel" : ""}`} aria-busy={!ready} role={onClose ? "region" : undefined} aria-label={onClose ? "What it shows" : undefined}>
      {onClose && <button className="btn small ghost shown-close" onClick={onClose}><X size={14} aria-hidden />Close</button>}
      <span className="shown-label" title="A place the photo shows (a monument, a building, a beach), wherever it was taken from. Not the same as where it was taken: that is the GPS above">
        <Landmark size={14} aria-hidden /> What it shows:</span>
      {ready && shown.length === 0 && !open && <span className="sub">no place said yet</span>}
      {shown.map((p) => (
        <span key={p.id} className="shown-chip">
          <a href={`#/places/${p.id}`} target="_blank" rel="noopener" title={`${where(p) || p.name}: every photo of it (a new tab)`}>{p.name}</a>
          <button className="icon-btn" aria-label={`${p.name} isn't in this photo`} title="Not in this photo" onClick={() => off(p)} disabled={busy}><X size={12} /></button>
        </span>
      ))}
      {ready && last && !shown.some((p) => p.id === last.id) && !open &&
        <button className="btn small" onClick={() => put(last)} disabled={busy} title="The place put on the photo before">
          <Plus size={14} aria-hidden />{last.name} again</button>}
      <button className={`btn small${open ? " primary" : ""}`} onClick={() => setOpen(!open)} aria-expanded={open} disabled={!ready}
        title="A place in the photo (a monument, a building, a beach), whoever took it from wherever: its GPS says where it was taken">
        <Plus size={14} aria-hidden />{shown.length ? "Another place it shows" : "Say a place it shows"}</button>
      {open && <PlacePick fileId={fileId} exclude={shown.map((p) => p.id)} busy={busy} onPick={put} onNew={make} onCancel={() => setOpen(false)} />}
      {problem && <Problem text={problem} />}
    </div>
  );
}

/** Pick a place: the ones saved first, as typed; not there, a search of the known places (Wikipedia: only the
 * words typed are sent, and the town and country if given), each with its picture and a link to read about
 * it; or a place of your own (grandfather's farm). The town and country are filled from the photo's GPS,
 * worked out on lab2, and can be changed or emptied. */
function PlacePick({ fileId, exclude, busy, onPick, onNew, onCancel }: {
  fileId?: number; exclude: number[]; busy: boolean; onPick: (p: Shown) => void; onNew: (p: NewPlace) => void; onCancel: () => void;
}) {
  const [text, setText] = useState("");
  const [draft, setDraft] = useState<(NewPlace & { from?: Known }) | null>(null);
  const [city, setCity] = useState("");
  const [country, setCountry] = useState("");
  const [fromGps, setFromGps] = useState(false);
  const [online, setOnline] = useState<Lookup | null | "asking">(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [taking, setTaking] = useState<string | null>(null);
  const found = usePlaces(text);
  // Near where the photo was taken (from the map on lab2, and Wikipedia's with a point rounded to 1 km).
  const [close, setClose] = useState<{ found: Known[]; has_gps: boolean; direction: number | null; problem: string } | null>(null);
  useEffect(() => {
    if (fileId === undefined) return;
    request<{ found: Known[]; has_gps: boolean; direction: number | null; problem: string }>(`/photos/${fileId}/nearby`)
      .then(setClose, () => setClose({ found: [], has_gps: false, direction: null, problem: "" }));
  }, [fileId]);
  const typed = text.trim().replace(/\s+/g, " ");
  const shown = (found ?? []).filter((p) => !exclude.includes(p.id));
  const exact = shown.some((p) => p.name.toLowerCase() === typed.toLowerCase());
  useEffect(() => {
    if (fileId === undefined) return;
    request<{ city: string; country: string }>(`/photos/${fileId}/where`).then((w) => {
      if (w.city || w.country) { setCity(w.city); setCountry(w.country); setFromGps(true); }
    }, () => undefined);
  }, [fileId]);
  useEffect(() => { setOnline(null); }, [typed]);
  const ask = async (words = typed) => {
    if (!words) return;
    setOnline("asking"); setProblem(null);
    try {
      setOnline(await request<Lookup>(`/shown/lookup?q=${encodeURIComponent(words)}&city=${encodeURIComponent(city)}&country=${encodeURIComponent(country)}`));
    } catch (e) { setProblem(said(e)); setOnline(null); }
  };
  const take = async (k: Known) => {
    if (k.place) { onPick({ id: k.place, name: k.name, city: "", country: "" }); return; }
    const base = { from: k, name: k.name, city: k.city || city, country: k.country || country, wikidata: k.qid || undefined, lat: k.lat, lon: k.lon };
    if (k.source === "map") { setDraft(base); return; }  // near the photo: its town is the photo's
    if (!k.qid || k.city) { setDraft(base); return; }  // the map says its town already
    setTaking(k.key); setProblem(null);
    try {
      const d = await request<KnownPlace>(`/shown/lookup/${k.qid}`);
      setDraft({ ...base, name: d.name || k.name, city: d.city || base.city, country: d.country || base.country, lat: d.lat ?? k.lat, lon: d.lon ?? k.lon });
    } catch (e) { setProblem(said(e)); } finally { setTaking(null); }
  };
  const asking = online === "asking";
  const answer = online && online !== "asking" ? online : null;
  return (
    <div className="add-face shown-pick" role="region" aria-label="A place shown in the photo"
      onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onCancel(); } }}>
      <div className="shown-pick-head">
        <b>{draft ? (draft.from ? "Check it, then save" : "A place of your own") : "Which place does the photo show?"}</b>
        <button type="button" className="btn small ghost" onClick={onCancel} disabled={busy}><X size={14} aria-hidden />Cancel</button>
      </div>
      {!draft ? (
        <>
          <label className="tree-search-box"><Search size={15} aria-hidden />
            <input autoFocus value={text} onChange={(e) => setText(e.target.value)} maxLength={120} autoComplete="off"
              onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); if (shown[0] && shown[0].name.toLowerCase() === typed.toLowerCase()) onPick(shown[0]); else ask(); } }}
              placeholder="The place: Eiffel Tower, the old medina, grandfather's farm…" /></label>
          <ul className="name-list in-pop shown-saved" aria-label="Places saved">
            {shown.map((p) => (
              <li key={p.id} role="option" aria-selected={false}>
                <button type="button" onClick={() => onPick(p)} disabled={busy}>
                  <MapPin size={16} aria-hidden /><span><b>{p.name}</b> <span className="sub">{[where(p), `${fmt(p.photos)} photos`, p.wikidata ? "known place" : ""].filter(Boolean).join(" · ")}</span></span>
                </button>
              </li>
            ))}
            {!typed && shown.length === 0 && <li className="name-list-head">{(found ?? []).length ? "Type the place's name." : "No places yet: type the name of the first."}</li>}
            {typed && shown.length === 0 && found && <li className="name-list-head">None saved by that name.</li>}
          </ul>
          {!typed && fileId !== undefined && (close === null || close.has_gps) && (
            <div className="shown-online">
              <p className="sub"><b>Near where this photo was taken</b>{close?.direction != null ? " · what the camera faced first" : ""}</p>
              <ul className="known-list" aria-busy={close === null} aria-label="Known places near where the photo was taken">
                {close === null && [0, 1, 2].map((i) => <li key={i} className="known"><span className="pic-wait known-pic" /><span><span className="text-wait" style={{ width: 200, height: 14 }} /></span></li>)}
                {close && close.found.length === 0 && <li className="name-list-head">No known place within 500 m on the map. Type its name instead.</li>}
                {close?.found.slice(0, 8).filter((k) => !exclude.includes(k.place ?? -1)).map((k) => (
                  <li key={k.key} className="known">
                    {k.picture ? <img className="known-pic" src={k.picture} alt="" width={64} height={64} loading="lazy" /> : <span className="known-pic none"><MapPin size={20} aria-hidden /></span>}
                    <span className="known-text"><b>{k.name}</b>
                      <span className="sub">{[k.about, k.metres !== undefined ? `${fmt(k.metres)} m away` : "", k.ahead ? "in front of the camera" : "", k.place ? "saved already" : ""].filter(Boolean).join(" · ")}</span></span>
                    {k.source === "wikipedia"
                      ? <a className="btn small ghost" href={k.url} target="_blank" rel="noopener noreferrer" title="Read about it (Wikipedia, a new tab)"><ExternalLink size={14} aria-hidden />About</a>
                      : <a className="btn small ghost" href={k.url} target="_blank" rel="noopener noreferrer" title="See it on OpenStreetMap (a new tab: that site then sees this point)"><MapIcon size={14} aria-hidden />Map</a>}
                    <button type="button" className="btn small primary" onClick={() => take(k)} disabled={busy || taking !== null}>
                      {taking === k.key ? "Getting its town…" : k.place ? "Use it" : "This one"}</button>
                  </li>
                ))}
              </ul>
              {close && <p className="note">From the map on lab2 (© OpenStreetMap contributors){close.found.some((k) => k.source === "wikipedia") ? " and Wikipedia (asked with the place rounded to about 1 km)" : ""}. Not there? Type its name above. {close.problem}</p>}
            </div>
          )}
          {typed && (
            <div className="shown-online">
              <div className="shown-where">
                <label className="sub">Country <input value={country} onChange={(e) => { setCountry(e.target.value); setFromGps(false); }} maxLength={80} placeholder="optional" /></label>
                <label className="sub">Town <input value={city} onChange={(e) => { setCity(e.target.value); setFromGps(false); }} maxLength={80} placeholder="optional" /></label>
                <button type="button" className="btn small" onClick={() => ask()} disabled={asking || busy}>
                  <Globe size={14} aria-hidden />{asking ? "Searching…" : "Search known places"}</button>
                {!exact && <button type="button" className="btn small ghost" onClick={() => setDraft({ name: typed, city, country })} disabled={busy} title="A place of your own, not a known one">
                  <Plus size={14} aria-hidden />New place: “{typed}”</button>}
              </div>
              {fromGps && <p className="note">Country and town from the photo's GPS (worked out on lab2): they make the search sharper; empty them to search everywhere.</p>}
              {answer?.suggestion && answer.suggestion.toLowerCase() !== typed.toLowerCase() &&
                <p className="note">Also searched: <b>{answer.suggestion}</b> (Wikipedia's spelling). <button type="button" className="link-btn" onClick={() => setText(answer.suggestion)}>Use it</button></p>}
              {(asking || answer) && (
                <ul className="known-list" aria-busy={asking} aria-label="Known places">
                  {asking && [0, 1, 2].map((i) => <li key={i} className="known"><span className="pic-wait known-pic" /><span><span className="text-wait" style={{ width: 180, height: 14 }} /></span></li>)}
                  {answer && answer.found.length === 0 && <li className="name-list-head">No known place by that name{country ? ` in ${country}` : ""}. Check the spelling, try fewer words or no town, or make it a place of your own.</li>}
                  {answer?.found.map((k) => (
                    <li key={k.key} className="known">
                      {k.picture ? <img className="known-pic" src={k.picture} alt="" width={64} height={64} loading="lazy" /> : <span className="known-pic none"><MapPin size={20} aria-hidden /></span>}
                      <span className="known-text"><b>{k.name}</b><span className="sub">{k.about || "a place"}{k.place ? " · saved already" : ""}</span></span>
                      {k.source === "osm"
                        ? <a className="btn small ghost" href={k.url} target="_blank" rel="noopener noreferrer" title="See it on OpenStreetMap (a new tab)"><MapIcon size={14} aria-hidden />Map</a>
                        : <a className="btn small ghost" href={k.url} target="_blank" rel="noopener noreferrer" title="Read about it (Wikipedia, a new tab)"><ExternalLink size={14} aria-hidden />About</a>}
                      <button type="button" className="btn small primary" onClick={() => take(k)} disabled={busy || taking !== null}>
                        {taking === k.key ? "Getting its town…" : k.place ? "Use it" : "This one"}</button>
                    </li>
                  ))}
                </ul>
              )}
              {answer && <p className="note">From Wikipedia and OpenStreetMap (© OpenStreetMap contributors). {answer.problem}</p>}
              {problem && <Problem text={problem} />}
            </div>
          )}
        </>
      ) : (
        <form className="shown-new" onSubmit={(e) => { e.preventDefault(); const { from: _from, ...p } = draft; void _from; if (p.name.trim()) onNew({ ...p, name: p.name.trim() }); }}>
          <label className="sub">Name <input autoFocus value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} maxLength={120} /></label>
          <label className="sub">Country <input value={draft.country} onChange={(e) => setDraft({ ...draft, country: e.target.value })} maxLength={80} placeholder="France" /></label>
          <label className="sub">Town <input value={draft.city} onChange={(e) => setDraft({ ...draft, city: e.target.value })} maxLength={80} placeholder="Paris" /></label>
          {draft.from && <p className="note">{draft.from.about}, from {draft.from.source === "wikipedia" ? "Wikipedia" : "OpenStreetMap"} <a href={draft.from.url} target="_blank" rel="noopener noreferrer">(see it)</a>. Change the name as you like it written: it stays tied to that place.</p>}
          <p className="note">{fromGps && !draft.from ? "Filled from the photo's GPS. " : ""}Town and country are written with the place into the photo later (the place shown, not where it was taken). They also tell apart two places of one name.</p>
          <span className="add-face-do">
            <button className="btn primary small" disabled={busy}><Save size={14} aria-hidden />Save the place</button>
            <button type="button" className="btn small ghost" onClick={() => setDraft(null)} disabled={busy}><ArrowLeft size={14} aria-hidden />Back</button>
          </span>
        </form>
      )}
    </div>
  );
}

// ---- #/places: every place shown, searched; #/places/<id>: its photos ------------------------------------------

export function PlacesPage({ path }: { path: string }) {
  const id = Number(path.split("/")[2]);
  return <main className="wrap">{id ? <OnePlace key={id} id={id} /> : <AllPlaces />}</main>;
}

function AllPlaces() {
  const [text, setText] = useState("");
  const found = usePlaces(text);
  return (
    <section className="card" aria-labelledby="places-h">
      <PlacesTabs active="shown" count={found?.length} />
      <label className="tree-search-box places-search"><Search size={15} aria-hidden />
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search a place, a town, a country" aria-label="Search a place" autoFocus /></label>
      {!found ? <Skeleton height={240} /> : found.length === 0 ? (
        <div className="empty">{text.trim() ? "No place of that name." : "None yet. Open a photo, then \u201cSay a place it shows\u201d under it (a monument, a building, a beach seen in it)."}</div>
      ) : (
        <div className="places-grid">
          {found.map((p) => (
            <a key={p.id} className="place-card" href={`#/places/${p.id}`}>
              {p.cover ? <img src={`/api/v1/files/${p.cover}/thumb.jpg`} alt="" loading="lazy" /> : <span className="place-none"><MapPin size={28} aria-hidden /></span>}
              <span><b>{p.name}</b><span className="sub">{[where(p), `${fmt(p.photos)} ${p.photos === 1 ? "photo" : "photos"}`].filter(Boolean).join(" · ")}</span></span>
            </a>
          ))}
        </div>
      )}
    </section>
  );
}

const PAGE = 96;

function OnePlace({ id }: { id: number }) {
  const place = useData<Place>(`/shown/${id}`);
  const [page, setPage] = useState(0);
  const photos = useData<Photos>(`/shown/${id}/photos?offset=${page * PAGE}&limit=${PAGE}`);
  const [open, setOpen] = useState<number | null>(null);
  const [edit, setEdit] = useState<{ name: string; city: string; country: string; note: string } | null>(null);
  const [joining, setJoining] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const p = place.data;
  const act = async (work: () => Promise<Done>, then?: () => void) => {
    setBusy(true); setProblem(null);
    try {
      const out = await work();
      setNote(`${out.what}. History (People → History) can undo it.`);
      setEdit(null); setJoining(false);
      if (then) then(); else { place.reload(); photos.reload(); }
    } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  const list = (photos.data?.photos ?? []).map((x) => ({ file_id: x.file_id }));
  return (
    <section className="card" aria-labelledby="place-h">
      <Crumbs items={[{ label: "Places", href: "#/places" }, { label: p ? p.name : "…" }]} />
      {place.error ? <Problem text={place.error} /> : !p ? <Skeleton height={300} /> : (
        <>
          <div className="head">
            <div>
              <h1 id="place-h" style={{ fontSize: "var(--text-xl)", margin: 0 }}>{p.name}</h1>
              <div className="sub">{[where(p), `${fmt(p.photos)} ${p.photos === 1 ? "photo" : "photos"}`].filter(Boolean).join(" · ")}</div>
              {p.wikidata && <a className="sub" href={`https://www.wikidata.org/wiki/${p.wikidata}`} target="_blank" rel="noopener noreferrer">A known place: about it <ExternalLink size={12} aria-hidden /></a>}
              {p.note && <p className="note" style={{ whiteSpace: "pre-line" }}>{p.note}</p>}
            </div>
            <div className="tools">
              <button className="btn" onClick={() => setEdit(edit ? null : { name: p.name, city: p.city, country: p.country, note: p.note })} aria-expanded={!!edit}>Rename, town, note</button>
              <button className="btn" onClick={() => setJoining(!joining)} aria-expanded={joining} title="The same place named twice: its photos go to the other, and this one goes"><Combine size={16} aria-hidden />Join to another</button>
              {p.photos === 0 && <button className="btn" onClick={() => act(() => post<Done>(`/shown/${id}/delete`, {}), () => { location.hash = "#/places"; })} disabled={busy}><Trash2 size={16} aria-hidden />Delete</button>}
            </div>
          </div>
          {edit && (
            <form className="shown-new place-edit" onSubmit={(e) => { e.preventDefault(); act(() => request<Done>(`/shown/${id}`, { method: "PUT", body: JSON.stringify(edit) })); }}>
              <label className="sub">Name <input value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} maxLength={120} /></label>
              <label className="sub">Town <input value={edit.city} onChange={(e) => setEdit({ ...edit, city: e.target.value })} maxLength={80} /></label>
              <label className="sub">Country <input value={edit.country} onChange={(e) => setEdit({ ...edit, country: e.target.value })} maxLength={80} /></label>
              <label className="sub">Note <textarea value={edit.note} onChange={(e) => setEdit({ ...edit, note: e.target.value })} maxLength={2000} rows={2} /></label>
              <span className="add-face-do"><button className="btn primary small" disabled={busy}><Save size={14} aria-hidden />Save</button>
                <button type="button" className="btn small ghost" onClick={() => setEdit(null)}>Cancel</button></span>
            </form>
          )}
          {joining && <JoinPlace id={id} name={p.name} busy={busy} onJoin={(into) => act(() => post<Done>(`/shown/${id}/join`, { into: into.id }), () => { location.hash = `#/places/${into.id}`; })} />}
          {note && <p className="photo-note in-page" role="status">{note}<button className="icon-btn" aria-label="Close" onClick={() => setNote(null)}><X size={14} /></button></p>}
          {problem && <Problem text={problem} />}
          {photos.data && photos.data.total > PAGE && <Pager page={page} size={PAGE} total={photos.data.total} onPage={setPage} label="Pages of photos" />}
          {!photos.data ? <Skeleton height={300} /> : (
            <div className="places-photos">
              {photos.data.photos.map((x) => (
                <button key={x.file_id} className="place-photo" onClick={() => setOpen(x.file_id)} title={x.path}>
                  <img src={`/api/v1/files/${x.file_id}/thumb.jpg`} alt={x.path.split("/").pop()} loading="lazy" />
                </button>
              ))}
            </div>
          )}
          {open !== null && <PhotoView fileId={open} list={list} onClose={() => setOpen(null)} onChanged={() => { place.reload(); photos.reload(); }} />}
        </>
      )}
    </section>
  );
}

function JoinPlace({ id, name, busy, onJoin }: { id: number; name: string; busy: boolean; onJoin: (into: Place) => void }) {
  const [text, setText] = useState("");
  const found = (usePlaces(text) ?? []).filter((p) => p.id !== id);
  return (
    <div className="add-face shown-pick">
      <span className="sub">Join {name} to (its photos go there; one Undo in the history puts it back):</span>
      <label className="tree-search-box"><Search size={15} aria-hidden /><input autoFocus value={text} onChange={(e) => setText(e.target.value)} placeholder="The other place" /></label>
      <ul className="name-list in-pop">{found.map((p) => (
        <li key={p.id}><button type="button" onClick={() => onJoin(p)} disabled={busy}><MapPin size={16} aria-hidden />
          <span><b>{p.name}</b> <span className="sub">{[where(p), `${fmt(p.photos)} photos`].filter(Boolean).join(" · ")}</span></span></button></li>
      ))}</ul>
    </div>
  );
}
