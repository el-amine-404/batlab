import "@/styles/photos.css";
import { Cake, CalendarDays, Check, Play, Maximize2, ArrowDownUp, Calendar, Camera, CheckSquare, ChevronDown, ChevronRight, Folder, RotateCcw, CircleHelp, Columns3, FolderOpen, SlidersHorizontal, Image as ImageIcon, LayoutGrid, Landmark, List, MapPin, RotateCw, ScanFace, ScanSearch, Search, Sparkles, UserRound, Users, X } from "lucide-react";
import { Fragment, memo, useEffect, useMemo, useRef, useState } from "react";

import { BulkBar, usePicked } from "@/components/Bulk";
import { Crumbs } from "@/components/Crumbs";
import { Pager } from "@/components/Pager";
import { PhotoView, preloadPhotoView, preloadWhenIdle } from "@/components/LazyPhotoView";
import { Problem, Skeleton } from "@/components/ui";
import { Tip } from "@/components/Tip";
import { Toast, type Toasted } from "@/components/Toast";
import { post, request } from "@/lib/api";
import { fmt, useData, useDismiss, usePersisted, useSmall } from "@/lib/hooks";
import { usePickGestures, type Mods } from "@/lib/pickGestures";
import { PeopleFilter } from "@/components/PeopleFilter";
import { SearchBox } from "@/components/SearchBox";
import "@/styles/search.css";

type Value = { id: string; label: string; hint: string; count: number };
type Facet = { key: string; values: Value[] };
type File = {
  id: number; path: string; name: string; folder: string; kind: "photo" | "video"; date: string | null;
  /** Each facet's value: place, from, date, faces, filter, turn, shown (browse.FACETS). */
  is: Record<string, string>; error_m: number | null; faces_n: number; to_name: number; small_faces?: number;
  people: { key: string; name: string }[]; size: number; duration: number | null; camera: string;
  /** The folder it is in on disk, when it is to be moved to folder (in step 7). */
  moved_from?: string | null;
  /** Quarters turned right here (step 7 writes it). */
  turn: number;
  /** Maybe turned: the quarters clockwise the turn model would turn it (turns.py). */
  turn_fix?: number;
};
type Found = { total: number; offset: number; facets: Facet[]; files: File[]; people?: { key: string; count: number }[] };
type Person = { key: string; name: string; faces: number[] };

// What each facet is, in a word, with what it means on hover.
const FACET: Record<string, { label: string; icon: typeof MapPin; hint: string }> = {
  kind: { label: "Kind", icon: ImageIcon, hint: "Photo or video" },
  place: { label: "Place", icon: MapPin, hint: "Where it was taken, and how sure: the GPS, and its GPSHPositioningError (how far off it may be)" },
  from: { label: "Place from", icon: MapPin, hint: "Who said where it was taken: the camera, a photo tool, or here" },
  date: { label: "Date", icon: Calendar, hint: "When it was taken, and how much of it is known" },
  faces: { label: "Faces", icon: ScanFace, hint: "The faces found or drawn, and whether they are named" },
  filter: { label: "Filter", icon: Sparkles, hint: "A filter or effect (like Snapchat's) changed how it looks" },
  turn: { label: "Turned", icon: RotateCw, hint: "The turn model's guess: maybe turned (to look at), turned by itself (two checks agreed), or upright" },
  shown: { label: "Shows", icon: Landmark, hint: "A monument or building it shows, said here" },
};
// What can be shown on each photo: chosen with Labels, kept in this browser.
const LABELS = [
  ["place", "Place and how sure"], ["date", "Date"], ["faces", "Faces"], ["people", "People"], ["turn", "Maybe turned"],
  ["filter", "Filter"], ["shown", "Place shown"], ["camera", "Camera"], ["size", "Size"], ["path", "Folder"],
] as const;
type Label = (typeof LABELS)[number][0];
const DEFAULT_LABELS: Label[] = ["place", "date", "faces", "people", "turn", "filter"];
const SORTS = [["date", "Oldest first"], ["date_desc", "Newest first"], ["name", "Folder and name"], ["faces", "Most faces"], ["size", "Biggest"]] as const;
const SIZES = [60, 120, 240, 480] as const;
const PLACE_SHORT: Record<string, string> = { exact: "Exact", "1km": "~1 km", "5km": "~5 km", "50km": "~50 km", none: "No place" };
const FROM_SHORT: Record<string, string> = { file: "camera", sidecar: "photo tool", set: "set here", none: "" };

