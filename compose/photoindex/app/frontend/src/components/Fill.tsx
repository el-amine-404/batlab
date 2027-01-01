import "@/styles/placestabs.css";
import "@/styles/fill.css";
import { CalendarDays, Check, ChevronDown, ChevronUp, FolderOpen, Folders, Map as MapIcon, MapPin, Play, X } from "lucide-react";
import { Suspense, lazy, useEffect, useMemo, useState } from "react";

import { FolderPlaces } from "@/components/FolderPlaces";
import { PhotoView } from "@/components/LazyPhotoView";
import { Toast, type Toasted } from "@/components/Toast";
import { Problem, Skeleton } from "@/components/ui";
import { ApiError, post } from "@/lib/api";
import { fmt, useData, type Palette } from "@/lib/hooks";
import type { Spot } from "@/components/FillMap";
import type { Chosen } from "@/components/PlaceMap";

const FillMap = lazy(() => import("@/components/FillMap"));
const PlaceMap = lazy(() => import("@/components/PlaceMap"));

type Kind = "dates" | "places";
type Level = "sure" | "likely" | "check";
type DateRow = { id: number; name: string; kind: string; taken: string; why: string; source: string };
type PlaceRow = { id: number; name: string; kind: string; lat: number; lon: number; error_m: number; why: string; from: number[]; saved: number | null; label: string };
type Row = DateRow | PlaceRow;
type Folder = { folder: string; files: Row[] };
type Part = { files: number; folders: Folder[]; more_folders: number };
type Gaps = { dates: Record<Level, Part>; places: Record<Level, Part>; missing: { date: number; place: number } };

const LEVELS: Level[] = ["sure", "likely", "check"];
const TITLE: Record<Level, string> = { sure: "Sure", likely: "Very likely", check: "Check each" };
// What each rule is and how it did when tried on the files whose date or place is known (gaps.py).
const ABOUT: Record<Kind, Record<Level, string>> = {
  dates: {
    sure: "From the file name. Tried on the 24,708 files whose name and date are both known: the same every time.",
    likely: "Every other dated photo of its folder was taken that day. Tried: the right day 99.6% of the time. Only the day is known: it is set at noon.",
    check: "From the folder's name only: the same day 60% of the time, within a week 98%. Pick the ones that are right.",
  },
  places: {
    sure: "Between two photos of its folder with a place, at most 200 m apart, taken before and after it. Tried: within 150 m 99.5% of the time.",
    likely: "A photo of its folder with a place was taken 10 minutes or less before or after it. Tried: within 150 m 97% of the time.",
    check: "The nearest photo of its folder with a place was taken 10 minutes to a day away. Tried: within 150 m only 55 to 83% of the time. Open them to check.",
  },
};
const SHOWN = 12;
const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function dateText(r: DateRow) {
  const [y, m, d] = r.taken.slice(0, 10).split("-").map(Number);
  const day = `${d} ${MONTHS[m - 1]} ${y}`;
  return r.source === "name" ? `${day}, ${r.taken.slice(11, 19)}` : `${day} (day only)`;
}
const isPlace = (r: Row): r is PlaceRow => "lat" in r;
const valueOf = (r: Row) => (isPlace(r) ? r.label || `${r.lat.toFixed(5)}, ${r.lon.toFixed(5)}` : dateText(r));

/** Fill the gaps: the dates and places missing that what is round each file says, by how sure, each with why;
 * nothing picked at first (a level, a folder or a file at a time, or all): the picked set to their guesses, or
 * their place to another one chosen on the map, one change in the History; "Not these" keeps them from coming back. */
export function FillPage({ dark, p, tab }: { dark: boolean; p: Palette; tab: Kind | "folders" }) {
  if (tab === "folders") return <FillFolders dark={dark} p={p} />;
  return <FillGaps dark={dark} p={p} tab={tab} />;
}

/** The tabs of the page, with each one's count when known. */
function FillTabs({ tab, dates, places }: { tab: Kind | "folders"; dates?: number; places?: number }) {
  const folders = useData<{ counts: Record<string, { files: number }> }>("/places/folders?limit=1", 300_000).data;
  const inFolders = folders ? Object.entries(folders.counts).reduce((s, [k, v]) => s + (k === "skipped" ? 0 : v.files), 0) : undefined;
  return (
    <div className="places-tabs" role="tablist" aria-label="What to fill in">
      <a role="tab" aria-selected={tab === "dates"} href="#/fill" className={tab === "dates" ? "on" : undefined}>
        <CalendarDays size={16} aria-hidden />Dates{dates !== undefined && <span className="n">{fmt(dates)}</span>}</a>
      <a role="tab" aria-selected={tab === "places"} href="#/fill?tab=places" className={tab === "places" ? "on" : undefined}>
        <MapPin size={16} aria-hidden />Places{places !== undefined && <span className="n">{fmt(places)}</span>}</a>
      <a role="tab" aria-selected={tab === "folders"} href="#/fill?tab=folders" className={tab === "folders" ? "on" : undefined}>
        <Folders size={16} aria-hidden />Folders{inFolders !== undefined && <span className="n">{fmt(inFolders)}</span>}</a>
    </div>
  );
}

