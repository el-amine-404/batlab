import { ArrowDownUp, Calendar, Check, CircleHelp, Columns3, FolderOpen, Image as ImageIcon, LayoutGrid, Landmark, List, MapPin, RotateCw, ScanFace, Search, Sparkles, UserRound, Users, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { Crumbs } from "@/components/Crumbs";
import { Pager } from "@/components/Pager";
import { PhotoView } from "@/components/PhotoView";
import { Problem, Skeleton } from "@/components/ui";
import { fmt, useData, useDismiss, usePersisted } from "@/lib/hooks";

type Value = { id: string; label: string; hint: string; count: number };
type Facet = { key: string; values: Value[] };
type File = {
  id: number; path: string; name: string; folder: string; kind: "photo" | "video"; date: string | null;
  /** Each facet's value: place, from, date, faces, filter, turn, shown (browse.FACETS). */
  is: Record<string, string>; error_m: number | null; faces_n: number; to_name: number;
  people: { key: string; name: string }[]; size: number; duration: number | null; camera: string;
};
type Found = { total: number; offset: number; facets: Facet[]; files: File[] };
type Person = { key: string; name: string; faces: number[] };

// What each facet is, in a word, with what it means on hover.
const FACET: Record<string, { label: string; icon: typeof MapPin; hint: string }> = {
  kind: { label: "Kind", icon: ImageIcon, hint: "Photo or video" },
  place: { label: "Place", icon: MapPin, hint: "Where it was taken, and how sure: the GPS, and its GPSHPositioningError (how far off it may be)" },
  from: { label: "Place from", icon: MapPin, hint: "Who said where it was taken: the camera, a photo tool, or here" },
  date: { label: "Date", icon: Calendar, hint: "When it was taken, and how much of it is known" },
  faces: { label: "Faces", icon: ScanFace, hint: "The faces found or drawn, and whether they are named" },
  filter: { label: "Filter", icon: Sparkles, hint: "A filter or effect (like Snapchat's) changed how it looks" },
  turn: { label: "Turned", icon: RotateCw, hint: "A guess from the faces: lying sideways or upside down means the photo may be turned wrong" },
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
export function PhotosPage({ path }: { path: string }) {
  const q = readQuery(path);
  const page = Math.max(0, Number(q.get("page") ?? 1) - 1) || 0;
  const [sizeText, setSizeText] = usePersisted("photos:per-page", "120", SIZES.map(String));
  const size = Number(sizeText);
  const [view, setView] = usePersisted("photos:view", "grid", ["grid", "list"] as const);
  const [labelsText, setLabelsText] = useState(() => localStorage.getItem("photos:photos:labels") ?? DEFAULT_LABELS.join(","));
  const labels = new Set(labelsText.split(",").filter(Boolean) as Label[]);
  const setLabels = (next: Set<Label>) => { const t = LABELS.map(([k]) => k).filter((k) => next.has(k)).join(","); localStorage.setItem("photos:photos:labels", t); setLabelsText(t); };
  const api = new URLSearchParams(q);
  api.delete("page");
  api.set("offset", String(page * size));
  api.set("limit", String(size));
  const { data, error, reload } = useData<Found>(`/library/files?${api.toString()}`, 300_000);
  const everyone = useData<{ people: Person[] }>("/people", 300_000).data?.people ?? [];
  const [open, setOpen] = useState<number | null>(null);
  const [words, setWords] = useState(q.get("q") ?? "");
  // The words searched go into the address a moment after the last key.
  useEffect(() => {
    const t = setTimeout(() => { if ((q.get("q") ?? "") !== words.trim()) set({ q: words.trim() }); }, 350);
    return () => clearTimeout(t);
  }, [words]); // eslint-disable-line react-hooks/exhaustive-deps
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
  const any = chosen.length > 0 || !!folder || people.length > 0 || !!q.get("q") || !!q.get("year");
  const files = data?.files ?? [];
  const steps = useMemo(() => files.map((f) => ({ file_id: f.id })), [files]);
  const top = useRef<HTMLDivElement>(null);
  const turn = (n: number) => { set({ page: n ? String(n + 1) : null }, true); top.current?.scrollIntoView({ block: "start" }); };
  const folderParts = folder ? folder.split("/") : [];
  return (
    <main className="wrap">
      <section className="card photos-page" aria-labelledby="photos-h">
        {folder ? <Crumbs items={[{ label: "Photos", href: "#/photos" }, ...folderParts.map((part, i) => ({ label: part, href: i < folderParts.length - 1 ? `#/photos?folder=${folderParts.slice(0, i + 1).join("/")}` : undefined }))]} /> : null}
        <div className="head">
          <div>
            <h1 id="photos-h">{folder ? folderParts[folderParts.length - 1] : "Photos"}</h1>
            <div className="sub">{data ? <>{fmt(data.total)} {data.total === 1 ? "file" : "photos and videos"}{any ? " match" : " in the library"}. </> : null}
              Pick what to see below: each choice shows how many it gives. Click a photo to see it whole and fix it there.</div>
          </div>
          <div className="tools">
            <LabelPicker labels={labels} onChange={setLabels} />
            <span className="seg" role="radiogroup" aria-label="Show as">
              <button type="button" role="radio" aria-checked={view === "grid"} onClick={() => setView("grid")} title="As pictures"><LayoutGrid size={16} aria-hidden />Pictures</button>
              <button type="button" role="radio" aria-checked={view === "list"} onClick={() => setView("list")} title="As a list, one line each"><List size={16} aria-hidden />List</button>
            </span>
          </div>
        </div>
        <div className="photos-tools" role="search">
          <label className="tree-search-box photos-search" title="Words of the folder or the file's name: henna, 2019, IMG_20">
            <Search size={16} aria-hidden />
            <input value={words} onChange={(e) => setWords(e.target.value)} placeholder="Search folder or file names" aria-label="Search folder or file names" autoComplete="off" />
            {words && <button type="button" className="icon-btn" onClick={() => setWords("")} aria-label="Clear the search" title="Clear the search"><X size={14} /></button>}
          </label>
          <PersonPick everyone={everyone} exclude={people} onPick={(k) => set({ people: [...people, k].join(",") })} />
          <label className="ppl-select" title="The order of the photos"><ArrowDownUp size={16} aria-hidden />
            <select value={q.get("sort") ?? "date"} onChange={(e) => set({ sort: e.target.value === "date" ? null : e.target.value })} aria-label="Order">
              {SORTS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
            </select></label>
          {any && <button type="button" className="btn small ghost" onClick={() => { setWords(""); writeQuery(new URLSearchParams()); }} title="Every photo and video again">
            <X size={16} aria-hidden />Clear all filters</button>}
        </div>
        {(chosen.length > 0 || people.length > 0 || folder) && (
          <p className="photos-chosen" aria-label="Filters on">
            <span className="sub">Showing:</span>
            {folder && <span className="chosen-chip" title={folder}><FolderOpen size={14} aria-hidden />in {folderParts[folderParts.length - 1]}
              <button type="button" className="icon-btn" onClick={() => set({ folder: null })} aria-label="Every folder" title="Every folder"><X size={14} /></button></span>}
            {people.map((k) => <span key={k} className="chosen-chip"><UserRound size={14} aria-hidden />{nameOf(k)}
              <button type="button" className="icon-btn" onClick={() => set({ people: people.filter((x) => x !== k).join(",") })} aria-label={`Not only with ${nameOf(k)}`} title={`Not only with ${nameOf(k)}`}><X size={14} /></button></span>)}
            {chosen.map((c) => <span key={`${c.facet}:${c.value.id}`} className="chosen-chip" title={c.value.hint}>{FACET[c.facet]?.label}: {c.value.label}
              <button type="button" className="icon-btn" onClick={() => toggle(c.facet, c.value.id)} aria-label={`Not only ${c.value.label}`} title="Take this filter away"><X size={14} /></button></span>)}
          </p>
        )}
        {error ? <Problem text={error} /> : !data ? <Skeleton height={140} /> : (
          <div className="facets">
            {data.facets.map((f) => {
              const info = FACET[f.key];
              const on = (q.get(f.key) ?? "").split(",");
              const Icon = info?.icon ?? CircleHelp;
              return (
                <div key={f.key} className="facet" role="group" aria-label={info?.label ?? f.key}>
                  <span className="facet-name" title={info?.hint}><Icon size={15} aria-hidden />{info?.label ?? f.key}</span>
                  {f.values.filter((v) => v.count > 0 || on.includes(v.id)).map((v) => (
                    <button key={v.id} type="button" className={`facet-chip${on.includes(v.id) ? " on" : ""}`} aria-pressed={on.includes(v.id)}
                      onClick={() => toggle(f.key, v.id)} title={`${v.hint ? `${v.hint}.\n` : ""}${on.includes(v.id) ? "Click to take this filter away" : `Click to see only these ${fmt(v.count)}`}`}>
                      {on.includes(v.id) && <Check size={13} aria-hidden />}{v.label}<span className="facet-n">{fmt(v.count)}</span>
                    </button>
                  ))}
                </div>
              );
            })}
          </div>
        )}
        <div ref={top} className="photos-top" />
        {data && <Pager page={page} size={size} total={data.total} onPage={turn} label="Pages of photos" sizes={SIZES} onSize={(n) => { setSizeText(String(n)); set({ page: null }, true); }} unit="a page" />}
        {data && files.length === 0 && <p className="empty">No photo or video is so. Take a filter away above.</p>}
        {data && view === "grid" && (
          <ul className="photo-grid">
            {files.map((f) => (
              <li key={f.id}>
                <button type="button" className="photo-cell" onClick={() => setOpen(f.id)} title={`${f.path}\nClick to see it whole, and fix it`}>
                  <img src={`/api/v1/files/${f.id}/thumb.jpg`} alt="" loading="lazy" decoding="async" width={180} height={180} />
                  {f.kind === "video" && <span className="photo-video" aria-label="Video">▶{f.duration ? ` ${Math.floor(f.duration / 60)}:${String(f.duration % 60).padStart(2, "0")}` : ""}</span>}
                </button>
                <span className="photo-name" title={f.path}>{f.name}</span>
                <Marks f={f} labels={labels} />
              </li>
            ))}
          </ul>
        )}
        {data && view === "list" && files.length > 0 && (
          <div className="photo-table-wrap">
            <table className="photo-table">
              <thead><tr><th aria-label="Picture" /><th>Name</th>{LABELS.filter(([k]) => labels.has(k)).map(([k, label]) => <th key={k}>{label}</th>)}</tr></thead>
              <tbody>
                {files.map((f) => (
                  <tr key={f.id} onClick={() => setOpen(f.id)} className="photo-row" tabIndex={0} onKeyDown={(e) => { if (e.key === "Enter") setOpen(f.id); }}>
                    <td><img src={`/api/v1/files/${f.id}/thumb.jpg`} alt="" loading="lazy" decoding="async" width={44} height={44} /></td>
                    <td className="photo-name" title={f.path}>{f.name}</td>
                    {LABELS.filter(([k]) => labels.has(k)).map(([k]) => <td key={k}><Mark f={f} k={k} /></td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data && <Pager page={page} size={size} total={data.total} onPage={turn} label="Pages of photos" />}
        {open !== null && <PhotoView fileId={open} list={steps} onClose={() => setOpen(null)} onChanged={() => reload()} />}
      </section>
    </main>
  );
}

/** The marks chosen with Labels, small, under a picture. */
function Marks({ f, labels }: { f: File; labels: Set<Label> }) {
  return <span className="photo-marks">{LABELS.filter(([k]) => labels.has(k)).map(([k]) => <Mark key={k} f={f} k={k} small />)}</span>;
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
      return <span className={`mark${f.to_name ? " warn" : ""}`} title={`${f.faces_n} ${f.faces_n === 1 ? "face" : "faces"}${f.to_name ? `, ${f.to_name} to name` : ", all named"}`}>
        <ScanFace size={s} aria-hidden />{f.to_name === f.faces_n ? `${f.to_name} to name` : `${f.faces_n}${f.to_name ? `, ${f.to_name} to name` : ""}`}</span>;
    case "people":
      if (!f.people.length) return small ? null : <span className="sub">—</span>;
      return <span className="mark people" title={f.people.map((p) => p.name).join(", ")}><Users size={s} aria-hidden />
        {f.people.slice(0, 2).map((p) => p.name.split(" ")[0]).join(", ")}{f.people.length > 2 ? ` +${f.people.length - 2}` : ""}</span>;
    case "turn":
      return f.is.turn === "maybe" ? <span className="mark warn" title="Its faces lie sideways or upside down: the photo may be turned wrong (or the people were lying down)"><RotateCw size={s} aria-hidden />Maybe turned</span> : null;
    case "filter":
      return f.is.filter === "yes" ? <span className="mark" title="A filter or effect changed how it looks"><Sparkles size={s} aria-hidden />Filter</span> : null;
    case "shown":
      return f.is.shown === "yes" ? <span className="mark" title="A place it shows is said"><Landmark size={s} aria-hidden />Shows a place</span> : null;
    case "camera":
      return f.camera ? <span className="mark" title="The camera or phone">{f.camera}</span> : null;
    case "size":
      return <span className="mark" title="Size of the file">{bytes(f.size)}</span>;
    case "path":
      return <a className="mark" href={`#/photos?folder=${f.folder}`} onClick={(e) => e.stopPropagation()} title={`Only this folder: ${f.folder}`}><FolderOpen size={s} aria-hidden />{f.folder.split("/").pop()}</a>;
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

/** Only the photos with someone in them: named people, searched. */
function PersonPick({ everyone, exclude, onPick }: { everyone: Person[]; exclude: string[]; onPick: (key: string) => void }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const box = useRef<HTMLDivElement>(null);
  useDismiss(box, open, () => setOpen(false));
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = everyone.filter((p) => p.name && !exclude.includes(p.key) && words.every((w) => p.name.toLowerCase().includes(w))).slice(0, 30);
  return (
    <div className="add-to" ref={box}>
      <button type="button" className="btn small" onClick={() => setOpen(!open)} aria-expanded={open} title="Only the photos someone is in (two people: the photos with both)">
        <UserRound size={16} aria-hidden />With someone</button>
      {open && (
        <div className="add-to-pop" role="dialog" aria-label="Only the photos with someone">
          <input autoFocus value={text} onChange={(e) => setText(e.target.value)} placeholder="Search a name" aria-label="Search a name" />
          <ul className="name-list in-pop" role="listbox">
            {shown.map((p) => (
              <li key={p.key} role="option" aria-selected={false}>
                <button type="button" onClick={() => { onPick(p.key); setOpen(false); setText(""); }}>
                  {p.faces[0] !== undefined && <img src={`/api/v1/faces/${p.faces[0]}.jpg?v=2`} alt="" width={32} height={32} />}<span><b>{p.name}</b></span>
                </button>
              </li>
            ))}
            {shown.length === 0 && <li className="name-list-head">No one named so.</li>}
          </ul>
        </div>
      )}
    </div>
  );
}