/** The filters as the address has them: #/photos?place=none,5km&faces=to_name&folder=…&page=2. */
const readQuery = (hash: string) => new URLSearchParams(hash.split("?")[1] ?? "");
function writeQuery(q: URLSearchParams) {
  const text = q.toString().replace(/%2C/g, ",").replace(/%2F/g, "/");
  const next = `#/photos${text ? `?${text}` : ""}`;
  if (next !== location.hash) location.hash = next;
}
const bytes = (n: number) => (n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.round(n / 1e3)} kB`);

/** #/photos: every photo and video with what is known of it; filter on any of it, to find and fix them. */
type Ages = { birth: string; sure: boolean; ages: { age: number; count: number }[]; no_date: number; before_birth: number };
const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const dayWords = (d: string) => { const [y, m, dd] = d.split("-").map(Number); return m ? `${dd} ${MONTH_NAMES[m - 1]} ${y}` : d; };
const ageWords = (a: number) => (a === 0 ? "under 1" : `${a}`);

export function PhotosPage({ path }: { path: string }) {
  useEffect(preloadWhenIdle, []);
  const narrow = useSmall(900);
  const q = readQuery(path);
  const page = Math.max(0, Number(q.get("page") ?? 1) - 1) || 0;
  const [sizeText, setSizeText] = usePersisted("photos:per-page", "120", SIZES.map(String));
  const size = Number(sizeText);
  const [view, setView] = usePersisted("photos:view", "grid", ["grid", "list"] as const);
  const [labelsText, setLabelsText] = useState(() => localStorage.getItem("photos:photos:labels") ?? DEFAULT_LABELS.join(","));
  const labels = useMemo(() => new Set(labelsText.split(",").filter(Boolean) as Label[]), [labelsText]);
  const setLabels = (next: Set<Label>) => { const t = LABELS.map(([k]) => k).filter((k) => next.has(k)).join(","); localStorage.setItem("photos:photos:labels", t); setLabelsText(t); };
  const [picked, setPicked] = usePicked();
  const onlyPicked = q.get("picked") === "1";
  const api = new URLSearchParams(q);
  api.delete("page");
  api.delete("picked");
  api.delete("atname");
  if (onlyPicked) api.set("ids", [...picked].join(",") || "0");
  api.set("offset", String(page * size));
  api.set("limit", String(size));
  const { data, error, reload, fresh } = useData<Found>(`/library/files?${api.toString()}`, 300_000);
  // "Load more" (on phones, in place of page numbers): the next pages, added under this one; gone when the
  // filters or the page change.
  const [more, setMore] = useState<{ key: string; files: File[] }>({ key: "", files: [] });
  const [loading, setLoading] = useState(false);
  const moreKey = api.toString();
  const added = more.key === moreKey ? more.files : [];
  const loadMore = () => {
    const next = new URLSearchParams(api);
    next.set("offset", String(page * size + size + added.length));
    setLoading(true);
    request<Found>(`/library/files?${next.toString()}`)
      .then((r) => setMore({ key: moreKey, files: [...added, ...r.files] }))
      .finally(() => setLoading(false));
  };
  const [sheet, setSheet] = useState(false);
  useEffect(() => {
    if (!sheet) return;
    document.body.classList.add("no-scroll");
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") setSheet(false); };
    window.addEventListener("keydown", key);
    return () => { document.body.classList.remove("no-scroll"); window.removeEventListener("keydown", key); };
  }, [sheet]);
  const everyone = useData<{ people: Person[] }>("/people/names", 300_000).data?.people ?? [];
  const [open, setOpen] = useState<number | null>(null);
  const setWords = (w: string) => set({ q: w.trim() || null });
  const set = (changes: Record<string, string | null>, keepPage = false) => {
    const next = new URLSearchParams(q);
    for (const [k, v] of Object.entries(changes)) { if (v) next.set(k, v); else next.delete(k); }
    if (!keepPage) next.delete("page");
    writeQuery(next);
  };
  const toggle = (facet: string, value: string) => {
    const now = (q.get(facet) ?? "").split(",").filter(Boolean);
    set({ [facet]: (now.includes(value) ? now.filter((v) => v !== value) : [...now, value]).join(",") });
  };
  const folder = q.get("folder") ?? "";
  const people = (q.get("people") ?? "").split(",").filter(Boolean);
  const nameOf = (k: string) => everyone.find((p) => p.key === k)?.name ?? k;
  const chosen = (data?.facets ?? []).flatMap((f) => (q.get(f.key) ?? "").split(",").filter(Boolean).map((v) => ({ facet: f.key, value: f.values.find((x) => x.id === v) })))
    .filter((c): c is { facet: string; value: Value } => !!c.value);
  const camera = q.get("camera") ?? "";
  const shows = q.get("shows") ?? "";
  const showsPlace = useData<{ name: string }>(shows ? `/shown/${shows}` : null, 3_600_000).data;
  const at = q.get("at") ?? "";
  const look = q.get("look") ?? "";
  // One person picked: the ages they have in their photos (from the tree's birth date), to keep one.
  const agedKey = people.length === 1 ? people[0] : "";
  const ageRow = useData<{ ages: Ages | null }>(agedKey ? `/people/${agedKey}/ages` : null, 300_000).data?.ages ?? null;
  const age = agedKey ? q.get("age") ?? "" : "";
  const day = q.get("day") ?? "";
  const sort = q.get("sort") ?? (look ? "match" : "date");
  const any = chosen.length > 0 || !!folder || people.length > 0 || !!q.get("q") || !!q.get("year") || !!camera || onlyPicked || !!shows || !!at || !!look || !!q.get("ids") || !!age || !!day;
  const files = useMemo(() => [...(data?.files ?? []), ...added], [data, added]);
  const steps = useMemo(() => files.map((f) => ({ file_id: f.id })), [files]);
  const top = useRef<HTMLDivElement>(null);
  // Picking: a click on the box picks one, Shift+click every one between; once some are picked a click on a
  // photo picks it too (open it with its ⤢). R / Shift+R turn the one under the pointer (or the picked ones).
  const last = useRef<number | null>(null);
  const hover = useRef<number | null>(null);
  const [note, setNote] = useState<Toasted | null>(null);
  const movedTo = useRef<string | null>(null);
  const [turned, setTurned] = useState<Record<number, number>>({});
  const turnOf = (f: File) => turned[f.id] ?? f.turn ?? 0;
  // Every way of picking many (Ctrl/Shift+click, a box drawn with the mouse, the arrows, hold and slide on a
  // phone): lib/pickGestures, on the grid or the list shown.
  const [pickArea, setPickArea] = useState<HTMLElement | null>(null);
  const fileIds = useMemo(() => files.map((f) => f.id), [files]);
  const pickOne = usePickGestures({ box: pickArea, ids: fileIds, picked, setPicked, anchor: last });
  // The cards get these through one object that never changes, so a pick redraws only the cards it changes.
  const acts = useRef({ pick: pickOne, open: setOpen, turn: (ids: number[], q: number) => { void ids; void q; } });
  const cardActs = useMemo<CardActs>(() => ({
    pick: (id, mods) => acts.current.pick(id, mods), open: (id) => acts.current.open(id), turn: (ids, q) => acts.current.turn(ids, q),
    enter: (id) => { hover.current = id; preloadPhotoView(); }, leave: (id) => { if (hover.current === id) hover.current = null; },
  }), []);
  const [picking, setPicking] = useState(false);
  const pickAll = async () => {
    const all = new URLSearchParams(api); all.set("limit", "0"); all.delete("offset");
    setPicking(true);
    try {
      const r = await request<{ ids: number[] }>(`/library/files?${all.toString()}`);
      setPicked(new Set([...picked, ...r.ids]));
    } finally { setPicking(false); }
  };
  /** Gone from the page (put in the trash): no longer picked either. */
  const drop = (ids: number[]) => { if (ids.some((i) => picked.has(i))) setPicked(new Set([...picked].filter((i) => !ids.includes(i)))); };
  const turnFiles = async (ids: number[], quarters: number) => {
    setTurned((t) => { const n = { ...t }; for (const id of ids) { const f = files.find((x) => x.id === id); n[id] = (((f ? turnOf(f) : 0) + quarters) % 4 + 4) % 4; } return n; });
    try { const out = await post<{ what: string; change?: number | null }>("/files/turn", { files: ids, quarters, relative: true }); setNote({ text: `${out.what}.`, change: out.change }); }
    catch { setTurned({}); setNote({ text: "The turn was not saved.", bad: true }); }
  };
  acts.current = { pick: pickOne, open: setOpen, turn: (ids, q) => { void turnFiles(ids, q); } };
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (open !== null || e.ctrlKey || e.metaKey || e.altKey || (e.target as HTMLElement)?.closest("input, textarea, select, [contenteditable]")) return;
      const k = e.key.toLowerCase();
      if (k === "r") {
        const h = hover.current;
        const ids = h !== null && !picked.has(h) ? [h] : picked.size ? [...picked] : h !== null ? [h] : [];
        if (ids.length) { e.preventDefault(); turnFiles(ids, e.shiftKey ? 3 : 1); }
      } else if (k === "x" && hover.current !== null) { e.preventDefault(); pickOne(hover.current, { shift: e.shiftKey }); }
      else if (k === "escape" && picked.size && !sheet) setPicked(new Set());
      else if (k === "delete") {
        // The picked ones, else the one under the mouse or with the keyboard's focus: into the trash, Undo in the note.
        const at = idOfFocus() ?? hover.current;
        const ids = picked.size ? [...picked] : at !== null ? [at] : [];
        if (!ids.length) return;
        e.preventDefault();
        post<{ what: string; change?: number | null }>("/files/trash", { files: ids }).then(
          (out) => { setNote({ text: `${out.what}.`, change: out.change }); drop(ids); reload(); },
          () => setNote({ text: "Nothing was put in the trash.", bad: true }));
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });
  const turn = (n: number) => { set({ page: n ? String(n + 1) : null }, true); top.current?.scrollIntoView({ block: "start" }); };
  const folderParts = folder ? folder.split("/") : [];
  const counts = useMemo(() => new Map((data?.people ?? []).map((p) => [p.key, p.count])), [data]);
  const peopleFilter = <PeopleFilter everyone={everyone} counts={counts} picked={people} any={q.get("any") === "1"}
    onChange={(next, anyOf) => set({ people: next.join(","), any: anyOf && next.length > 1 ? "1" : null })} />;
  const facetGroups = data && <Facets facets={data.facets} q={q} onToggle={toggle} after={{ faces: peopleFilter }} />;
  const shownCount = data ? Math.min(data.total, page * size + files.length) : 0;
  return (
    <main className="wrap">
      <section className="card photos-page" aria-labelledby="photos-h">
        {folder ? <Crumbs items={[{ label: "Photos", href: "#/photos" }, ...folderParts.map((part, i) => ({ label: part, href: i < folderParts.length - 1 ? `#/photos?folder=${folderParts.slice(0, i + 1).join("/")}` : undefined }))]} /> : null}
        <div className="head">
          <div>
            <h1 id="photos-h">{folder ? folderParts[folderParts.length - 1] : "Photos"}</h1>
            <div className="sub">Find any photo or video by what is known of it, then open it to fix it.</div>
          </div>
        </div>
        <div className="photos-layout">
          {/* Under 900 px the filters are in a sheet (the Filters button): the side isn't made at all. */}
          {!narrow && <aside className="photos-side" aria-label="Filters">
            <div className="photos-side-head"><b><SlidersHorizontal size={16} aria-hidden />Filters</b>
              {any && <button type="button" className="link-btn" onClick={() => writeQuery(new URLSearchParams())}>Clear all</button>}</div>
            {error ? null : !data ? <Skeleton height={300} /> : facetGroups}
            <FolderTree current={folder} />
          </aside>}
          <div className="photos-main">
        <div className="photos-tools" role="search">
          <SearchBox value={q.get("q") ?? q.get("look") ?? ""} folder={folder} onClear={() => setWords("")} onPick={(p) => {
            if (p.kind === "files") set({ q: p.words, folder: p.everywhere ? null : folder || null });
            else if (p.kind === "look") set({ look: p.words, loose: null, q: null, sort: null, folder: p.everywhere ? null : folder || null });
            else if (p.kind === "folder") set({ folder: p.path, q: null });
            else if (p.kind === "person") set({ people: [...new Set([...people, p.key])].join(","), q: null });
            else set({ shows: String(p.id), q: null });
          }} />
        </div>
        <div className="photos-bar">
          <button type="button" className="btn photos-filters-btn" onClick={() => setSheet(true)} aria-haspopup="dialog">
            <SlidersHorizontal size={16} aria-hidden />Filters{chosen.length ? <span className="count-badge">{chosen.length}</span> : null}</button>
          <span className="photos-count" aria-live="polite">{data && fresh ? <><b>{fmt(data.total)}</b> {data.total === 1 ? "file" : "files"}{any ? " match" : ""}</> : look ? "Looking at the photos…" : "…"}</span>
          <label className="ppl-select photos-sort" title="The order of the photos"><ArrowDownUp size={16} aria-hidden /><span className="sr-only">Sort</span>
            <select value={sort} onChange={(e) => set({ sort: e.target.value === (look ? "match" : "date") ? null : e.target.value })} aria-label="Sort">
              {look && <option value="match">Best match</option>}
              {SORTS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
            </select></label>
          <span className="photos-view">
            <LabelPicker labels={labels} onChange={setLabels} />
            <span className="seg" role="radiogroup" aria-label="Show as">
              <button type="button" role="radio" aria-checked={view === "grid"} onClick={() => setView("grid")} title="As pictures" aria-label="As pictures"><LayoutGrid size={16} aria-hidden /><span className="seg-word">Pictures</span></button>
              <button type="button" role="radio" aria-checked={view === "list"} onClick={() => setView("list")} title="As a list, one line each" aria-label="As a list"><List size={16} aria-hidden /><span className="seg-word">List</span></button>
            </span>
          </span>
        </div>
        {(chosen.length > 0 || people.length > 0 || folder || q.get("q") || camera || onlyPicked || shows || at || look || q.get("ids") || day) && (
          <ul className="photos-chosen" aria-label="Filters on">
            {q.get("ids") && !onlyPicked && <li className="chosen-chip"><CheckSquare size={14} aria-hidden />Only these {fmt(q.get("ids")!.split(",").filter(Boolean).length)}
              <button type="button" className="icon-btn" onClick={() => set({ ids: null })} aria-label="Show them all" title="Show them all"><X size={14} /></button></li>}
            {look && <li className="chosen-chip" title="Found by what is in them (SigLIP 2, on lab2), the closest first"><ScanSearch size={14} aria-hidden />Shows “{look}”{q.get("loose") ? ", less alike too" : ""}
              <button type="button" className="icon-btn" onClick={() => set({ look: null, loose: null, sort: sort === "match" ? null : q.get("sort") })} aria-label={`Not only what shows “${look}”`} title="Show them all"><X size={14} /></button></li>}
            {q.get("q") && <li className="chosen-chip"><Search size={14} aria-hidden />“{q.get("q")}”
              <button type="button" className="icon-btn" onClick={() => setWords("")} aria-label="Clear the search"><X size={14} /></button></li>}
            {at && <li className="chosen-chip"><MapPin size={14} aria-hidden />Taken at {q.get("atname") || "a spot"}
              <button type="button" className="icon-btn" onClick={() => set({ at: null, atname: null })} aria-label="Taken anywhere" title="Taken anywhere"><X size={14} /></button></li>}
            {shows && <li className="chosen-chip"><Landmark size={14} aria-hidden />Shows {showsPlace?.name ?? "…"}
              <button type="button" className="icon-btn" onClick={() => set({ shows: null })} aria-label="Any place shown" title="Any place shown"><X size={14} /></button></li>}
            {folder && <li className="chosen-chip" title={folder}><FolderOpen size={14} aria-hidden />in {folderParts[folderParts.length - 1]}
              <button type="button" className="icon-btn" onClick={() => set({ folder: null })} aria-label="Every folder" title="Every folder"><X size={14} /></button></li>}
            {onlyPicked && <li className="chosen-chip"><CheckSquare size={14} aria-hidden />Only the {fmt(picked.size)} picked
              <button type="button" className="icon-btn" onClick={() => set({ picked: null })} aria-label="Show them all"><X size={14} /></button></li>}
            {camera && <li className="chosen-chip"><Camera size={14} aria-hidden /><a href={`#/devices/${encodeURIComponent(camera)}`} title="What this camera or phone is">{camera}</a>
              <button type="button" className="icon-btn" onClick={() => set({ camera: null })} aria-label="Every camera"><X size={14} /></button></li>}
            {day && <li className="chosen-chip"><CalendarDays size={14} aria-hidden />Taken {dayWords(day)}
              <button type="button" className="icon-btn" onClick={() => set({ day: null })} aria-label="Any day" title="Any day"><X size={14} /></button></li>}
            {people.map((k) => <li key={k} className="chosen-chip"><UserRound size={14} aria-hidden />{nameOf(k)}{age && k === agedKey ? `, ${ageWords(Number(age))}` : ""}
              <button type="button" className="icon-btn" onClick={() => set({ people: people.filter((x) => x !== k).join(","), age: null })} aria-label={`Not only with ${nameOf(k)}`} title={`Not only with ${nameOf(k)}`}><X size={14} /></button></li>)}
            {chosen.map((c) => <li key={`${c.facet}:${c.value.id}`} className="chosen-chip" title={c.value.hint}><span className="sub">{FACET[c.facet]?.label}:</span> {c.value.label}
              <button type="button" className="icon-btn" onClick={() => toggle(c.facet, c.value.id)} aria-label={`Take away ${FACET[c.facet]?.label}: ${c.value.label}`} title="Take this filter away"><X size={14} /></button></li>)}
            {any && <li><button type="button" className="link-btn chips-clear" onClick={() => { setWords(""); writeQuery(new URLSearchParams()); }}>Clear all</button></li>}
          </ul>
        )}
        {ageRow && ageRow.ages.length > 1 && (
          <div className="photos-ages" role="group" aria-label={`${nameOf(agedKey)}'s age in them`}>
            <span className="photos-ages-label" title={`From the birth date in the family tree (${ageRow.birth}${ageRow.sure ? "" : ", not the full date: an age may be a year less"})`}>
              <Cake size={14} aria-hidden />Age</span>
            <div className="photos-ages-list">
              {ageRow.ages.map((a) => (
                <button key={a.age} type="button" className={`photos-age${String(a.age) === age ? " on" : ""}`} aria-pressed={String(a.age) === age}
                  onClick={() => set({ age: String(a.age) === age ? null : String(a.age) })} title={`${fmt(a.count)} taken when ${nameOf(agedKey).split(" ")[0]} was ${ageWords(a.age)}`}>
                  <b>{a.age}</b><span>{fmt(a.count)}</span></button>))}
            </div>
          </div>
        )}
        {error && <Problem text={error} />}
        {!data && !error && <Skeleton height={300} />}
        <div ref={top} className="photos-top" />
        {data && data.total > 0 && (() => {
          const pageOn = files.length > 0 && files.every((f) => picked.has(f.id));
          const allOn = picked.size >= data.total && pageOn;
          return (
            <div className="photos-pick" role="group" aria-label="Pick">
              <label className="pick-row"><input type="checkbox" checked={pageOn} onChange={() => {
                const next = new Set(picked); for (const f of files) { if (pageOn) next.delete(f.id); else next.add(f.id); } setPicked(next);
              }} />Pick the {fmt(files.length)} shown</label>
              {data.total > files.length && <label className="pick-row"><input type="checkbox" checked={allOn} disabled={picking} onChange={() => (allOn ? setPicked(new Set()) : pickAll())} />
                {picking ? "Picking…" : `Pick all ${fmt(data.total)} that match`}</label>}
              {picked.size > 0 && <span className="sub">{fmt(picked.size)} picked</span>}
              <span className="facet-about"><Tip label="How to pick many" size={14} text={PICK_HOW} /></span>
            </div>
          );
        })()}
        {data && files.length === 0 && (look
          ? <p className="empty">No photo or video shows “{look}” clearly enough{any && (chosen.length || people.length || folder || camera || shows || at) ? " with the other filters on" : ""}. Try other words: what you would see in it (“a cake with candles”, “snow on a mountain”).
            {!q.get("loose") && <button type="button" className="btn" onClick={() => set({ loose: "1" }, true)}><ScanSearch size={16} aria-hidden />Show the less alike ones</button>}</p>
          : <p className="empty">No photo or video is so. Take a filter away above.</p>)}
        {data && view === "grid" && (
          <ul ref={setPickArea} className={`photo-grid${picked.size ? " photos-picking" : ""}`}>
            {files.map((f, i) => <GridCard key={f.id} rank={i} f={f} on={picked.has(f.id)} picking={picked.size > 0} turn={turnOf(f)} labels={labels} acts={cardActs} />)}
          </ul>
        )}
        {data && view === "list" && files.length > 0 && (
          <div className="photo-table-wrap">
            <table className="photo-table">
              <thead><tr><th aria-label="Pick" /><th aria-label="Picture" /><th>Name</th>{LABELS.filter(([k]) => labels.has(k)).map(([k, label]) => <th key={k}>{label}</th>)}</tr></thead>
              <tbody ref={setPickArea}>
                {files.map((f) => <ListRow key={f.id} f={f} on={picked.has(f.id)} picking={picked.size > 0} turn={turnOf(f)} labels={labels} acts={cardActs} />)}
              </tbody>
            </table>
          </div>
        )}
        {data && files.length > 0 && (
          <div className="photos-foot">
            <p className="sub photos-shown">Showing {fmt(page * size + 1)}–{fmt(shownCount)} of {fmt(data.total)}</p>
            {shownCount < data.total && <button type="button" className="btn photos-more" onClick={loadMore} disabled={loading}>
              {loading ? "Loading…" : `Load ${fmt(Math.min(size, data.total - shownCount))} more`}</button>}
            <div className="photos-pages"><Pager page={page} size={size} total={data.total} onPage={turn} label="Pages of photos" sizes={SIZES} onSize={(n) => { setSizeText(String(n)); set({ page: null }, true); }} unit="a page" /></div>
          </div>
        )}
        {data && look && files.length > 0 && shownCount >= data.total && (
          <p className="photos-looser sub">
            {q.get("loose") ? <>These include the less alike ones: about 4 in 10 of the last ones show it. <button type="button" className="link-btn" onClick={() => set({ loose: null })}>Only the closest</button></>
              : <>The closest ones only: about 3 in 4 of the last ones show it. <button type="button" className="link-btn" onClick={() => set({ loose: "1" }, true)}>Show less alike ones too</button></>}
          </p>
        )}
          </div>
        </div>
        {sheet && (
          <div className="filter-sheet-shade" onClick={() => setSheet(false)}>
            <div className="filter-sheet" role="dialog" aria-modal="true" aria-label="Filters" onClick={(e) => e.stopPropagation()}>
              <div className="filter-sheet-head">
                <b>Filters</b>
                <button type="button" className="icon-btn" onClick={() => setSheet(false)} aria-label="Close the filters"><X size={18} /></button>
              </div>
              <div className="filter-sheet-body">{facetGroups}<FolderTree current={folder} /></div>
              <div className="filter-sheet-foot">
                <button type="button" className="btn ghost" onClick={() => { setWords(""); writeQuery(new URLSearchParams()); }} disabled={!any}>Clear all</button>
                <button type="button" className="btn primary" onClick={() => setSheet(false)}>{data ? `Show ${fmt(data.total)} ${data.total === 1 ? "file" : "files"}` : "Show"}</button>
              </div>
            </div>
          </div>
        )}
        <Toast toast={note} above={picked.size > 0} onClose={() => setNote(null)} onUndone={() => { setTurned({}); reload(); }} />
        <BulkBar picked={picked} everyone={everyone} onClear={() => { setPicked(new Set()); if (onlyPicked) set({ picked: null }); }} onlyPicked={onlyPicked}
          onOnlyPicked={(on) => set({ picked: on ? "1" : null })} onMoved={(folder) => { movedTo.current = folder; }}
          onDone={(text, change) => {
            const to = movedTo.current; movedTo.current = null;
            setNote({ text, change, link: to && to !== folder ? { href: `#/photos?folder=${encodeURIComponent(to)}`, label: "Open the folder" } : undefined });
            setTurned({}); reload();
          }} />
        {open !== null && <PhotoView fileId={open} list={steps} onClose={() => setOpen(null)} onChanged={() => { setTurned({}); reload(); }}
          onTrashed={(text, change) => { setNote({ text, change }); drop([open]); reload(); }} />}
      </section>
    </main>
  );
}

