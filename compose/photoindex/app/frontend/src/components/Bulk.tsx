import { Calendar, Check, Eye, FolderInput, MapPin, RotateCcw, RotateCw, Trash2, UserPlus, X } from "lucide-react";
import { useEffect, useState } from "react";

import { MoveTo } from "@/components/MoveTo";
import { NameIt, PlaceChooser, placeFor, type Naming, type PinAt } from "@/components/Where";
import { Problem } from "@/components/ui";
import { ApiError, post } from "@/lib/api";
import { fmt, palette, useDark } from "@/lib/hooks";

const KEY = "photos:picked";
const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");

function readPicked(): Set<number> {
  try { return new Set((JSON.parse(localStorage.getItem(KEY) ?? "[]") as number[]).filter((n) => Number.isInteger(n))); } catch { return new Set(); }
}

/** The photos and videos picked on the Photos page: kept in this browser, so they stay picked across pages,
 * filters, going back and a reload (and in another tab). */
let saving = 0;

export function usePicked() {
  const [picked, setPickedState] = useState<Set<number>>(readPicked);
  useEffect(() => {
    const changed = (e: StorageEvent) => { if (e.key === KEY) setPickedState(readPicked()); };
    window.addEventListener("storage", changed);
    return () => window.removeEventListener("storage", changed);
  }, []);
  const setPicked = (next: Set<number>) => {
    const kept = new Set(next);
    setPickedState(kept);
    // Kept for the next pages and a reload, after the screen is drawn (25,000 picked is 150 KB to write).
    window.clearTimeout(saving);
    saving = window.setTimeout(() => localStorage.setItem(KEY, JSON.stringify([...kept])), 150);
  };
  return [picked, setPicked] as const;
}

type Person = { key: string; name: string; faces: number[] };
type Panel = "place" | "date" | "people" | "move" | null;

/** At the bottom while some are picked: what to do to all of them at once. Each is one change in the
 * History (to undo it), kept here and written into the files only in step 7. */
