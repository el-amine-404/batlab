import { ArrowRight, Check, Folder, FolderPlus, Search } from "lucide-react";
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

/** Where to move the picked ones: a folder found by any of its words (or one of the last used), and, if
 * wanted, a new folder inside it. What it would do is checked on lab2 before the button can be pressed. */
export function MoveTo({ files, busy, onMove }: { files: number[]; busy: boolean; onMove: (folder: string) => void }) {
  const [dirs, setDirs] = useState<Dir[] | null>(null);
  const [text, setText] = useState("");
  const [chosen, setChosen] = useState<string | null>(null);
  const [inside, setInside] = useState("");
  const [plan, setPlan] = useState<Plan | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => { request<Dir[]>("/library/all-folders").then(setDirs, (e) => setProblem(said(e))); }, []);
  const target = chosen ? (inside.trim() ? `${chosen}/${inside.trim()}` : chosen) : null;
  useEffect(() => {
    setPlan(null); setProblem(null);
    if (!target) return;
    const t = window.setTimeout(() => {
      post<Plan>("/files/move/check", { files, folder: target }).then(setPlan, (e) => setProblem(said(e)));
    }, 250);
    return () => window.clearTimeout(t);
  }, [target, files]);
  const found = useMemo(() => {
    if (!dirs) return [];
    const words = plain(text).split(" ").filter(Boolean);
    if (!words.length) {
      const last = recent().map((p) => dirs.find((d) => d.path === p)).filter(Boolean) as Dir[];
      return last.length ? last : dirs.filter((d) => !d.path.includes("/"));
    }
    return dirs.filter((d) => { const p = plain(d.path); return words.every((w) => p.includes(w)); }).slice(0, 80);
  }, [dirs, text]);
  const move = () => {
    if (!plan) return;
    localStorage.setItem(RECENT, JSON.stringify([plan.folder, ...recent().filter((p) => p !== plan.folder)].slice(0, 6)));
    onMove(plan.folder);
  };
  const toMove = plan ? plan.files - plan.already : 0;
  return (
    <div className="move-to">
      {!chosen ? (
        <>
          <label className="tree-search-box"><Search size={15} aria-hidden />
            <input value={text} onChange={(e) => setText(e.target.value)} autoFocus placeholder="Find a folder: any of its words, 2024 family…" aria-label="Find a folder"
              onKeyDown={(e) => { if (e.key === "Enter" && found[0]) setChosen(found[0].path); }} /></label>
          <span className="sub move-list-title">{text.trim() ? `${fmt(found.length)}${found.length === 80 ? "+" : ""} found` : recent().length ? "Used last" : "The themes"}</span>
          <ul className="move-list" role="listbox" aria-label="Folders">
            {!dirs && !problem && <li className="sub">Loading the folders…</li>}
            {found.map((d) => {
              const cut = d.path.lastIndexOf("/");
              return (
                <li key={d.path}><button type="button" role="option" aria-selected={false} onClick={() => setChosen(d.path)} title={d.path}>
                  <Folder size={15} aria-hidden /><span className="move-path">{cut > 0 && <span className="sub">{d.path.slice(0, cut + 1)}</span>}<b>{d.path.slice(cut + 1)}</b></span>
                  <span className="facet-n">{fmt(d.files)}</span></button></li>
              );
            })}
            {dirs && text.trim() && !found.length && <li className="sub">No folder has those words. Choose the one to make it in.</li>}
          </ul>
        </>
      ) : (
        <>
          <div className="move-chosen">
            <Folder size={16} aria-hidden /><b title={chosen}>{chosen}</b>
            <button type="button" className="btn small ghost" onClick={() => { setChosen(null); setInside(""); }}>Change</button>
          </div>
          <label className="field move-new"><span><FolderPlus size={14} aria-hidden /> A new folder inside it <span className="sub">optional, e.g. 2024-02-17_LIGHTHOUSE</span></span>
            <input value={inside} onChange={(e) => setInside(e.target.value)} maxLength={120} placeholder="Leave empty to move them right into it" /></label>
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
              <Check size={14} aria-hidden />{busy ? "Moving…" : plan && toMove <= 0 ? "Already there" : `Move ${fmt(toMove)} here`}</button>
          </div>
        </>
      )}
      {!chosen && problem && <Problem text={problem} />}
    </div>
  );
}