/** The filters: a group for each (place, date, faces…), each value a chip to tap with how many it gives (the
 * usual way on phones and shops' sites: big targets, the choice seen at a glance). Several in a group: any of
 * them; in different groups: all of them. A closed group says what is chosen in it. What each means: the ⓘ. */
function Facets({ facets, q, onToggle, after = {} }: { facets: Facet[]; q: URLSearchParams; onToggle: (facet: string, value: string) => void; after?: Record<string, React.ReactNode> }) {
  return (
    <div className="facet-groups">
      {facets.map((f) => {
        const info = FACET[f.key];
        const on = (q.get(f.key) ?? "").split(",").filter(Boolean);
        const values = f.values.filter((v) => v.count > 0 || on.includes(v.id));
        if (!values.length) return null;
        const Icon = info?.icon ?? CircleHelp;
        const chosen = values.filter((v) => on.includes(v.id)).map((v) => v.label);
        const about = (
          <span className="tip-rich">
            <span className="tip-rich-title">{info?.label ?? f.key}</span>
            {info?.hint && <span className="tip-rich-lead">{info.hint}</span>}
            {values.filter((v) => v.hint).map((v) => <span key={v.id} className="tip-rich-item"><b>{v.label}</b><span>{v.hint}</span></span>)}
          </span>
        );
        return (
          // The tip sits over the header, not in it: a button inside a <summary> (itself a button) is two controls in one.
          <Fragment key={f.key}>
          <div className={`facet-slot${info?.hint || values.some((v) => v.hint) ? " tipped" : ""}`}>
          <details className="facet-group" open={on.length > 0 || ["kind", "place", "date", "faces"].includes(f.key)}>
            <summary>
              <Icon size={16} aria-hidden className="facet-icon" />
              <span className="facet-title">{info?.label ?? f.key}<span className="facet-chosen">{chosen.join(", ")}</span></span>
              <ChevronDown size={16} className="facet-open" aria-hidden />
            </summary>
            <div className="facet-chips" role="group" aria-label={info?.label ?? f.key}>
              {values.map((v) => (
                <button key={v.id} type="button" className={`fchip${on.includes(v.id) ? " on" : ""}`} aria-pressed={on.includes(v.id)}
                  onClick={() => onToggle(f.key, v.id)} title={v.hint || undefined}>
                  {on.includes(v.id) && <Check size={14} strokeWidth={2.6} aria-hidden />}
                  <span>{v.label}</span><span className="fchip-n">{fmt(v.count)}</span>
                </button>
              ))}
            </div>
          </details>
          {(info?.hint || values.some((v) => v.hint)) && <span className="facet-about"><Tip text={about} label={info?.label ?? f.key} size={14} /></span>}
          </div>
          {after[f.key]}
          </Fragment>
        );
      })}
    </div>
  );
}

