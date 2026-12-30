import { AlertTriangle, Check, ListChecks } from "lucide-react";
import { useState } from "react";

import { Problem } from "@/components/ui";
import { ApiError, post } from "@/lib/api";
import { useData } from "@/lib/hooks";

type Found = { kind: "surname" | "dates" | "name"; id: string; name: string; text: string; fix: { surname: string } | null };
type Plan = { steps: string[]; warnings: string[]; done: boolean; changed?: boolean };
const SHOWN = 8;

/** What the family tree may have wrong or missing, with why; the sure fixes (a family name from the father by
 * birth) ticked, planned in words, then written, after a confirm. */
export function TreeChecks({ ready, onPick, onChanged }: { ready: boolean; onPick: (id: string) => void; onChanged: () => Promise<unknown> }) {
  const found = useData<{ checks: Found[] }>("/tree-checks", 300_000);
  const [ticked, setTicked] = useState<Set<string>>(new Set());
  const [plan, setPlan] = useState<Plan | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [all, setAll] = useState(false);
  const checks = found.data?.checks ?? [];
  if (!checks.length) return null;
  const fixable = checks.filter((c) => c.fix);
  const send = async (confirm: boolean) => {
    setProblem(null);
    try {
      const out = await post<Plan>("/tree-checks/fix", { ids: [...ticked], confirm, seen: confirm ? plan?.steps : undefined });
      if (out.done) {
        setNote(`${out.steps.length} ${out.steps.length === 1 ? "family name" : "family names"} written into the tree.`);
        setPlan(null); setTicked(new Set()); await Promise.all([found.reload(), onChanged()]);
      } else setPlan(out);
    } catch (e) { setProblem(e instanceof ApiError ? e.message : "Something went wrong."); }
  };
  const shown = all ? checks : checks.slice(0, SHOWN);
  return (
    <section className="nt tree-checks" aria-labelledby="tc-h">
      <div className="nt-head"><div>
        <h2 id="tc-h"><ListChecks size={18} aria-hidden />To check in the tree <span className="count-badge">{checks.length}</span></h2>
        <p className="sub">Found in the copy of the tree: a missing family name, years that can't be, a name not known yet. Tick the sure fixes to write them; the others are fixed by hand (click a name).</p>
      </div></div>
      {note && <p className="done-note" role="status">{note}</p>}
      <ul className="tc-list">
        {shown.map((c, i) => (
          <li key={`${c.id}-${c.kind}-${i}`} className={c.fix ? "fixable" : ""}>
            {c.fix ? <input type="checkbox" className="tc-check" checked={ticked.has(c.id)} disabled={!ready} aria-label={`Fix ${c.name}`}
              onChange={() => { const n = new Set(ticked); if (n.has(c.id)) n.delete(c.id); else n.add(c.id); setTicked(n); setPlan(null); }} />
              : <AlertTriangle size={16} aria-hidden className="tc-warn" />}
            <span><button type="button" className="link-btn" onClick={() => onPick(c.id)}>{c.name}</button> <span className="sub">{c.text}</span></span>
          </li>
        ))}
      </ul>
      {checks.length > SHOWN && <button type="button" className="link-btn" onClick={() => setAll(!all)}>{all ? "Fewer" : `All ${checks.length}`}</button>}
      {fixable.length > 0 && ready && (
        <div className="tc-foot">
          <button type="button" className="link-btn" onClick={() => { setTicked(new Set(fixable.map((c) => c.id))); setPlan(null); }}>Tick the {fixable.length} sure fixes</button>
          <button type="button" className="btn small" disabled={!ticked.size} onClick={() => void send(false)}>Check what it would do</button>
        </div>
      )}
      {plan && (
        <div className="tc-plan" role="status">
          {plan.changed && <p className="note">The tree changed meanwhile: here is the plan again.</p>}
          <ul>{plan.steps.map((s) => <li key={s}>{s}</li>)}</ul>
          <button type="button" className="btn primary small" onClick={() => void send(true)}><Check size={14} aria-hidden />Write {plan.steps.length} into the tree</button>
        </div>
      )}
      {problem && <Problem text={problem} />}
    </section>
  );
}
