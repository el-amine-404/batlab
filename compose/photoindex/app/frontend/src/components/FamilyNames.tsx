import { Check, CaseSensitive, SpellCheck, TriangleAlert, X } from "lucide-react";
import { useEffect, useState } from "react";

import { ApiError, post } from "@/lib/api";

// Family names: one spelling for each. The look-alikes (El Ammrani and El Amrani, Ben Naceur and Bennaceur), each
// with a spelling to keep or "they are different"; the names of the tree in capitals; every family name and how
// many have it. Each change is said first and saved when confirmed.

export type FamilyName = { name: string; tree: number; photos: number; spellings: string[] };
export type FamilyNamesData = { names: FamilyName[]; alike: { names: string[]; suggest: string }[]; cases: { gramps_id: string; name: string; proper: string }[] };
type Plan = { steps: string[]; done: boolean; changed?: boolean; change?: number | null };

const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");

/** What a name sounds like, roughly, as surnames.key: for "did you mean" in the forms. */
export function nameKey(name: string) {
  let t = name.normalize("NFKD").toLowerCase().replace(/[^\p{L}]/gu, "");
  for (const [a, b] of [["ou", "u"], ["oo", "u"], ["w", "u"], ["ch", "sh"], ["dj", "j"], ["q", "k"], ["y", "i"], ["ee", "i"]]) t = t.split(a).join(b);
  t = t.replace(/(.)\1+/g, "$1");
  return t.length > 3 && t.endsWith("e") ? t.slice(0, -1) : t;
}

function apart(a: string, b: string) {
  const d = Array.from({ length: a.length + 1 }, (_, i) => [i, ...Array(b.length).fill(0)]);
  for (let j = 1; j <= b.length; j++) d[0][j] = j;
  for (let i = 1; i <= a.length; i++) for (let j = 1; j <= b.length; j++) {
    d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) d[i][j] = Math.min(d[i][j], d[i - 2][j - 2] + 1);
  }
  return d[a.length][b.length];
}

/** As surnames.alike: the same once written the same way, with el or not, or a letter or two apart (long names). */
export function alikeName(a: string, b: string) {
  const ka = nameKey(a), kb = nameKey(b);
  const bare = (k: string) => (/^(el|al)/.test(k) && k.length > 4 ? k.slice(2) : k);
  if (ka === kb || bare(ka) === bare(kb)) return true;
  const shortest = Math.min(ka.length, kb.length);
  return apart(ka, kb) <= (shortest >= 8 ? 2 : shortest >= 7 ? 1 : 0);
}