/** The marks chosen with Labels, small, under a picture. */
type CardActs = { pick: (id: number, mods?: Mods) => void; open: (id: number) => void; turn: (ids: number[], quarters: number) => void;
  enter: (id: number) => void; leave: (id: number) => void };
type CardProps = { f: File; rank?: number; on: boolean; picking: boolean; turn: number; labels: Set<Label>; acts: CardActs };
const thumbOf = (f: File, turn: number) => `/api/v1/files/${f.id}/thumb.jpg${turn ? `?v=2&turn=${turn}` : ""}`;

const PICK_HOW = "Ctrl+click (⌘ on a Mac) picks one more without opening it. Shift+click picks every one between the last picked and this one. "
  + "Drag across the grid to draw a box: every photo it touches is picked (Alt+drag takes them away); hold it at the top or bottom of the window to keep going. "
  + "Keyboard: the arrows go from photo to photo, Space picks, Shift+arrow picks on the way, Ctrl+A picks all shown, Delete puts them in the trash, Escape clears. "
  + "On a phone: hold a photo to pick it, then slide your finger to pick the ones between.";

/** The photo the keyboard is on (its card or row has the focus). */
function idOfFocus() {
  const el = document.activeElement?.closest<HTMLElement>("[data-pick-id]");
  return el ? Number(el.dataset.pickId) : null;
}