export function BulkBar({ picked, onClear, onDone, onlyPicked, onOnlyPicked, everyone, onMoved }: {
  picked: Set<number>; onClear: () => void; onMoved?: (folder: string) => void; onDone: (text: string, change?: number | null) => void; onlyPicked: boolean; onOnlyPicked: (on: boolean) => void; everyone: Person[];
}) {
  const [panel, setPanel] = useState<Panel>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const files = [...picked];
  const n = files.length;
  const run = async (path: string, body: object, then?: () => void) => {
    setBusy(true); setProblem(null);
    try {
      const out = await post<{ what: string; change?: number | null }>(path, { files, ...body });
      setPanel(null); then?.(); onDone(`${out.what || "Done"}.`, out.change);
    } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  if (!n) return null;
  return (
    <div className="bulk" role="region" aria-label="What to do to the picked ones">
      {panel && (
        <div className="bulk-panel">
          <div className="bulk-panel-head"><b>{panel === "place" ? "Where they were taken" : panel === "date" ? "When they were taken" : panel === "move" ? "Move them to a folder" : "Who is in them"}</b>
            <span className="sub">{fmt(n)} picked</span>
            <button type="button" className="icon-btn" onClick={() => setPanel(null)} aria-label="Close"><X size={16} /></button></div>
          {panel === "place" && <BulkPlace busy={busy} onSave={(pin, label, how, saved) => run("/files/place", { lat: pin.lat, lon: pin.lon, error_m: pin.error_m, how, label, saved })} onProblem={setProblem} />}
          {panel === "date" && <BulkDate busy={busy} onSet={(body) => run("/files/date", body)} />}
          {panel === "people" && <BulkPeople busy={busy} everyone={everyone} onSet={(people, remove) => run("/files/people", { people, remove })} />}
          {panel === "move" && <MoveTo files={files} busy={busy} onMove={(folder) => run("/files/move", { folder }, () => { onClear(); onMoved?.(folder); })} />}
          {problem && <Problem text={problem} />}
        </div>
      )}
      {!panel && problem && <Problem text={problem} />}
      <div className="bulk-bar">
        <span className="bulk-n"><b>{fmt(n)}</b> picked</span>
        <button type="button" className={`btn small${panel === "place" ? " primary" : ""}`} onClick={() => setPanel(panel === "place" ? null : "place")}><MapPin size={15} aria-hidden /><span className="bulk-word">Place</span></button>
        <button type="button" className={`btn small${panel === "date" ? " primary" : ""}`} onClick={() => setPanel(panel === "date" ? null : "date")}><Calendar size={15} aria-hidden /><span className="bulk-word">Date</span></button>
        <button type="button" className="btn small" disabled={busy} onClick={() => run("/files/turn", { quarters: 3, relative: true })} title="Turn them all a quarter left (Shift+R)" aria-label="Turn left"><RotateCcw size={15} aria-hidden /></button>
        <button type="button" className="btn small" disabled={busy} onClick={() => run("/files/turn", { quarters: 1, relative: true })} title="Turn them all a quarter right (R)" aria-label="Turn right"><RotateCw size={15} aria-hidden /></button>
        <button type="button" className={`btn small${panel === "people" ? " primary" : ""}`} onClick={() => setPanel(panel === "people" ? null : "people")}><UserPlus size={15} aria-hidden /><span className="bulk-word">People</span></button>
        <button type="button" className={`btn small${panel === "move" ? " primary" : ""}`} onClick={() => setPanel(panel === "move" ? null : "move")} title="Move them to another folder (checked first; the History undoes it)"><FolderInput size={15} aria-hidden /><span className="bulk-word">Move</span></button>
        <button type="button" className="btn small" disabled={busy} onClick={() => run("/files/trash", {}, onClear)} aria-label="Delete"
          title="Put them in the trash (Delete): shown nowhere at once, Undo puts them back; the files stay on disk until you empty the trash and step 7 deletes them"><Trash2 size={15} aria-hidden /><span className="bulk-word">Delete</span></button>
        <button type="button" className={`btn small ghost bulk-soft${onlyPicked ? " on" : ""}`} onClick={() => onOnlyPicked(!onlyPicked)} aria-pressed={onlyPicked} aria-label={onlyPicked ? "Show all" : "Only these"} title="Show only the picked ones"><Eye size={15} aria-hidden /><span className="bulk-word">{onlyPicked ? "Show all" : "Only these"}</span></button>
        <button type="button" className="btn small ghost bulk-soft" onClick={() => { setPanel(null); onClear(); }} title="Clear selection" aria-label="Clear"><X size={15} aria-hidden /><span className="bulk-word">Clear</span></button>
      </div>
    </div>
  );
}

function BulkPlace({ busy, onSave, onProblem }: { busy: boolean; onSave: (pin: PinAt, label: string, how: "map" | "place", saved: number | null) => void; onProblem: (t: string | null) => void }) {
  const dark = useDark();
  const p = palette(dark);
  const [pin, setPin] = useState<PinAt | null>(null);
  const [label, setLabel] = useState("");
  const [how, setHow] = useState<"map" | "place">("map");
  const [saved, setSaved] = useState<number | null>(null);
  const [naming, setNaming] = useState<Naming>({ on: false, name: "", private: false });
  const [making, setMaking] = useState(false);
  const go = async () => {
    if (!pin) return;
    setMaking(true); onProblem(null);
    try {
      const place = await placeFor(pin, saved, naming);
      onSave(pin, place !== saved ? naming.name.trim() : label, place !== saved ? "place" : how, place);
    } catch (e) { onProblem(e instanceof Error ? e.message : "Something went wrong."); } finally { setMaking(false); }
  };
  return (
    <div className="bulk-place where-edit">
      <PlaceChooser pin={pin} label={label} saved={saved} dark={dark} p={p} onPin={(next, l, h, id) => { setPin(next); setLabel(l); setHow(h); setSaved(id); }} onProblem={onProblem}
        folder={new URLSearchParams(location.hash.split("?")[1] ?? "").get("folder") ?? ""} />
      {pin && <NameIt label={label} saved={saved} value={naming} onChange={setNaming} />}
      <p className="note">The place each had is kept in its own history of places. Written into each file in step 7.</p>
      <button type="button" className="btn primary small" disabled={!pin || busy || making} onClick={() => void go()}><Check size={14} aria-hidden />{busy || making ? "Saving…" : "Set for all of them"}</button>
    </div>
  );
}

const ZONES = ["", "+00:00", "+01:00", "+02:00", "+03:00", "+04:00", "-03:00", "-04:00", "-05:00"];

function BulkDate({ busy, onSet }: { busy: boolean; onSet: (body: object) => void }) {
  const [how, setHow] = useState<"set" | "shift">("set");
  const [when, setWhen] = useState("");
  const [zone, setZone] = useState("");
  const [sign, setSign] = useState<1 | -1>(1);
  const [days, setDays] = useState(0);
  const [hours, setHours] = useState(0);
  const [minutes, setMinutes] = useState(0);
  const shift = sign * ((days * 24 + hours) * 3600 + minutes * 60);
  return (
    <div className="bulk-date">
      <span className="seg" role="radiogroup" aria-label="How">
        <button type="button" role="radio" aria-checked={how === "set"} onClick={() => setHow("set")}>The same date for all</button>
        <button type="button" role="radio" aria-checked={how === "shift"} onClick={() => setHow("shift")}>Move each one's date</button>
      </span>
      {how === "set" ? (
        <div className="bulk-row">
          <label>Taken <input type="datetime-local" step={1} value={when} onChange={(e) => setWhen(e.target.value)} /></label>
          <label>Time zone <select value={zone} onChange={(e) => setZone(e.target.value)}>{ZONES.map((z) => <option key={z} value={z}>{z || "not said"}</option>)}</select></label>
        </div>
      ) : (
        <div className="bulk-row">
          <select value={sign} onChange={(e) => setSign(Number(e.target.value) as 1 | -1)} aria-label="Later or earlier"><option value={1}>Later by</option><option value={-1}>Earlier by</option></select>
          <label><input type="number" min={0} max={20000} value={days} onChange={(e) => setDays(Math.max(0, Number(e.target.value)))} /> days</label>
          <label><input type="number" min={0} max={23} value={hours} onChange={(e) => setHours(Math.max(0, Number(e.target.value)))} /> hours</label>
          <label><input type="number" min={0} max={59} value={minutes} onChange={(e) => setMinutes(Math.max(0, Number(e.target.value)))} /> minutes</label>
        </div>
      )}
      <p className="note">{how === "set" ? "For photos whose date is wrong or missing: each gets this date and time." : "For a camera whose clock was wrong: each keeps its own time, moved by the same amount. Those with no date are left as they are."}
        {" "}Written into each file in step 7.</p>
      <button type="button" className="btn primary small" disabled={busy || (how === "set" ? !when : !shift)}
        onClick={() => onSet(how === "set" ? { taken: when.replace("T", " "), zone } : { shift_s: shift })}><Check size={14} aria-hidden />{busy ? "Saving…" : how === "set" ? "Set for all of them" : "Move them"}</button>
    </div>
  );
}

function BulkPeople({ busy, everyone, onSet }: { busy: boolean; everyone: Person[]; onSet: (people: string[], remove: boolean) => void }) {
  const [text, setText] = useState("");
  const [chosen, setChosen] = useState<string[]>([]);
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = everyone.filter((p) => p.name && !chosen.includes(p.key) && words.every((w) => p.name.toLowerCase().includes(w))).slice(0, 12);
  const name = (k: string) => everyone.find((p) => p.key === k)?.name ?? k;
  return (
    <div className="bulk-people">
      {chosen.length > 0 && <ul className="photos-chosen">{chosen.map((k) => <li key={k} className="chosen-chip">{name(k)}
        <button type="button" className="icon-btn" onClick={() => setChosen(chosen.filter((x) => x !== k))} aria-label={`Not ${name(k)}`}><X size={14} /></button></li>)}</ul>}
      <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search a name" aria-label="Search a name" autoFocus />
      <ul className="name-list in-pop bulk-names">
        {shown.map((p) => (
          <li key={p.key}><button type="button" onClick={() => { setChosen([...chosen, p.key]); setText(""); }}>
            {p.faces[0] !== undefined && <img src={`/api/v1/faces/${p.faces[0]}.jpg?v=2`} alt="" width={28} height={28} />}<span><b>{p.name}</b></span></button></li>
        ))}
        {shown.length === 0 && <li className="name-list-head">No one named so.</li>}
      </ul>
      <p className="note">Says they are in these photos, with no box round a face (a back, far away, behind the camera). The faces found keep their own names.
        Written into each file's people tags in step 7.</p>
      <span className="add-face-do">
        <button type="button" className="btn primary small" disabled={busy || !chosen.length} onClick={() => onSet(chosen, false)}><Check size={14} aria-hidden />Add to all of them</button>
        <button type="button" className="btn small ghost" disabled={busy || !chosen.length} onClick={() => onSet(chosen, true)}>Take them out of these</button>
      </span>
    </div>
  );
}