function Confirm({ url, body, onDone, onCancel }: { url: string; body: object; onDone: (p: Plan) => void; onCancel: () => void }) {
  const [plan, setPlan] = useState<Plan | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const send = async (confirm: boolean) => {
    setBusy(true);
    setProblem(null);
    try {
      const answer = await post<Plan>(url, { ...body, confirm, seen: plan?.steps });
      if (answer.done) onDone(answer); else setPlan(answer);
    } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  useEffect(() => { void send(false); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (!plan) {
    return problem ? <p className="tf-error" role="alert"><TriangleAlert size={15} aria-hidden />{problem}</p> : <p className="note">Checking…</p>;
  }
  const nothing = plan.steps[0] === "Nothing to change.";
  return (
    <div className="tf-plan fn-plan" aria-live="polite">
      {plan.changed && <p className="tf-warn"><TriangleAlert size={15} aria-hidden />Names changed since you looked: this is what it would do now.</p>}
      <b>{nothing ? "Nothing to change" : `This is what will change (${plan.steps.length})`}</b>
      {!nothing && <ul>{plan.steps.map((s) => <li key={s}>{s}</li>)}</ul>}
      {problem && <p className="tf-error" role="alert"><TriangleAlert size={15} aria-hidden />{problem}</p>}
      <p className="note">Names here: one change of the History (one Undo). Names in the family tree: in Gramps Web's Revisions.</p>
      <div className="fc-actions">
        {!nothing && <button className="btn primary small" disabled={busy} onClick={() => send(true)}><Check size={15} aria-hidden />{busy ? "Saving…" : "Save"}</button>}
        <button className="btn small ghost" onClick={onCancel}>Cancel</button>
      </div>
    </div>
  );
}

function Group({ names, suggest, counts, onSaved, onDifferent }: { names: string[]; suggest: string; counts: Map<string, FamilyName>; onSaved: (p: Plan) => void; onDifferent: () => void }) {
  const [keep, setKeep] = useState(suggest);
  const [own, setOwn] = useState("");
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const to = keep === "__own" ? own.trim() : keep;
  const count = (n: string) => { const c = counts.get(n); return c ? c.tree + c.photos : 0; };
  return (
    <li className="fn-group">
      <fieldset onChange={() => setAsking(false)}>
        <legend>Written {names.length} ways: which one is right?</legend>
        {names.map((n) => (
          <label key={n} className={`tf-segment${keep === n ? " on" : ""}`}>
            <input type="radio" name={`fn-${suggest}`} checked={keep === n} onChange={() => setKeep(n)} />
            <b>{n}</b><span className="sub">{count(n)}× {counts.get(n)?.tree ? `· ${counts.get(n)!.tree} in the tree` : ""}</span>
          </label>
        ))}
        <label className={`tf-segment${keep === "__own" ? " on" : ""}`}>
          <input type="radio" name={`fn-${suggest}`} checked={keep === "__own"} onChange={() => setKeep("__own")} />Another spelling
        </label>
        {keep === "__own" && <input className="fn-own" value={own} onChange={(e) => { setOwn(e.target.value); setAsking(false); }} placeholder="Write it" aria-label="The spelling to keep" />}
      </fieldset>
      {!asking ? (
        <div className="fc-actions">
          <button className="btn small primary" disabled={!to} onClick={() => setAsking(true)}><SpellCheck size={15} aria-hidden />Write all as {to || "…"}</button>
          <button className="btn small ghost" disabled={busy} onClick={async () => { setBusy(true); try { await post("/family-names/different", { names }); onDifferent(); } finally { setBusy(false); } }}>
            <X size={15} aria-hidden />They are different names</button>
        </div>
      ) : (
        <Confirm url="/family-names/spelling" body={{ names, to }} onDone={onSaved} onCancel={() => setAsking(false)} />
      )}
    </li>
  );
}

export function FamilyNamesPanel({ data, onChanged }: { data: FamilyNamesData; onChanged: (text: string, change: number | null) => void }) {
  const [cases, setCases] = useState(false);
  const counts = new Map(data.names.map((n) => [n.name, n]));
  return (
    <section className="fn" aria-labelledby="fn-h">
      <h2 id="fn-h"><SpellCheck size={18} aria-hidden />Family names</h2>
      <p className="note">One spelling for each family name. Two that look alike (ou or w, y or i, a letter doubled, an e at the end, el or not) are shown together:
        pick the right one, or say they are different names (like Hamrani and El Amrani).</p>
      {data.cases.length > 0 && (
        <div className="fn-cases">
          <p><CaseSensitive size={16} aria-hidden /><span><b>{data.cases.length} {data.cases.length === 1 ? "name" : "names"} in the family tree in capitals or small letters</b>, like {data.cases[0].name} → {data.cases[0].proper}.</span></p>
          {!cases
            ? <button className="btn small primary" onClick={() => setCases(true)}><Check size={15} aria-hidden />Write them the usual way</button>
            : <Confirm url="/family-names/cases" body={{}} onCancel={() => setCases(false)} onDone={(p) => { setCases(false); onChanged(`Wrote ${p.steps.length} names of the family tree the usual way.`, null); }} />}
        </div>
      )}
      {data.alike.length > 0
        ? <ul className="fn-groups">{data.alike.map((g) => (
            <Group key={g.names.join("|")} names={g.names} suggest={g.suggest} counts={counts}
              onSaved={(p) => onChanged(`Wrote ${g.names.length - 1} spelling${g.names.length > 2 ? "s" : ""} of ${g.suggest} the same way (${p.steps.length} names).`, p.change ?? null)}
              onDifferent={() => onChanged(`${g.names.join(", ")}: kept as different names.`, null)} />
          ))}</ul>
        : <p className="note"><Check size={14} aria-hidden /> No family names look alike.</p>}
      <details className="fn-all">
        <summary>Every family name ({data.names.length})</summary>
        <ul>{data.names.map((n) => <li key={n.name}><b>{n.name}</b><span className="sub">{n.tree ? `${n.tree} in the tree` : ""}{n.tree && n.photos ? " · " : ""}{n.photos ? `${n.photos} named here` : ""}</span></li>)}</ul>
      </details>
    </section>
  );
}