/** A click on a photo: Ctrl/⌘ picks it, Shift every one since the last picked; once some are picked a click picks too;
 * else it opens. */
function click(e: React.MouseEvent, id: number, picking: boolean, acts: CardActs) {
  if (e.ctrlKey || e.metaKey) acts.pick(id, { add: true });
  else if (e.shiftKey) acts.pick(id, { shift: true });
  else if (picking) acts.pick(id);
  else acts.open(id);
}
/** Shift+click would also select the page's text between the two. */
const noTextPick = (e: React.MouseEvent) => { if (e.shiftKey || e.ctrlKey || e.metaKey) e.preventDefault(); };

/** One photo of the grid: drawn again only when it is picked, turned or changed, not for every pick. */
// The first row is the page's largest paint: asked for at once, the first few before anything else.
const GridCard = memo(function GridCard({ f, rank = 99, on, picking, turn, labels, acts }: CardProps) {
  return (
    <li data-pick-id={f.id} className={on ? "picked" : undefined} onPointerEnter={() => acts.enter(f.id)} onPointerLeave={() => acts.leave(f.id)}>
      <div className="photo-wrap">
        <button type="button" className="photo-cell" onClick={(e) => click(e, f.id, picking, acts)} onMouseDown={noTextPick}
          title={`${f.path}\n${picking ? "Click to pick it" : "Click to see it whole, and fix it"} · Ctrl+click: pick · Shift+click: every one between · drag: a box`}>
          <img src={thumbOf(f, turn)} alt="" draggable={false} loading={rank < 10 ? "eager" : "lazy"} fetchPriority={rank < 5 ? "high" : "auto"} decoding="async" width={180} height={180} />
          {f.kind === "video" && <span className="photo-video" aria-label="Video"><Play size={10} fill="currentColor" aria-hidden />{f.duration ? `${Math.floor(f.duration / 60)}:${String(f.duration % 60).padStart(2, "0")}` : "Video"}</span>}
        </button>
        <button type="button" className="pick-box" role="checkbox" aria-checked={on} onClick={(e) => acts.pick(f.id, { shift: e.shiftKey })} onMouseDown={noTextPick}
          aria-label={`Pick ${f.name}`} title="Pick it (Shift: every one between)"><span className="pick-dot">{on && <Check size={14} strokeWidth={3} aria-hidden />}</span></button>
        {picking && <button type="button" className="open-box" onClick={() => acts.open(f.id)} aria-label={`Open ${f.name}`} title="See it whole"><Maximize2 size={14} /></button>}
        {f.kind === "photo" && <span className="turn-box">
          <button type="button" onClick={() => acts.turn([f.id], 3)} aria-label={`Turn ${f.name} left`} title="Turn left (Shift+R)"><RotateCcw size={14} /></button>
          <button type="button" onClick={() => acts.turn([f.id], 1)} aria-label={`Turn ${f.name} right`} title="Turn right (R)"><RotateCw size={14} /></button>
        </span>}
      </div>
      <div className="photo-info">
        <span className="photo-name" title={f.path}>{f.name}</span>
        <Marks f={f} labels={labels} turn={turn} />
        {f.kind === "photo" && <TurnFix f={f} turn={turn} acts={acts} />}
      </div>
    </li>
  );
});

