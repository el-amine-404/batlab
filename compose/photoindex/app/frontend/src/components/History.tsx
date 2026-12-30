import "@/styles/history.css";
import { Check, History as HistoryIcon, Redo2, Undo2, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Problem } from "@/components/ui";
import { ApiError, post, request } from "@/lib/api";

/** What a change to people answers: the key it ended on, and its place in the history. */
export type Done = { key: string; change: number | null; what: string };
type Change = { id: number; at: string; by: string; what: string; undone_at: string | null; undone_by: string | null; undoes: number | null };
type Undone = { undone: number; change: number | null; what: string };
/** The last change, shown with its Undo until the next one. */
export type Last = { text: string; change: number | null; redo?: boolean; key?: string };

const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
const when = (at: string) => {
  const d = new Date(at);
  const today = new Date().toDateString() === d.toDateString();
  return today ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : d.toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
};

export const undoChange = (id: number) => post<Undone>(`/people-changes/${id}/undo`, {});

/** A question asked before doing it: ask(text, yes) resolves true for yes. Render `dialog` once. */
export function useAsk() {
  const [asked, setAsked] = useState<{ text: string; yes: string; answer: (ok: boolean) => void } | null>(null);
  const ask = (text: string, yes: string) => new Promise<boolean>((resolve) =>
    setAsked({ text, yes, answer: (ok) => { setAsked(null); resolve(ok); } }));
  const dialog = asked ? <Ask text={asked.text} yes={asked.yes} answer={asked.answer} /> : null;
  return { ask, dialog };
}

function Ask({ text, yes, answer }: { text: string; yes: string; answer: (ok: boolean) => void }) {
  const box = useRef<HTMLDialogElement>(null);
  useEffect(() => { box.current?.showModal(); }, []);
  return (
    <dialog ref={box} className="ask" onCancel={(e) => { e.preventDefault(); answer(false); }} aria-labelledby="ask-title">
      <h2 id="ask-title">Are they the same person?</h2>
      <p>{text}</p>
      <div className="ask-end">
        <button className="btn" autoFocus onClick={() => answer(false)}>No, keep them apart</button>
        <button className="btn primary" onClick={() => answer(true)}>{yes}</button>
      </div>
    </dialog>
  );
}

/** Joins people and groups. Two already named: the server asks first (428), and so does the page. */
export async function joinPeople(keys: string[], into: string, ask: (text: string, yes: string) => Promise<boolean>): Promise<Done | null> {
  try {
    return await post<Done>("/people-merge", { keys, into });
  } catch (e) {
    if (!(e instanceof ApiError && e.status === 428)) throw e;
    if (!(await ask(e.message, "Yes, the same person: join"))) return null;
    return await post<Done>("/people-merge", { keys, into, sure: true });
  }
}

/** The last change done, with Undo (or Redo, after an undo). */
export function LastNote({ last, onUndone, onClose }: { last: Last; onUndone: (next: Last, undone: Undone) => void; onClose: () => void }) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const undo = async () => {
    if (!last.change) return;
    setBusy(true);
    setProblem(null);
    try {
      const out = await undoChange(last.change);
      onUndone({ text: last.redo ? `Done again: ${out.what.replace(/^Undid: /, "")}.` : `Undone: ${out.what}.`, change: out.change, redo: !last.redo, key: last.key }, out);
    } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  return (
    <>
      <p className="note done-note" role="status">
        <Check size={15} aria-hidden /><span>{last.text}</span>
        {last.change && <button className="btn small ghost" onClick={undo} disabled={busy}>{last.redo ? <Redo2 size={14} aria-hidden /> : <Undo2 size={14} aria-hidden />}{last.redo ? "Redo" : "Undo"}</button>}
        <button className="icon-btn" aria-label="Close" onClick={onClose}><X size={14} /></button>
      </p>
      {problem && <Problem text={problem} />}
    </>
  );
}

/** Every change to people, newest first, each with its Undo. */
export function HistoryPanel({ onUndone }: { onUndone: () => void }) {
  const [changes, setChanges] = useState<Change[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState<number | null>(null);
  const [shown, setShown] = useState(30);
  const load = () => request<{ changes: Change[] }>(`/people-changes?limit=${shown}`).then((r) => setChanges(r.changes), (e) => setProblem(said(e)));
  useEffect(() => { load(); }, [shown]); // eslint-disable-line react-hooks/exhaustive-deps
  const undo = async (c: Change) => {
    setBusy(c.id);
    setProblem(null);
    try { await undoChange(c.id); await load(); onUndone(); } catch (e) { setProblem(said(e)); } finally { setBusy(null); }
  };
  return (
    <section className="history" aria-labelledby="history-h">
      <h2 id="history-h" className="ppl-h"><HistoryIcon size={18} aria-hidden /> History <span className="sub">every change to the people, newest first. Undo puts back what it changed, once nothing newer touches the same people.</span></h2>
      {problem && <Problem text={problem} />}
      {!changes ? <p className="sub">Loading…</p> : changes.length === 0 ? <p className="sub">No changes yet. Changes made before 28 December aren't in it.</p> : (
        <ol className="history-list">
          {changes.map((c) => (
            <li key={c.id} className={c.undone_at ? "undone" : ""}>
              <time dateTime={c.at}>{when(c.at)}</time>
              <span className="history-what">{c.what}<span className="sub"> · {c.by || "someone"}{c.undone_at ? ` · undone ${when(c.undone_at)}` : ""}</span></span>
              {!c.undone_at && <button className="btn small ghost" onClick={() => undo(c)} disabled={busy !== null}>
                {c.undoes ? <Redo2 size={14} aria-hidden /> : <Undo2 size={14} aria-hidden />}{busy === c.id ? "…" : c.undoes ? "Redo" : "Undo"}</button>}
            </li>
          ))}
        </ol>
      )}
      {changes && changes.length >= shown && shown < 500 && <button className="btn small ghost" onClick={() => setShown(shown * 3)}>Older changes</button>}
    </section>
  );
}
