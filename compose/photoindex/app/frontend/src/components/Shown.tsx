import { ArrowLeft, Combine, Landmark, MapPin, Plus, Save, Search, Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";

import type { Done } from "@/components/History";
import { Pager } from "@/components/Pager";
import { PhotoView } from "@/components/PhotoView";
import { Problem, Skeleton } from "@/components/ui";
import { ApiError, post, request } from "@/lib/api";
import { fmt, useData } from "@/lib/hooks";

export type Shown = { id: number; name: string; city: string; country: string };
type Place = Shown & { note: string; photos: number; cover: number | null };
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

/** The places a photo shows (not where it was taken: that is its GPS): a chip each, and one to add. The
 * place put last is offered again, for the photos after it. */
export function ShownRow({ fileId, shown, onChanged }: { fileId: number; shown: Shown[]; onChanged: (text: string) => void }) {
  const [open, setOpen] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const last = lastUsed();
  const act = async (work: () => Promise<Done>, used?: Shown) => {
    setBusy(true); setProblem(null);
    try {
      const out = await work();
      if (used) sessionStorage.setItem(LAST, JSON.stringify(used));
      setOpen(false);
      onChanged(`${out.what}. History can undo it.`);
    } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  const put = (p: Shown) => act(() => post<Done>("/shown/label", { files: [fileId], place: p.id }), p);
  const make = (name: string, city: string, country: string) => act(async () => {
    const out = await post<Done & { place: number }>("/shown/label", { files: [fileId], name, city, country });
    sessionStorage.setItem(LAST, JSON.stringify({ id: out.place, name, city, country }));
    return out;
  });
  const off = (p: Shown) => act(() => post<Done>(`/photos/${fileId}/shown/${p.id}/remove`, {}));
  return (
    <div className="shown-row">
      <span className="sub"><Landmark size={14} aria-hidden /> Shows</span>
      {shown.map((p) => (
        <span key={p.id} className="shown-chip">
          <a href={`#/places/${p.id}`} target="_blank" rel="noopener" title={`${where(p) || p.name}: every photo of it (a new tab)`}>{p.name}</a>
          <button className="icon-btn" aria-label={`${p.name} isn't in this photo`} title="Not in this photo" onClick={() => off(p)} disabled={busy}><X size={12} /></button>
        </span>
      ))}
      {last && !shown.some((p) => p.id === last.id) && !open &&
        <button className="btn small" onClick={() => put(last)} disabled={busy} title="The place put on the photo before">
          <Plus size={14} aria-hidden />{last.name} again</button>}
      <button className={`btn small${open ? " primary" : ""}`} onClick={() => setOpen(!open)} aria-expanded={open}
        title="A place in the photo (a monument, a building, a beach), whoever took it from wherever: its GPS says where it was taken">
        <MapPin size={14} aria-hidden />{shown.length ? "Another place" : "Place shown"}</button>
      {open && <PlacePick exclude={shown.map((p) => p.id)} busy={busy} onPick={put} onNew={make} onCancel={() => setOpen(false)} />}
      {problem && <Problem text={problem} />}
    </div>
  );
}

function PlacePick({ exclude, busy, onPick, onNew, onCancel }: {
  exclude: number[]; busy: boolean; onPick: (p: Shown) => void; onNew: (name: string, city: string, country: string) => void; onCancel: () => void;
}) {
  const [text, setText] = useState("");
  const [making, setMaking] = useState(false);
  const [city, setCity] = useState("");
  const [country, setCountry] = useState("");
  const found = usePlaces(text);
  const typed = text.trim().replace(/\s+/g, " ");
  const shown = (found ?? []).filter((p) => !exclude.includes(p.id));
  const exact = shown.some((p) => p.name.toLowerCase() === typed.toLowerCase());
  return (
    <div className="add-face shown-pick" role="region" aria-label="A place shown in the photo"
      onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onCancel(); } }}>
      {!making ? (
        <>
          <label className="tree-search-box"><Search size={15} aria-hidden />
            <input autoFocus value={text} onChange={(e) => setText(e.target.value)} maxLength={120} placeholder="The place: Eiffel Tower, the old medina, grandfather's farm…" autoComplete="off" /></label>
          <ul className="name-list in-pop" role="listbox">
            {shown.map((p) => (
              <li key={p.id} role="option" aria-selected={false}>
                <button type="button" onClick={() => onPick(p)} disabled={busy}>
                  <MapPin size={16} aria-hidden /><span><b>{p.name}</b> <span className="sub">{[where(p), `${fmt(p.photos)} photos`].filter(Boolean).join(" · ")}</span></span>
                </button>
              </li>
            ))}
            {typed && !exact && <li><button type="button" onClick={() => setMaking(true)} disabled={busy}><Plus size={14} aria-hidden /><span><b>New place: “{typed}”</b></span></button></li>}
            {!typed && shown.length === 0 && <li className="name-list-head">{(found ?? []).length ? "Type the place's name." : "No places yet: type the name of the first."}</li>}
          </ul>
        </>
      ) : (
        <form className="shown-new" onSubmit={(e) => { e.preventDefault(); onNew(typed, city, country); }}>
          <b>{typed}</b>
          <label className="sub">Town <input value={city} onChange={(e) => setCity(e.target.value)} maxLength={80} placeholder="Paris" /></label>
          <label className="sub">Country <input value={country} onChange={(e) => setCountry(e.target.value)} maxLength={80} placeholder="France" /></label>
          <p className="note">Town and country are written with the place into the photo later (the place shown, not where it was taken). They also tell apart two places of one name.</p>
          <span className="add-face-do">
            <button className="btn primary small" disabled={busy}><Save size={14} aria-hidden />Save the place</button>
            <button type="button" className="btn small ghost" onClick={() => setMaking(false)} disabled={busy}>Back</button>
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
      <div className="head">
        <div>
          <h1 id="places-h" style={{ fontSize: 22, margin: 0 }}>Places</h1>
          <div className="sub" style={{ maxWidth: "75ch" }}>
            The places photos show, as you named them in the photo view (Place shown): the Eiffel Tower taken from across the river is the Eiffel Tower here,
            where the photo's GPS says where it was taken. Nothing is written to the photos from here: places go into them later, with the names.
          </div>
        </div>
      </div>
      <label className="tree-search-box places-search"><Search size={15} aria-hidden />
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search a place, a town, a country" aria-label="Search a place" autoFocus /></label>
      {!found ? <Skeleton height={240} /> : found.length === 0 ? (
        <div className="empty">{text.trim() ? "No place of that name." : "No places yet. Open a photo (People → a face → the whole photo), then Place shown."}</div>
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
      <nav className="trail" style={{ marginBottom: 12 }}><a href="#/places"><ArrowLeft size={14} aria-hidden /> Places</a></nav>
      {place.error ? <Problem text={place.error} /> : !p ? <Skeleton height={300} /> : (
        <>
          <div className="head">
            <div>
              <h1 id="place-h" style={{ fontSize: 22, margin: 0 }}>{p.name}</h1>
              <div className="sub">{[where(p), `${fmt(p.photos)} ${p.photos === 1 ? "photo" : "photos"}`].filter(Boolean).join(" · ")}</div>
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