/** One row of the list, the same way. */
const ListRow = memo(function ListRow({ f, on, picking, turn, labels, acts }: CardProps) {
  return (
    <tr data-pick-id={f.id} onClick={(e) => click(e, f.id, picking, acts)} onMouseDown={noTextPick} className={`photo-row${on ? " picked" : ""}`} tabIndex={0}
      onKeyDown={(e) => { if (e.key === "Enter") acts.open(f.id); }} onPointerEnter={() => acts.enter(f.id)} onPointerLeave={() => acts.leave(f.id)}>
      <td className="photo-row-pick" onClick={(e) => { e.stopPropagation(); acts.pick(f.id, { shift: e.shiftKey }); }}><input type="checkbox" className="round-check" checked={on} readOnly aria-label={`Pick ${f.name}`} /></td>
      <td className="photo-row-pic"><img src={thumbOf(f, turn)} alt="" draggable={false} loading="lazy" decoding="async" width={44} height={44} />
        {f.kind === "photo" && <span className="row-turn" onClick={(e) => e.stopPropagation()}>
          <button type="button" onClick={() => acts.turn([f.id], 3)} aria-label="Turn left" title="Turn left (Shift+R)"><RotateCcw size={13} /></button>
          <button type="button" onClick={() => acts.turn([f.id], 1)} aria-label="Turn right" title="Turn right (R)"><RotateCw size={13} /></button></span>}</td>
      <td className="photo-name" title={f.path}><span className="photo-row-name">{f.name}</span><span className="photo-row-marks"><Marks f={f} labels={labels} turn={turn} /></span>
        {f.kind === "photo" && <span onClick={(e) => e.stopPropagation()}><TurnFix f={f} turn={turn} acts={acts} /></span>}</td>
      {LABELS.filter(([k]) => labels.has(k)).map(([k]) => <td key={k} className="photo-row-label"><Mark f={f} k={k} /></td>)}
    </tr>
  );
});

