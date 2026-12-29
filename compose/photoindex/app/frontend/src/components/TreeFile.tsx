import { AlertTriangle, CheckCircle2, Download, FileUp, ListChecks, Upload, XCircle } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Modal } from "@/components/TreeCanvas";
import { Problem } from "@/components/ui";
import { ApiError, post } from "@/lib/api";

type Said = { line: number; text: string };
type Checked = { steps: { line: number; kind: "new" | "change"; text: string }[]; warnings: Said[]; problems: Said[]; fingerprint: string; people: number; families: number };
type Done = { done: string[]; made: Record<string, string> };

const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");

/** The family tree as a text file: shown here to change, or downloaded to change in any editor and loaded back.
 * Check lists every change with its line, and every problem; Apply writes them into Gramps, only as checked. */
export function TreeFile({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const [text, setText] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [checked, setChecked] = useState<(Checked & { text: string }) | null>(null);
  const [busy, setBusy] = useState<"" | "load" | "check" | "apply">("load");
  const [done, setDone] = useState<Done | null>(null);
  const area = useRef<HTMLTextAreaElement>(null);
  const pickFile = useRef<HTMLInputElement>(null);

  const load = async () => {
    setBusy("load");
    setProblem(null);
    try {
      const r = await fetch("/api/v1/tree-file", { credentials: "same-origin" });
      if (!r.ok) throw new ApiError((await r.json().catch(() => ({}))).detail ?? `The server answered ${r.status}.`, r.status);
      setText(await r.text());
      setChecked(null);
    } catch (e) { setProblem(said(e)); } finally { setBusy(""); }
  };
  useEffect(() => { void load(); }, []);

  const check = async () => {
    if (text == null) return;
    setBusy("check");
    setProblem(null);
    setDone(null);
    try { setChecked({ ...(await post<Checked>("/tree-file/check", { text })), text }); } catch (e) { setProblem(said(e)); } finally { setBusy(""); }
  };
  const apply = async () => {
    if (!checked) return;
    setBusy("apply");
    setProblem(null);
    try {
      const out = await post<Done>("/tree-file/apply", { text: checked.text, fingerprint: checked.fingerprint });
      setDone(out);
      setChecked(null);
      onDone();
      await load();
    } catch (e) { setProblem(said(e)); setChecked(null); } finally { setBusy(""); }
  };
  // Puts the cursor on a line of the file, in sight.
  const toLine = (line: number) => {
    const a = area.current;
    if (!a || text == null || !line) return;
    const lines = text.split("\n");
    const start = lines.slice(0, line - 1).reduce((n, l) => n + l.length + 1, 0);
    a.focus();
    a.setSelectionRange(start, start + (lines[line - 1]?.length ?? 0));
    a.scrollTop = Math.max(0, (line - 4) * parseFloat(getComputedStyle(a).lineHeight || "18"));
  };
  const fromFile = async (file: File | undefined) => {
    if (!file) return;
    if (file.size > 1_500_000) { setProblem("That file is too big for a family tree (over 1.5 MB)."); return; }
    setText(await file.text());
    setChecked(null);
    setDone(null);
  };
  const stale = checked != null && checked.text !== text;
  const canApply = checked != null && !stale && checked.problems.length === 0 && checked.steps.length > 0;
  const download = () => {
    if (text == null) return;
    const url = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
    const a = Object.assign(document.createElement("a"), { href: url, download: "family-tree.txt" });
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  return (
    <Modal title="The family tree as a text file" onClose={onClose} wide>
      <div className="tf">
        <p className="note">
          Everyone and every family, one block each, explained at the top of the file. Change it here, or download it, change it in any text editor
          and load it back. <b>Check</b> lists what would change, line by line; nothing is written into the family tree until you click <b>Apply</b>.
          People and families left out of the file are left as they are.
        </p>
        <div className="tf-tools">
          <button className="btn" onClick={download} disabled={text == null} title="Save this text as family-tree.txt, to change it in a text editor"><Download size={16} aria-hidden />Download</button>
          <button className="btn" onClick={() => pickFile.current?.click()} title="Put a family-tree.txt you changed in place of the text below (nothing is written yet)"><FileUp size={16} aria-hidden />Load a file</button>
          <input ref={pickFile} type="file" accept=".txt,text/plain" hidden onChange={(e) => { void fromFile(e.target.files?.[0]); e.target.value = ""; }} />
          <button className="btn" onClick={load} disabled={busy !== ""} title="Read the tree from Gramps again: your changes below are lost">Start again from the tree</button>
          <span style={{ flex: 1 }} />
          <button className="btn primary" onClick={check} disabled={text == null || busy !== ""} title="Read the text and list what it would change, and any problem; nothing is written"><ListChecks size={16} aria-hidden />{busy === "check" ? "Checking…" : "Check"}</button>
          <button className="btn primary" onClick={apply} disabled={!canApply || busy !== ""}
            title={canApply ? "Write the changes listed into the family tree" : "Check first; Apply is possible when there are changes and no problem"}>
            <Upload size={16} aria-hidden />{busy === "apply" ? "Writing…" : checked && canApply ? `Apply ${checked.steps.length} change${checked.steps.length === 1 ? "" : "s"}` : "Apply"}
          </button>
        </div>
        {problem && <Problem text={problem} />}
        {done && (
          <div className="tf-done" role="status">
            <CheckCircle2 size={16} aria-hidden /> <b>Written into the family tree:</b>
            <ul>{done.done.map((d, i) => <li key={i}>{d}</li>)}</ul>
            {Object.keys(done.made).length > 0 && <p className="note">The new people got their ids: {Object.entries(done.made).map(([k, v]) => `${k} → ${v}`).join(", ")}. The text below is the tree as it is now.</p>}
          </div>
        )}
        <div className="tf-body">
          <textarea ref={area} className="tf-text mono" spellCheck={false} value={text ?? (busy === "load" ? "Reading the family tree…" : "")}
            onChange={(e) => setText(e.target.value)} disabled={text == null} aria-label="The family tree as text" wrap="off" />
          <aside className="tf-result" aria-live="polite">
            {!checked ? <p className="note">Change the text, then <b>Check</b>: the changes and problems come here, each with its line (click it to go there).</p> : (
              <>
                {stale && <p className="tf-stale"><AlertTriangle size={14} aria-hidden /> The text changed since this check: check again.</p>}
                <p className="note">{checked.people} people and {checked.families} families read.</p>
                {checked.problems.length > 0 && <h3><XCircle size={15} aria-hidden /> {checked.problems.length} {checked.problems.length === 1 ? "problem: fix it" : "problems: fix them"}, then check again</h3>}
                <ul className="tf-list bad">{checked.problems.map((p, i) => <Item key={i} s={p} go={toLine} />)}</ul>
                {checked.warnings.length > 0 && <h3><AlertTriangle size={15} aria-hidden /> To look at ({checked.warnings.length})</h3>}
                <ul className="tf-list warn">{checked.warnings.map((p, i) => <Item key={i} s={p} go={toLine} />)}</ul>
                <h3><ListChecks size={15} aria-hidden /> {checked.steps.length ? `${checked.steps.length} change${checked.steps.length === 1 ? "" : "s"}` : "Nothing to change"}</h3>
                <ul className="tf-list">{checked.steps.map((p, i) => <Item key={i} s={p} go={toLine} tag={p.kind === "new" ? "new" : "changed"} />)}</ul>
              </>
            )}
          </aside>
        </div>
      </div>
    </Modal>
  );
}

function Item({ s, go, tag }: { s: Said; go: (line: number) => void; tag?: string }) {
  return (
    <li>
      {s.line ? <button className="link-btn tf-line" onClick={() => go(s.line)} title={`Go to line ${s.line}`}>line {s.line}</button> : <span className="tf-line" />}
      {tag && <span className={`tf-tag ${tag}`}>{tag}</span>}
      <span>{s.text}</span>
    </li>
  );
}
