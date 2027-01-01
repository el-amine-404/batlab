import "@/styles/write.css";
import { AlertTriangle, ChevronDown, ChevronRight, CircleAlert, FolderOpen, Info, OctagonX } from "lucide-react";
import { useState } from "react";

import { PhotoView } from "@/components/LazyPhotoView";
import { Problem, Skeleton } from "@/components/ui";
import { request } from "@/lib/api";
import { fmt, useData } from "@/lib/hooks";

// ---- #/write: step 7 before it is run (GET /write-plan, photoindex/writeplan.py) -----------------------------
// What will go into the files and what lab2 will do, in numbers, what to look at first, then folder by folder
// down to each file and each tag. Nothing here writes: step 7 runs only when it is asked for.

type Part = "date" | "turn" | "place" | "shown" | "people" | "move" | "delete";
type Clash = { key: string; level: "stop" | "look" | "note"; title: string; about: string; count: number; files: number[]; names?: string[] };
type Folder = { folder: string; files: number } & Record<Part, number>;
type Plan = { totals: { files: number } & Record<Part, number>; clashes: Clash[]; folders: Folder[]; seconds: number };
type FileParts = {
  date?: { to: string; zone: string; own: string | null };
  turn?: { quarters: number };
  place?: { lat: number; lon: number; error_m: number | null; name: string; private: boolean; moved_m: number | null };
  shown?: { names: string[] };
  people?: { names: string[]; held: string[] };
  move?: { to: string };
  delete?: Record<string, never>;
};
type PlanFile = { id: number; name: string; kind: string; ext: string; cant: boolean; parts: FileParts };

const PARTS: { key: Part; one: string; many: string; where: string }[] = [
  { key: "people", one: "file gets the names of who is in it", many: "files get the names of who is in them", where: "XMP PersonInImage" },
  { key: "place", one: "file gets where it was taken", many: "files get where they were taken", where: "EXIF GPS, IPTC LocationCreated" },
  { key: "shown", one: "file gets the places it shows", many: "files get the places they show", where: "IPTC LocationShown" },
  { key: "date", one: "file gets its date", many: "files get their date", where: "EXIF DateTimeOriginal" },
  { key: "turn", one: "file is turned", many: "files are turned", where: "the orientation tag only" },
  { key: "move", one: "file moves to another folder", many: "files move to another folder", where: "on lab2, with their sidecars" },
  { key: "delete", one: "file is deleted (the trash emptied)", many: "files are deleted (the trash emptied)", where: "on lab2, for good" },
];
const CHIP: Record<Part, [string, string]> = {
  people: ["name", "names"], place: ["place", "places"], shown: ["place shown", "places shown"], date: ["date", "dates"],
  turn: ["turn", "turns"], move: ["move", "moves"], delete: ["to delete", "to delete"],
};
const LEVEL = {
  stop: { icon: OctagonX, label: "Not done until fixed" },
  look: { icon: AlertTriangle, label: "Look first" },
  note: { icon: Info, label: "Good to know" },
};
const TURNS = ["", "a quarter right", "upside down", "a quarter left"];

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** 2013-01-28T15:10:50 (or 2013:01:28 15:10:50, as tags say it) as 28 Jan 2013, 15:10, like the other pages. */
function nice(taken: string) {
  const m = /^(\d{4})[-:](\d{2})[-:](\d{2})(?:[T ](\d{2}):(\d{2}))?/.exec(taken);
  if (!m) return taken;
  return `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}${m[4] ? `, ${m[4]}:${m[5]}` : ""}`;
}
const far = (m: number) => (m >= 1000 ? `${fmt(Math.round(m / 100) / 10, 1)} km` : `${fmt(m)} m`);