function Marks({ f, labels, turn }: { f: File; labels: Set<Label>; turn?: number }) {
  // Turned here since the page was read: no "Maybe turned" any more.
  const shown = turn !== undefined && turn !== (f.turn ?? 0) ? { ...f, is: { ...f.is, turn: "ok" } } : f;
  return <span className="photo-marks">{LABELS.filter(([k]) => labels.has(k)).map(([k]) => <Mark key={k} f={shown} k={k} small />)}</span>;
}

const TURN_WORDS: Record<number, string> = { 1: "Turn it right", 2: "Turn it upside down", 3: "Turn it left" };
/** Maybe turned: one press turns it the way the turn model says. Turned by itself: one press puts it back. */
function TurnFix({ f, turn, acts }: { f: File; turn: number; acts: CardActs }) {
  if (turn !== (f.turn ?? 0)) return null;
  if (f.is.turn === "maybe" && f.turn_fix) {
    const Icon = f.turn_fix === 3 ? RotateCcw : RotateCw;
    return <button type="button" className="btn small turn-fix" onClick={(e) => { e.stopPropagation(); acts.turn([f.id], f.turn_fix!); }}
      title="The turn the turn model says: one press (undo in the History)"><Icon size={13} aria-hidden />{TURN_WORDS[f.turn_fix]}</button>;
  }
  if (f.is.turn === "auto" && f.turn) {
    return <button type="button" className="btn small ghost turn-fix" onClick={(e) => { e.stopPropagation(); acts.turn([f.id], (4 - f.turn) % 4); }}
      title="Put it back as the file has it: it will not be turned by itself again"><RotateCcw size={13} aria-hidden />Put it back</button>;
  }
  return null;
}

/** One thing known of a photo: an icon and a word, and a hover that says it in full. Nothing when there is
 * nothing to say (no filter, upright), so the marks that show are the ones that matter. */
