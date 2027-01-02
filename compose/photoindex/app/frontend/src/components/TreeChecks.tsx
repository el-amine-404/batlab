import { AlertTriangle, CalendarX2, Check, ChevronDown, ListChecks, Signature, UserRoundPen } from "lucide-react";
import { useState, type ReactNode } from "react";

import { Problem } from "@/components/ui";
import { ApiError, post } from "@/lib/api";
import { useData } from "@/lib/hooks";

type Found = { kind: "surname" | "dates" | "name"; id: string; name: string; text: string; fix: { surname: string } | null };
type Plan = { steps: string[]; warnings: string[]; done: boolean; changed?: boolean };
type Group = { key: string; title: string; hint: string; icon: typeof AlertTriangle; items: Found[] };
const SHOWN = 12;

/** What the family tree may have wrong or missing, grouped by kind, each group folded with its count. The sure
 * fixes (a family name from the father by birth) are one button: planned in words, then written, after a confirm. */
export function TreeChecks({ ready, onPick, onChanged }: { ready: boolean; onPick: (id: string) => void; onChanged: () => Promise<unknown> }) {
  const found = useData<{ checks: Found[] }>("/tree-checks", 300_000);
  const [ticked, setTicked] = useState<Set<string>>(new Set());
  const [plan, setPlan] = useState<Plan | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const checks = found.data?.checks ?? [];
  if (!checks.length && !note) return null;
  const groups: Group[] = [
    { key: "fix", title: "Family names that can be filled in", hint: "Taken from their father by birth. Untick any you don't want, then check and write them.", icon: Signature,
      items: checks.filter((c) => c.kind === "surname" && c.fix) },
    { key: "surname", title: "No family name, and no father to take it from", hint: "Add their father, or write their family name by hand.", icon: UserRoundPen,
      items: checks.filter((c) => c.kind === "surname" && !c.fix) },
    { key: "name", title: "Names not known yet", hint: "Placeholders like \"Karim's wife (name not known)\", and names with a * or a digit: fill them in when you know.", icon: UserRoundPen,
      items: checks.filter((c) => c.kind === "name") },
    { key: "dates", title: "Years that can't be", hint: "Born after a child, died before being born… Tap a name to check their dates.", icon: CalendarX2,
      items: checks.filter((c) => c.kind === "dates") },
  ].filter((g) => g.items.length);
  const fixable = groups.find((g) => g.key === "fix")?.items ?? [];
  const send = async (ids: string[], confirm: boolean) => {
    setProblem(null);
    try {
      const out = await post<Plan>("/tree-checks/fix", { ids, confirm, seen: confirm ? plan?.steps : undefined });
      if (out.done) {
        setNote(`${out.steps.length} ${out.steps.length === 1 ? "family name" : "family names"} written into the tree.`);
        setPlan(null); setTicked(new Set()); await Promise.all([found.reload(), onChanged()]);
      } else setPlan(out);
    } catch (e) { setProblem(e instanceof ApiError ? e.message : "Something went wrong."); }
  };
  // Every sure fix ticked unless unticked: the usual case is all of them.
  const chosen = fixable.filter((c) => !ticked.has(c.id)).map((c) => c.id);
  const flip = (id: string) => { const n = new Set(ticked); if (n.has(id)) n.delete(id); else n.add(id); setTicked(n); setPlan(null); };
  return (
    <section className="nt tree-checks" aria-labelledby="tc-h">
      <div className="nt-head"><div>
        <h2 id="tc-h"><ListChecks size={18} aria-hidden />To check in the tree <span className="count-badge">{checks.length}</span></h2>
        <p className="sub">What the copy of the tree may have missing or wrong. Tap a name to see that person.</p>
      </div></div>
      {note && <p className="done-note" role="status"><Check size={15} aria-hidden />{note}</p>}
      <div className="tc-groups">
        {groups.map((g, gi) => (
          <Fold key={g.key} g={g} open={gi === 0}>
            <ul className="tc-list">
              {g.items.map((c, i) => (
                <li key={`${c.id}-${c.kind}-${i}`}>
                  {g.key === "fix"
                    ? <label className="tc-tick"><input type="checkbox" checked={!ticked.has(c.id)} disabled={!ready} onChange={() => flip(c.id)} aria-label={`Fill in ${c.name}'s family name`} /><span aria-hidden /></label>
                    : null}
                  <span className="tc-text"><button type="button" className="link-btn" onClick={() => onPick(c.id)}>{c.name}</button><span className="sub">{c.text}</span></span>
                </li>
              ))}
            </ul>
            {g.key === "fix" && ready && (
              <div className="tc-foot">
                <button type="button" className="btn primary small" disabled={!chosen.length} onClick={() => void send(chosen, false)}>
                  <Signature size={15} aria-hidden />Fill in {chosen.length === fixable.length ? `all ${chosen.length}` : chosen.length}…</button>
                {plan && (
                  <div className="tc-plan" role="status">
                    {plan.changed && <p className="note">The tree changed meanwhile: here is the plan again.</p>}
                    <b>This is what will be written</b>
                    <ul>{plan.steps.map((s) => <li key={s}>{s}</li>)}</ul>
                    <div className="tc-plan-btns">
                      <button type="button" className="btn primary small" onClick={() => void send(chosen, true)}><Check size={14} aria-hidden />Write {plan.steps.length} into the tree</button>
                      <button type="button" className="btn ghost small" onClick={() => setPlan(null)}>Cancel</button>
                    </div>
                  </div>
                )}
              </div>
            )}
          </Fold>
        ))}
      </div>
      {problem && <Problem text={problem} />}
    </section>
  );
}

/** One kind of check: its title and count always shown, the list opened on demand (a long one shows 12, then all). */
function Fold({ g, open, children }: { g: Group; open: boolean; children: ReactNode }) {
  const [all, setAll] = useState(false);
  const Icon = g.icon;
  const long = g.items.length > SHOWN && !all;
  return (
    <details className={`tc-group${long ? " clipped" : ""}`} open={open}>
      <summary>
        <Icon size={17} aria-hidden className="tc-icon" />
        <span className="tc-title"><b>{g.title}</b><small>{g.hint}</small></span>
        <span className="count-badge">{g.items.length}</span>
        <ChevronDown size={16} aria-hidden className="tc-chev" />
      </summary>
      <div className="tc-body">
        {children}
        {g.items.length > SHOWN && <button type="button" className="btn ghost small tc-more" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${g.items.length}`}</button>}
      </div>
    </details>
  );
}