function FillFolders({ dark, p }: { dark: boolean; p: Palette }) {
  return (
    <main className="wrap fill-page">
      <section className="card">
        <div className="places-top">
          <h1>Fill the gaps</h1>
          <FillTabs tab="folders" />
          <p className="places-kind-line">Folders where no photo says where it was taken, each with what is known of where it was. One press sets the
            folder's photos with no place; each is one change in the History, undone at once. Nothing is written into the files before step 7.</p>
        </div>
      </section>
      <FolderPlaces dark={dark} p={p} />
    </main>
  );
}

function FillGaps({ dark, p, tab }: { dark: boolean; p: Palette; tab: Kind }) {
  const data = useData<Gaps>("/gaps", 300_000);
  // Picked here: nothing at first; kept when the list is read again.
  const [flipped, setFlipped] = useState<Set<number>>(new Set());
  const [elsewhere, setElsewhere] = useState(false);
  const [toast, setToast] = useState<Toasted | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [open, setOpen] = useState<{ id: number; list: number[] } | null>(null);
  useEffect(() => { setFlipped(new Set()); setProblem(null); }, [tab]);
  const g = data.data;
  const part = g?.[tab];
  const levelOf = useMemo(() => {
    const out = new Map<number, Level>();
    if (part) for (const l of LEVELS) for (const f of part[l].folders) for (const r of f.files) out.set(r.id, l);
    return out;
  }, [part]);
  const ticked = (id: number) => flipped.has(id);
  const flip = (ids: number[], on: boolean) => setFlipped((was) => {
    const n = new Set(was);
    for (const id of ids) { if (on) n.add(id); else n.delete(id); }
    return n;
  });
  const all = [...levelOf.keys()];
  const rowOf = useMemo(() => {
    const out = new Map<number, Row>();
    if (part) for (const l of LEVELS) for (const f of part[l].folders) for (const x of f.files) out.set(x.id, x);
    return out;
  }, [part]);
  const chosen = all.filter(ticked);

  const act = async (work: () => Promise<Toasted>) => {
    setBusy(true); setProblem(null);
    try { setToast(await work()); data.reload(); } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  const setTo = (ids: number[], c: Chosen) => act(async () => {
    const r = await post<{ what: string; change?: number | null }>("/files/place", { files: ids, lat: c.lat, lon: c.lon, error_m: c.error_m, label: c.label,
      how: c.saved !== null || c.label ? "place" : "map", saved: c.saved });
    setFlipped(new Set()); setElsewhere(false);
    return { text: `${r.what || `${fmt(ids.length)} set`}.`, change: r.change ?? null };
  });
  const set = (ids: number[]) => act(async () => {
    const r = await post<{ dates: number; places: number; left: number; change: number | null; what: string }>("/gaps/fill", { [tab]: ids });
    setFlipped(new Set());
    return { text: `${r.what}.${r.left ? ` ${fmt(r.left)} no longer suggested were left.` : ""}`, change: r.change };
  });
  const notThese = (ids: number[]) => act(async () => {
    const r = await post<{ files: number }>("/gaps/dismiss", { files: ids, what: tab === "dates" ? "date" : "place" });
    return { text: `${fmt(r.files)} no longer suggested.` };
  });

  const count = (k: Kind) => (g ? LEVELS.reduce((s, l) => s + g[k][l].files, 0) : undefined);
  return (
    <main className="wrap fill-page">
      <section className="card">
        <div className="places-top">
          <h1>Fill the gaps</h1>
          <FillTabs tab={tab} dates={count("dates")} places={count("places")} />
          <p className="places-kind-line">{tab === "dates"
            ? "Files with no date, whose name or folder says when they were taken."
            : "Files with a date and no place, taken near in time to photos of the same folder that have one: they get that photo's point."}
            {" "}Nothing is set until you press Set; each Set is one change in the History, undone at once.</p>
          {g && <p className="fill-missing sub">{tab === "dates"
            ? <>{fmt(g.missing.date)} files have no date; {fmt(count("dates")!)} of them can be filled in here. <a href="#/photos?date=none">See all with no date</a></>
            : <>{fmt(g.missing.place)} files have no place; {fmt(count("places")!)} of them can be filled in here. The others are in folders with no photo that has one: see <a href="#/fill?tab=folders">Whole folders</a>.</>}</p>}
        </div>
        {problem && <Problem text={problem} />}
      </section>

      {data.error ? <Problem text={data.error} /> : !part ? <Skeleton height={420} /> : !all.length ? (
        <section className="card"><div className="empty">{tab === "dates" ? "No date left to fill in from names or folders." : "No place left to fill in from the photos taken near in time."}</div></section>
      ) : LEVELS.filter((l) => part[l].files).map((l) => (
        <section key={l} className={`card fill-level fill-${l}`} aria-labelledby={`fill-${l}`}>
          <div className="fill-level-head">
            <h2 id={`fill-${l}`}>{TITLE[l]} <span className="n">{fmt(part[l].files)}</span>
              <button type="button" className="btn small fill-pick-level" onClick={() => { const ids = part[l].folders.flatMap((f) => f.files.map((x) => x.id)); flip(ids, !ids.every(ticked)); }}>
                {part[l].folders.flatMap((f) => f.files).every((x) => ticked(x.id)) ? "Unpick these" : `Pick all ${fmt(part[l].files)}`}</button></h2>
            <p className="sub">{ABOUT[tab][l]}</p>
          </div>
          {part[l].folders.map((f) => (
            <FolderBlock key={f.folder} kind={tab} level={l} f={f} ticked={ticked} flip={flip} busy={busy} dark={dark} p={p}
              onSet={set} onNot={notThese} onOpen={(id) => setOpen({ id, list: f.files.map((r) => r.id) })} />
          ))}
          {part[l].more_folders > 0 && <p className="sub">{fmt(part[l].more_folders)} more folders come once these are done.</p>}
        </section>
      ))}

      {elsewhere && tab === "places" && chosen.length > 0 && (
        <section className="card fill-elsewhere" aria-labelledby="fill-elsewhere-h" ref={(el) => el?.scrollIntoView({ behavior: "smooth", block: "start" })}>
          <h2 id="fill-elsewhere-h">Where the {fmt(chosen.length)} picked were taken</h2>
          <p className="sub">Search a place (or one of yours), or tap the map and press Put the place here; then how exact, and Set.</p>
          <Suspense fallback={<Skeleton height={360} />}>
            <ElsewhereMap dark={dark} p={p} busy={busy} n={chosen.length} onSet={(c) => void setTo(chosen, c)} onCancel={() => setElsewhere(false)}
              fit={chosen.slice(0, 200).map((id) => rowOf.get(id)).filter((x): x is PlaceRow => !!x && isPlace(x)).map((x) => ({ lat: x.lat, lon: x.lon }))} />
          </Suspense>
        </section>
      )}
      {all.length > 0 && (
        <div className="fill-bar" role="region" aria-label="The ticked ones">
          <span className="fill-bar-n"><b>{fmt(chosen.length)}</b> of {fmt(all.length)}<span className="fill-bar-word"> picked</span></span>
          <button type="button" className="btn primary" disabled={busy || !chosen.length} onClick={() => void set(chosen)}>
            <Check size={16} aria-hidden />{busy ? "Setting…" : !chosen.length ? "Pick some first" : `Set ${fmt(chosen.length)} to ${tab === "dates" ? (chosen.length === 1 ? "its date" : "their dates") : (chosen.length === 1 ? "its guess" : "their guesses")}`}</button>
          {tab === "places" && <button type="button" className={`btn${elsewhere ? " on" : ""}`} disabled={busy || !chosen.length} onClick={() => setElsewhere(!elsewhere)}><MapIcon size={16} aria-hidden />Another place…</button>}
          <button type="button" className="btn ghost" disabled={busy || !chosen.length} onClick={() => flip(all, false)}>Unpick<span className="fill-bar-word"> all</span></button>
        </div>
      )}
      <Toast toast={toast} above onClose={() => setToast(null)} onUndone={() => data.reload()} />
      {open && <PhotoView fileId={open.id} list={open.list.map((file_id) => ({ file_id }))} onClose={() => setOpen(null)} onChanged={() => data.reload()} />}
    </main>
  );
}

/** The picked ones' place chosen on the shared map (a search, one of your places, a tap), then set. */
function ElsewhereMap({ dark, p, busy, n, fit, onSet, onCancel }: {
  dark: boolean; p: Palette; busy: boolean; n: number; fit: { lat: number; lon: number }[]; onSet: (c: Chosen) => void; onCancel: () => void;
}) {
  const [to, setTo] = useState<Chosen | null>(null);
  return (
    <>
      <PlaceMap dark={dark} p={p} height={360} value={to} onChange={setTo} fit={fit} />
      <span className="fill-elsewhere-do">
        <button type="button" className="btn primary" disabled={busy || !to} onClick={() => to && onSet(to)}><Check size={15} aria-hidden />
          {!to ? "Choose the place first" : `Set ${fmt(n)} to ${to.label || `${to.lat.toFixed(5)}, ${to.lon.toFixed(5)}`}`}</button>
        <button type="button" className="btn ghost" onClick={onCancel}>Cancel</button>
      </span>
    </>
  );
}

function FolderBlock({ kind, level, f, ticked, flip, busy, dark, p, onSet, onNot, onOpen }: {
  kind: Kind; level: Level; f: Folder; ticked: (id: number) => boolean; flip: (ids: number[], on: boolean) => void; busy: boolean;
  dark: boolean; p: Palette; onSet: (ids: number[]) => void; onNot: (ids: number[]) => void; onOpen: (id: number) => void;
}) {
  const [more, setMore] = useState(false);
  const [map, setMap] = useState(false);
  const ids = f.files.map((r) => r.id);
  const on = ids.filter(ticked);
  const parts = f.folder.split("/");
  const shown = more ? f.files : f.files.slice(0, SHOWN);
  const spots = useMemo<Spot[]>(() => {
    if (kind !== "places") return [];
    const at = new Map<string, Spot>();
    for (const r of f.files as PlaceRow[]) {
      const k = `${r.lat.toFixed(5)},${r.lon.toFixed(5)}`;
      const s = at.get(k) ?? { lat: r.lat, lon: r.lon, ids: [], on: 0 };
      s.ids.push(r.id); if (ticked(r.id)) s.on += 1;
      at.set(k, s);
    }
    return [...at.values()];
  }, [kind, f.files, ticked]);
  return (
    <div className="fill-folder">
      <div className="fill-folder-head">
        <label className="fill-all" title={on.length === ids.length ? "Unpick all of this folder" : "Pick all of this folder"}>
          <input type="checkbox" checked={on.length === ids.length} ref={(el) => { if (el) el.indeterminate = on.length > 0 && on.length < ids.length; }}
            onChange={() => flip(ids, on.length !== ids.length)} aria-label={`All ${fmt(ids.length)} of ${parts[parts.length - 1]}`} />
        </label>
        <a className="fill-folder-name" href={`#/photos?folder=${encodeURIComponent(f.folder)}&deep=false`} title="Open the folder">
          <FolderOpen size={15} aria-hidden /><span><b>{parts[parts.length - 1]}</b>{parts.length > 1 && <span className="sub"> {parts.slice(0, -1).join(" / ")}</span>}</span></a>
        <span className="sub fill-folder-n">{fmt(on.length)} of {fmt(ids.length)} picked</span>
        <span className="fill-folder-do">
          {kind === "places" && <button type="button" className={`btn small${map ? " primary" : ""}`} aria-pressed={map} onClick={() => setMap(!map)}><MapIcon size={14} aria-hidden />Map</button>}
          <button type="button" className="btn small" disabled={busy || !on.length} onClick={() => onNot(on)} title="Not suggested again for the picked ones"><X size={14} aria-hidden />Not these</button>
          <button type="button" className="btn small primary" disabled={busy || !on.length} onClick={() => onSet(on)}><Check size={14} aria-hidden />Set {fmt(on.length)}</button>
        </span>
      </div>
      {map && kind === "places" && (
        <Suspense fallback={<span className="pin-map fill-map pic-wait" />}>
          <FillMap spots={spots} dark={dark} p={p} label={`Where the photos of ${parts[parts.length - 1]} would be`}
            onSpot={(i) => { const s = spots[i]; if (s) flip(s.ids, s.on < s.ids.length); }} />
        </Suspense>
      )}
      <ul className="fill-files">
        {shown.map((r) => {
          const t = ticked(r.id);
          return (
            <li key={r.id} className={t ? "on" : undefined}>
              <button type="button" className="fill-thumb" onClick={() => onOpen(r.id)} aria-label={`Open ${r.name}`} title={r.name}>
                <img src={`/api/v1/files/${r.id}/thumb.jpg`} alt="" loading="lazy" decoding="async" width={96} height={96} />
                {r.kind === "video" && <span className="photo-video" aria-hidden><Play size={10} fill="currentColor" />Video</span>}
              </button>
              <label className="fill-tick"><input type="checkbox" checked={t} onChange={() => flip([r.id], !t)} aria-label={`${valueOf(r)} for ${r.name}`} /></label>
              <span className="fill-value">{isPlace(r) ? <MapPin size={12} aria-hidden /> : <CalendarDays size={12} aria-hidden />}{valueOf(r)}</span>
              <span className="fill-why" title={r.why}>{r.why}</span>
            </li>
          );
        })}
      </ul>
      {f.files.length > SHOWN && (
        <button type="button" className="btn small ghost" onClick={() => setMore(!more)} aria-expanded={more}>
          {more ? <><ChevronUp size={14} aria-hidden />Show fewer</> : <><ChevronDown size={14} aria-hidden />Show all {fmt(f.files.length)}</>}</button>
      )}
      {level === "check" && !on.length && <span className="sub fill-hint">Open them to check; pick the ones that are right.</span>}
    </div>
  );
}