function Mark({ f, k, small }: { f: File; k: Label; small?: boolean }) {
  const s = small ? 13 : 14;
  switch (k) {
    case "place": {
      const bad = f.is.place === "none" || f.is.place === "50km" || f.is.place === "5km";
      const sure = f.error_m != null ? ` (within ${f.error_m >= 1000 ? `${Math.round(f.error_m / 1000)} km` : `${Math.round(f.error_m)} m`})` : "";
      return <span className={`mark${bad ? " warn" : " good"}`} title={f.is.place === "none" ? "No place: nothing says where it was taken" : `Where it was taken: ${PLACE_SHORT[f.is.place]}${sure}, from ${FROM_SHORT[f.is.from] || "nowhere"}`}>
        <MapPin size={s} aria-hidden />{PLACE_SHORT[f.is.place]}{f.is.from === "set" ? "*" : ""}</span>;
    }
    case "date":
      return <span className={`mark${f.date ? "" : " warn"}`} title={f.date ? `Taken ${f.date}` : "No date in the file"}><Calendar size={s} aria-hidden />{f.date ?? "No date"}</span>;
    case "faces":
      if (!f.faces_n) return small ? null : <span className="sub">—</span>;
      {
        // Small or blurred faces nobody named count too (said apart: often the background), never as "all named".
        const left = f.to_name + (f.small_faces ?? 0);
        const said = f.to_name ? `${f.to_name} to name` : f.small_faces ? `${f.small_faces} small to name` : "";
        return <span className={`mark${left ? " warn" : ""}`} title={`${f.faces_n} ${f.faces_n === 1 ? "face" : "faces"}${f.to_name ? `, ${f.to_name} to name` : ""}${f.small_faces ? `, ${f.small_faces} small or blurred, not named` : ""}${left ? "" : ", all named"}`}>
          <ScanFace size={s} aria-hidden />{left === f.faces_n ? said : `${f.faces_n}${said ? `, ${said}` : ""}`}</span>;
      }
    case "people":
      if (!f.people.length) return small ? null : <span className="sub">—</span>;
      return <span className="mark people" title={f.people.map((p) => p.name).join(", ")}><Users size={s} aria-hidden />
        {f.people.slice(0, 2).map((p) => p.name.split(" ")[0]).join(", ")}{f.people.length > 2 ? ` +${f.people.length - 2}` : ""}</span>;
    case "turn":
      return f.is.turn === "maybe" ? <span className="mark warn" title="The turn model says it is shown turned: look, and turn it (a person lying down or a shot from above is left as it is)"><RotateCw size={s} aria-hidden />Maybe turned</span>
        : f.is.turn === "auto" ? <span className="mark" title="Turned by photoindex: the turn model sure and Qwen3-VL choosing the same turn. Put it back if it is wrong."><RotateCw size={s} aria-hidden />Turned by itself</span> : null;
    case "filter":
      return f.is.filter === "yes" ? <span className="mark" title="A filter or effect changed how it looks"><Sparkles size={s} aria-hidden />Filter</span> : null;
    case "shown":
      return f.is.shown === "yes" ? <span className="mark" title="A place it shows is said"><Landmark size={s} aria-hidden />Shows a place</span> : null;
    case "camera":
      return f.camera ? <a className="mark" href={`#/photos?camera=${encodeURIComponent(f.camera)}`} onClick={(e) => e.stopPropagation()} title={`Only what ${f.camera} took`}><Camera size={s} aria-hidden />{f.camera}</a> : null;
    case "size":
      return <span className="mark" title="Size of the file">{bytes(f.size)}</span>;
    case "path":
      return <a className={`mark${f.moved_from ? " moving" : ""}`} href={`#/photos?folder=${f.folder}`} onClick={(e) => e.stopPropagation()}
        title={f.moved_from ? `To move here in step 7 (now on disk in ${f.moved_from}): ${f.folder}` : `Only this folder: ${f.folder}`}><FolderOpen size={s} aria-hidden />{f.moved_from ? "→ " : ""}{f.folder.split("/").pop()}</a>;
  }
}

/** Labels: what each photo shows under it (or as columns), kept in this browser. */
function LabelPicker({ labels, onChange }: { labels: Set<Label>; onChange: (next: Set<Label>) => void }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useDismiss(box, open, () => setOpen(false));
  return (
    <div className="add-to" ref={box}>
      <button type="button" className="btn" onClick={() => setOpen(!open)} aria-expanded={open} title="What to show on each photo: the place, the date, the faces…">
        <Columns3 size={16} aria-hidden />Labels</button>
      {open && (
        <div className="add-to-pop labels-pop" role="dialog" aria-label="What to show on each photo">
          <b>Show on each photo</b>
          {LABELS.map(([k, label]) => (
            <label key={k} className="label-row"><input type="checkbox" checked={labels.has(k)} onChange={(e) => {
              const next = new Set(labels); if (e.target.checked) next.add(k); else next.delete(k); onChange(next);
            }} />{label}</label>
          ))}
          <button type="button" className="link-btn" onClick={() => onChange(new Set(DEFAULT_LABELS))}>The usual ones</button>
        </div>
      )}
    </div>
  );
}

type Sub = { name: string; path: string; files: number; folders: number };

/** The library's folders, opened one level at a time, to go to one. */
function FolderTree({ current }: { current: string }) {
  return (
    <details className="facet-group folder-tree" open={!!current}>
      <summary><Folder size={15} aria-hidden /><span>Folders</span><ChevronDown size={16} className="facet-open" aria-hidden /></summary>
      <FolderLevel under="" current={current} />
    </details>
  );
}

function FolderLevel({ under, current }: { under: string; current: string }) {
  const [subs, setSubs] = useState<Sub[] | null>(null);
  useEffect(() => { request<Sub[]>(`/library/folders?under=${encodeURIComponent(under)}`).then(setSubs, () => setSubs([])); }, [under]);
  if (!subs) return <span className="text-wait" style={{ width: 160, height: 14, margin: 6 }} />;
  return (
    <ul className="folder-level">
      {subs.map((f) => <FolderRow key={f.path} f={f} current={current} />)}
    </ul>
  );
}

function FolderRow({ f, current }: { f: Sub; current: string }) {
  const inside = current === f.path || current.startsWith(`${f.path}/`);
  const [open, setOpen] = useState(inside && current !== f.path);
  useEffect(() => { if (inside && current !== f.path) setOpen(true); }, [inside, current, f.path]);
  return (
    <li>
      <span className={`folder-row${current === f.path ? " on" : ""}`}>
        {f.folders > 0 ? <button type="button" className="icon-btn" onClick={() => setOpen(!open)} aria-expanded={open} aria-label={`${open ? "Close" : "Open"} ${f.name}`}>
          {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</button> : <span className="folder-pad" />}
        <a href={`#/photos?folder=${encodeURIComponent(f.path).replace(/%2F/g, "/")}`} title={f.path} aria-current={current === f.path ? "page" : undefined}>{f.name}</a>
        <span className="facet-n">{fmt(f.files)}</span>
      </span>
      {open && <FolderLevel under={f.path} current={current} />}
    </li>
  );
}
