import { ArrowRight, Check, ChevronRight, Folder, FolderPlus, Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { Problem } from "@/components/ui";
import { ApiError, post, request } from "@/lib/api";
import { fmt } from "@/lib/hooks";

type Dir = { path: string; files: number };
type Plan = { folder: string; new: boolean; files: number; already: number; from: { folder: string; files: number }[] };
const RECENT = "photos:moved-to";
const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
const recent = (): string[] => { try { return (JSON.parse(localStorage.getItem(RECENT) ?? "[]") as string[]).slice(0, 6); } catch { return []; } };
const plain = (t: string) => t.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[_\-/]+/g, " ");

/** Where to move the picked ones, browsed like a file manager: a click opens a folder, the path above goes
 * back up, the search jumps into any folder by its words (or one of the last used); then, if wanted, a new
 * folder inside it. The button moves them into the folder that is open, checked on lab2 first. */
export function MoveTo({ files, busy, onMove }: { files: number[]; busy: boolean; onMove: (folder: string) => void }) {
  const [dirs, setDirs] = useState<Dir[] | null>(null);
  const [text, setText] = useState("");
  const [at, setAt] = useState("");
  const [inside, setInside] = useState("");
  const [plan, setPlan] = useState<Plan | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => { request<Dir[]>("/library/all-folders").then(setDirs, (e) => setProblem(said(e))); }, []);
  const target = at ? (inside.trim() ? `${at}/${inside.trim()}` : at) : null;
  useEffect(() => {
    setPlan(null); setProblem(null);
    if (!target) return;
    const t = window.setTimeout(() => {
      post<Plan>("/files/move/check", { files, folder: target }).then(setPlan, (e) => setProblem(said(e)));
    }, 250);
    return () => window.clearTimeout(t);
  }, [target, files]);
  // Each folder's folders, and how many files are in it and under it.
  const kids = useMemo(() => {
    const out = new Map<string, Dir[]>();
    for (const d of dirs ?? []) {
      const cut = d.path.lastIndexOf("/");
      const parent = cut > 0 ? d.path.slice(0, cut) : "";
      out.set(parent, [...(out.get(parent) ?? []), d]);
    }
    for (const list of out.values()) list.sort((a, b) => a.path.localeCompare(b.path));
    return out;
  }, [dirs]);
  const found = useMemo(() => {
    if (!dirs) return [];
    const words = plain(text).split(" ").filter(Boolean);
    if (!words.length) return [];
    return dirs.filter((d) => { const p = plain(d.path); return words.every((w) => p.includes(w)); }).slice(0, 80);
  }, [dirs, text]);
  const go = (path: string) => { setAt(path); setText(""); setInside(""); };
  const used = recent().filter((p) => p !== at && dirs?.some((d) => d.path === p));
  const move = () => {
    if (!plan) return;
    localStorage.setItem(RECENT, JSON.stringify([plan.folder, ...recent().filter((p) => p !== plan.folder)].slice(0, 6)));
    onMove(plan.folder);
  };
  const toMove = plan ? plan.files - plan.already : 0;
  const parts = at ? at.split("/") : [];
  const list = text.trim() ? found : kids.get(at) ?? [];
  const row = (d: Dir, whole: boolean) => {
    const cut = d.path.lastIndexOf("/");
    const more = (kids.get(d.path) ?? []).length;
    return (
      <li key={d.path}><button type="button" onClick={() => go(d.path)} title={`Open ${d.path}`}>
        <Folder size={15} aria-hidden /><span className="move-path">{whole && cut > 0 && <span className="sub">{d.path.slice(0, cut + 1)}</span>}<b>{d.path.slice(cut + 1)}</b></span>
        <span className="facet-n">{fmt(d.files)}</span>{more > 0 ? <ChevronRight size={15} aria-hidden className="move-in" /> : <span className="move-in" />}</button></li>
    );
  };
  return (
    <div className="move-to">
      <label className="tree-search-box"><Search size={15} aria-hidden />
        <input value={text} onChange={(e) => setText(e.target.value)} autoFocus placeholder="Jump to a folder: any of its words, 2024 family…" aria-label="Find a folder"
          onKeyDown={(e) => { if (e.key === "Enter" && found[0]) go(found[0].path); }} /></label>
      <nav className="move-crumbs" aria-label="Where you are">
        <button type="button" className="link-btn" onClick={() => go("")} aria-current={at ? undefined : "location"}>The themes</button>
        {parts.map((part, i) => {
          const path = parts.slice(0, i + 1).join("/");
          return <span key={path}><ChevronRight size={13} aria-hidden />{i === parts.length - 1 ? <b aria-current="location">{part}</b>
            : <button type="button" className="link-btn" onClick={() => go(path)}>{part}</button>}</span>;
        })}
      </nav>
      {!text.trim() && !at && used.length > 0 && (
        <div className="move-recent"><span className="sub">Used last:</span>
          {used.map((p) => <button key={p} type="button" className="fchip" onClick={() => go(p)} title={p}>{p.split("/").slice(-1)[0]}</button>)}</div>
      )}
      <ul className="move-list" aria-label={text.trim() ? "Folders found" : at ? `Folders in ${parts[parts.length - 1]}` : "The themes"}>
        {!dirs && !problem && <li className="sub">Loading the folders…</li>}
        {list.map((d) => row(d, !!text.trim()))}
        {dirs && text.trim() && !found.length && <li className="sub">No folder has those words.</li>}
        {dirs && !text.trim() && at && !list.length && <li className="sub">No folder inside: move them here, or make one below.</li>}
      </ul>
      {at && !text.trim() && (
        <div className="move-here">
          <label className="field move-new"><span><FolderPlus size={14} aria-hidden /> A new folder in {parts[parts.length - 1]} <span className="sub">optional, e.g. 2024-02-17_LIGHTHOUSE</span></span>
            <input value={inside} onChange={(e) => setInside(e.target.value)} maxLength={120} placeholder="Leave empty to move them right here" /></label>
          {problem && <Problem text={problem} />}
          {!problem && !plan && <p className="sub">Checking…</p>}
          {plan && (
            <div className="move-plan" role="status">
              {plan.from.filter((f) => f.folder !== plan.folder).map((f) => (
                <span key={f.folder} className="move-from"><span title={f.folder}>{f.folder.split("/").slice(-1)[0] || "the top"}</span><span className="sub"> {fmt(f.files)}</span></span>
              ))}
              <ArrowRight size={16} aria-hidden />
              <span className="move-from to"><span title={plan.folder}>{plan.folder.split("/").slice(-1)[0]}</span>{plan.new && <span className="tag new">new</span>}</span>
              <span className="sub move-plan-note">{plan.already ? `${fmt(plan.already)} already there. ` : ""}No name clash there. Shown there at once; the files move on lab2 in step 7, with their sidecars. The History undoes it.</span>
            </div>
          )}
          <div className="add-face-do">
            <button type="button" className="btn primary small" disabled={busy || !plan || toMove <= 0} onClick={move}>
              <Check size={14} aria-hidden />{busy ? "Moving…" : plan && toMove <= 0 ? "Already there" : `Move ${fmt(toMove)} into ${inside.trim() || parts[parts.length - 1]}`}</button>
          </div>
        </div>
      )}
      {(!at || text.trim()) && problem && <Problem text={problem} />}
      {!at && !text.trim() && <p className="sub">Open the folder to move them into: the themes are not a place for photos themselves.</p>}
    </div>
  );
}