function FileRow({ f, onOpen }: { f: PlanFile; onOpen: () => void }) {
  const p = f.parts;
  return (
    <li className="write-file">
      <button type="button" className="write-thumb" onClick={onOpen} aria-label={`Open ${f.name}`}>
        <img src={`/api/v1/files/${f.id}/thumb.jpg`} alt="" width={56} height={56} loading="lazy" />
      </button>
      <div className="write-file-text">
        <b className="write-name">{f.name}</b>
        {f.cant && <span className="write-line bad">A {f.ext.toUpperCase()} can't hold tags: left as it is.</span>}
        {p.delete && <span className="write-line bad">Deleted for good (the trash emptied).</span>}
        {p.people && p.people.names.length > 0 && <span className="write-line"><span className="k">Names</span>{p.people.names.join(", ")}</span>}
        {p.people && p.people.held.length > 0 && <span className="write-line sub"><span className="k">Not yet</span>{p.people.held.join(", ")} (not sure of the name)</span>}
        {p.place && <span className="write-line"><span className="k">Place</span>{p.place.name || "a point on the map"}{p.place.private ? " (private: the town only)" : ""}
          <span className="sub"> · {p.place.lat.toFixed(5)}, {p.place.lon.toFixed(5)}{p.place.error_m ? `, ±${Math.round(p.place.error_m)} m` : ""}
            {p.place.moved_m !== null ? `, ${far(p.place.moved_m)} from its own GPS` : ""}</span></span>}
        {p.shown && <span className="write-line"><span className="k">Shows</span>{p.shown.names.join(", ")}</span>}
        {p.date && <span className="write-line"><span className="k">Date</span>{nice(p.date.to)}{p.date.zone ? ` (UTC${p.date.zone})` : ""}
          {p.date.own && <span className="sub"> · the file says {nice(p.date.own)}</span>}</span>}
        {p.turn && <span className="write-line"><span className="k">Turn</span>{TURNS[p.turn.quarters % 4]}</span>}
        {p.move && <span className="write-line"><span className="k">Moves to</span><span className="write-path">{p.move.to.replaceAll("/", " › ")}</span></span>}
      </div>
    </li>
  );
}

function FolderRow({ f }: { f: Folder }) {
  const [open, setOpen] = useState(false);
  const [files, setFiles] = useState<PlanFile[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [viewing, setViewing] = useState<number | null>(null);
  const [all, setAll] = useState(false);
  const toggle = () => {
    setOpen(!open);
    if (!open && !files) {
      request<{ files: PlanFile[] }>(`/write-plan/folder?${new URLSearchParams({ path: f.folder })}`)
        .then((r) => setFiles(r.files), () => setProblem("This folder's files could not be read. Try again."));
    }
  };
  const parts = f.folder.split("/");
  const shown = files ? (all ? files : files.slice(0, 20)) : [];
  return (
    <li className="write-folder">
      <button type="button" className="write-folder-head" aria-expanded={open} onClick={toggle}>
        {open ? <ChevronDown size={16} aria-hidden /> : <ChevronRight size={16} aria-hidden />}
        <span className="write-folder-name"><b>{parts[parts.length - 1] || "The library's top"}</b>
          {parts.length > 1 && <span className="sub">{parts.slice(0, -1).join(" › ")}</span>}</span>
        <span className="write-chips">
          {PARTS.filter((p) => f[p.key] > 0).map((p) => <span key={p.key} className={`write-chip ${p.key}`}>{fmt(f[p.key])} {CHIP[p.key][f[p.key] === 1 ? 0 : 1]}</span>)}
        </span>
        <span className="write-folder-n">{fmt(f.files)} {f.files === 1 ? "file" : "files"}</span>
      </button>
      {open && (
        <div className="write-folder-body">
          <a className="link-btn" href={`#/photos?folder=${encodeURIComponent(f.folder)}&deep=false`}><FolderOpen size={14} aria-hidden /> Open the folder</a>
          {problem && <Problem text={problem} />}
          {!files && !problem && <Skeleton height={120} />}
          {files && <ul className="write-files">{shown.map((x) => <FileRow key={x.id} f={x} onOpen={() => setViewing(x.id)} />)}</ul>}
          {files && files.length > shown.length && <button type="button" className="btn" onClick={() => setAll(true)}>Show all {fmt(files.length)}</button>}
          {viewing !== null && files && (
            <PhotoView fileId={viewing} list={files.map((x) => ({ file_id: x.id }))} onClose={() => setViewing(null)} />
          )}
        </div>
      )}
    </li>
  );
}

export function WritePage() {
  const { data, error } = useData<Plan>("/write-plan", 300_000);
  const [more, setMore] = useState(false);
  const folders = data ? (more ? data.folders : data.folders.slice(0, 40)) : [];
  return (
    <main className="wrap write-page">
      <section className="card">
        <h1>Write into the files</h1>
        <p className="sub write-lead">What is set here goes into the files themselves in step 7, so every app (Immich, the phone, Dolphin) sees it.
          {" "}<b>Nothing is written yet</b>: this is what it will do. It runs only when you say so.</p>
        {error && <Problem text={error} />}
        {!data && !error && <Skeleton height={200} />}
        {data && (data.totals.files === 0
          ? <div className="empty">Nothing to write: every file already says what is known here.</div>
          : <>
            <p className="write-total"><b>{fmt(data.totals.files)}</b> {data.totals.files === 1 ? "file changes" : "files change"}, in {fmt(data.folders.length)} {data.folders.length === 1 ? "folder" : "folders"}:</p>
            <ul className="write-parts">
              {PARTS.filter((p) => data.totals[p.key] > 0).map((p) => (
                <li key={p.key}><b>{fmt(data.totals[p.key])}</b> <span>{data.totals[p.key] === 1 ? p.one : p.many}</span><span className="sub">{p.where}</span></li>
              ))}
            </ul>
          </>)}
      </section>
      {data && data.clashes.length > 0 && (
        <section className="card" aria-labelledby="write-first">
          <h2 id="write-first">Before it runs</h2>
          <ul className="write-clashes">
            {data.clashes.map((c) => {
              const L = LEVEL[c.level];
              return (
                <li key={c.key} className={`write-clash is-${c.level}`}>
                  <L.icon size={18} aria-label={L.label} />
                  <div>
                    <b>{c.title}</b>
                    <p className="sub">{c.about}</p>
                    {c.files.length > 0 && c.level !== "note" && (
                      <a className="link-btn" href={`#/photos?ids=${c.files.slice(0, 300).join(",")}`}>See {c.files.length > 300 ? "the first 300" : c.files.length === 1 ? "it" : "them"}</a>)}
                    {c.key === "names" && <a className="link-btn" href="#/people">Rename them on People</a>}
                  </div>
                </li>
              );
            })}
          </ul>
        </section>
      )}
      {data && data.folders.length > 0 && (
        <section className="card" aria-labelledby="write-folders">
          <h2 id="write-folders">Folder by folder</h2>
          <p className="sub write-kind-about">The most changed first. Open one to see each file and what goes into it.</p>
          <ul className="write-folders">{folders.map((f) => <FolderRow key={f.folder} f={f} />)}</ul>
          {data.folders.length > folders.length && <button type="button" className="btn" onClick={() => setMore(true)}>Show all {fmt(data.folders.length)} folders</button>}
        </section>
      )}
      {data && <p className="note"><CircleAlert size={14} aria-hidden /> Worked out in {data.seconds} s from the index as it is now; made again when something changes.</p>}
    </main>
  );
}
