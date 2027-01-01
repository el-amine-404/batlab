import "@/styles/whoisthis.css";
import { Check, CircleHelp, Combine, ScanFace as ScanFaceIcon, Handshake, Mars, Plus, Search, Star, UserMinus, Users, Venus, X } from "lucide-react";
import { useMemo, useRef, useState, type ReactNode } from "react";

import type { Done } from "@/components/History";
import { Avatar, type TreeData } from "@/components/TreeBits";
import { post, request } from "@/lib/api";
import { fmt, useDismiss } from "@/lib/hooks";

/** Someone named in the photos, as the People list gives them. */
export type Someone = { key: string; name: string; gramps_id: string; faces: number[]; named: number; suggested: number; friend_of?: string[] };
type Pick = { to: string; key: string; name: string; face: number | null };
type Answer = "family" | "friend" | "figure" | "stranger" | "unsure";

const ANSWERS: { id: Answer; icon: typeof Users; label: string; hint: string }[] = [
  { id: "family", icon: Users, label: "Family", hint: "In the family tree, or to add to it" },
  { id: "friend", icon: Handshake, label: "A friend or someone known", hint: "Named in the photos, never in the tree. The name can wait" },
  { id: "figure", icon: Star, label: "A known figure", hint: "A singer, a leader, seen in person" },
  { id: "stranger", icon: UserMinus, label: "Not family: in the background", hint: "Their faces stay on the photos, never asked again" },
  { id: "unsure", icon: CircleHelp, label: "Not sure yet", hint: "Put aside, at the bottom of People" },
];

/** The people most often said to be someone's friend first (the user, a sibling…), then the most photographed. */
export function useOften(everyone: Someone[]) {
  return useMemo(() => {
    const counts = new Map<string, number>();
    for (const p of everyone) for (const k of p.friend_of ?? []) counts.set(k, (counts.get(k) ?? 0) + 1);
    const named = everyone.filter((p) => p.name);
    return [...named].sort((a, b) => (counts.get(b.key) ?? 0) - (counts.get(a.key) ?? 0) || (b.named + b.suggested) - (a.named + a.suggested)).slice(0, 6);
  }, [everyone]);
}

/** Someone to pick, in one search box: before anything is typed it lists the usual ones (those most often
 * picked, then those with most faces); typed, it finds them in the family tree and among everyone named here.
 * With `add`, it is a "+ Add" button first, the box opening on a tap (a row of a form stays one line). */
export function PeoplePick({ everyone, often, tree, picked, onPick, placeholder, self, add }: {
  everyone: Someone[]; often: Someone[]; tree: TreeData | null; picked: Pick[]; onPick: (p: Pick) => void; placeholder: string; self?: string;
  add?: string;
}) {
  const [open, setOpen] = useState(!add);
  const [text, setText] = useState("");
  const [focus, setFocus] = useState(false);
  const [at, setAt] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  useDismiss(box, focus, () => { setFocus(false); if (add && !text) setOpen(false); });
  const taken = new Set(picked.map((p) => p.to));
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  const hits = useMemo(() => {
    const faceOf = (gid: string) => everyone.find((e) => e.gramps_id === gid);
    const out: (Pick & { hint: string })[] = [];
    if (!words.length) {
      for (const p of often) if (p.key !== self && !taken.has(p.gramps_id || p.key))
        out.push({ to: p.gramps_id || p.key, key: p.key, name: p.name, face: p.faces[0] ?? null, hint: `${fmt(p.named + p.suggested)} faces` });
      return out;
    }
    const match = (name: string) => words.every((w) => name.toLowerCase().includes(w));
    for (const p of tree?.people ?? []) {
      if (out.length >= 8) break;
      if (taken.has(p.id) || !match(p.name)) continue;
      const here = faceOf(p.id);
      if (here?.key === self) continue;
      out.push({ to: p.id, key: here?.key ?? "", name: p.name, face: here?.faces[0] ?? p.face ?? null, hint: p.hint || "in the family tree" });
    }
    for (const p of everyone) {
      if (out.length >= 10) break;
      if (p.key === self || !p.name || p.gramps_id || taken.has(p.key) || !match(p.name)) continue;
      out.push({ to: p.key, key: p.key, name: p.name, face: p.faces[0] ?? null, hint: `named here · ${fmt(p.named + p.suggested)} faces` });
    }
    return out;
  }, [words.join(" "), everyone, often, tree, picked, self]); // eslint-disable-line react-hooks/exhaustive-deps
  const choose = (p: Pick) => { onPick(p); setText(""); setAt(0); if (add) { setOpen(false); setFocus(false); } };
  if (!open) {
    return <button type="button" className="btn small ghost pick-add" onClick={() => { setOpen(true); setFocus(true); }}><Plus size={14} aria-hidden />{add}</button>;
  }
  return (
    <div className="people-pick" ref={box}>
      <label className="tree-search-box">
        <Search size={15} aria-hidden />
        <input value={text} autoFocus={!!add} placeholder={placeholder} aria-label={placeholder} autoComplete="off" role="combobox" aria-expanded={focus && hits.length > 0}
          onFocus={() => setFocus(true)} onChange={(e) => { setText(e.target.value); setAt(0); setFocus(true); }}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") { e.preventDefault(); setAt(Math.min(at + 1, hits.length - 1)); }
            else if (e.key === "ArrowUp") { e.preventDefault(); setAt(Math.max(at - 1, 0)); }
            else if (e.key === "Enter" && hits[at]) { e.preventDefault(); choose(hits[at]); }
            else if (e.key === "Escape") { e.stopPropagation(); setFocus(false); if (add) setOpen(false); }
          }} />
      </label>
      {focus && (
        <ul className="name-list in-pop" role="listbox">
          <li className="name-list-head" aria-hidden>{words.length ? (hits.length ? "Found" : "No one is named so here or in the family tree.") : "The usual ones · or type a name"}</li>
          {hits.map((p, i) => (
            <li key={p.to} role="option" aria-selected={i === at}>
              <button type="button" className={i === at ? "on" : undefined} onMouseDown={(e) => e.preventDefault()} onMouseEnter={() => setAt(i)} onClick={() => choose(p)}>
                <Avatar face={p.face} name={p.name} sex="U" /><span><b>{p.name}</b><span className="sub">{p.hint}</span></span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** A group nobody is named for yet, as steps: first who they are (family, a friend, a known figure, a stranger
 * in the background, not sure), then only what that answer needs. A friend can be kept with no name yet, as
 * the friend of someone (Karim's friend (name not known)). The family's step is the name
 * and the family tree, given as children. */
export function WhoIsThis({ id, faces, everyone, tree, busy, act, onAside, sameName, onJoin, children }: {
  id: string; faces: number; everyone: Someone[]; tree: TreeData | null; busy: boolean;
  act: (work: () => Promise<Done | null>) => void; onAside: () => void;
  /** Someone already named so: the name typed joins this group to them. */
  sameName: (typed: string) => Someone | undefined;
  /** Joins this group to someone (asks first when both have a name). */
  onJoin: (key: string) => Promise<Done | null>;
  children: ReactNode;
}) {
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [name, setName] = useState("");
  const [friendOf, setFriendOf] = useState<Pick[]>([]);
  const [met, setMet] = useState("");
  const [sex, setSex] = useState<"" | "F" | "M">("");
  const often = useOften(everyone);
  const typed = name.trim();
  const same = typed ? sameName(typed) : undefined;
  const first = friendOf[0]?.name.split(" ")[0] ?? "";
  // No name yet: whose friend, as names not known are written (Karim's wife (name not known)), numbered from
  // the second one (Karim's friend 2 (name not known)).
  const before = everyone.filter((p) => p.name.toLowerCase().startsWith(`${first.toLowerCase()}'s friend`) && p.name.endsWith("(name not known)")).length;
  const stand = first ? `${first}'s friend${before ? ` ${before + 1}` : ""} (name not known)` : "";
  const keep = (kind: "friend" | "figure") => act(async () => {
    if (same) return onJoin(same.key);
    const named = await request<Done>(`/people/${id}`, { method: "PUT", body: JSON.stringify({ name: typed || stand, gramps_id: "" }) });
    const saved = await request<Done>(`/people/${named.key}/about`, { method: "PUT", body: JSON.stringify({
      kind, met: met.trim(), sex, ties: kind === "friend" ? friendOf.map((p) => ({ rel: "friend_of", to: p.to })) : [] }) });
    // Not said: the faces say it now (a few seconds); a failure leaves it to the nightly run.
    if (!sex) await post(`/people/${named.key}/sex-guess`, {}).catch(() => null);
    return saved;
  });
  const strangers = () => act(() => post<Done>(`/people/${id}/remove`, { all: true, not_family: true }));
  const ready = answer === "friend" ? !!(typed || friendOf.length) : answer === "figure" ? !!typed : false;
  return (
    <section className="who-is-this" aria-labelledby="who-h">
      <h2 id="who-h" className="who-step"><span className="who-n">1</span> Who is this?</h2>
      <div className="who-answers" role="radiogroup" aria-labelledby="who-h">
        {ANSWERS.filter((a) => !answer || a.id === answer).map((a) => (
          <button key={a.id} type="button" role="radio" aria-checked={answer === a.id} className={`who-answer${answer === a.id ? " on" : ""}`} onClick={() => setAnswer(a.id)} disabled={busy}>
            <a.icon size={18} aria-hidden /><span><b>{a.label}</b><span className="sub">{a.hint}</span></span></button>
        ))}
        {answer && <button type="button" className="btn small ghost who-change" onClick={() => setAnswer(null)} disabled={busy}>Change</button>}
      </div>
      {answer && <h2 className="who-step"><span className="who-n">2</span> {answer === "family" ? "Their name, and the family tree" : answer === "friend" ? "Whose friend, and the name if you know it"
        : answer === "figure" ? "Their name" : answer === "stranger" ? "Mark them not family" : "Put them aside"}</h2>}
      {answer === "family" && <div className="who-body">{children}</div>}
      {(answer === "friend" || answer === "figure") && (
        <form className="who-body who-form" onSubmit={(e) => { e.preventDefault(); if (ready && !busy) keep(answer); }}>
          <div className="who-grid">
            <label className="who-field"><span className="who-label">{answer === "friend" ? "Their name" : "Their name"}{answer === "friend" && <span className="sub"> · if you know it</span>}</span>
              <input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} autoComplete="off" autoFocus
                placeholder={answer === "friend" ? (stand ? `Empty: kept as “${stand}”` : "First name and family name") : "As they are known"} /></label>
            {answer === "friend" && (
              <div className="who-field">
                <span className="who-label">Friend of</span>
                <div className="who-ties">
                  {friendOf.map((p) => (
                    <span key={p.to} className="tree-chip"><Avatar face={p.face} name={p.name} sex="U" size={24} />{p.name}
                      <button type="button" className="icon-btn" aria-label={`Not ${p.name}'s friend`} onClick={() => setFriendOf(friendOf.filter((x) => x.to !== p.to))}><X size={14} /></button></span>
                  ))}
                  <PeoplePick everyone={everyone} often={often} tree={tree} picked={friendOf} self={id} onPick={(p) => setFriendOf([...friendOf, p])}
                    placeholder={friendOf.length ? "And of…" : "Whose friend? Search a name"} />
                </div>
              </div>
            )}
            <div className="who-field"><span className="who-label" id="who-sex">Woman or man</span>
              <span className="seg seg-icons" role="radiogroup" aria-labelledby="who-sex">
                {([["", "Faces say", ScanFaceIcon], ["F", "Woman", Venus], ["M", "Man", Mars]] as const).map(([v, label, Icon]) => (
                  <button key={v} type="button" role="radio" aria-checked={sex === v} className={sex === v ? "on" : ""} onClick={() => setSex(v)} disabled={busy}
                    title={v ? undefined : "Guessed from their faces when saved; you can change it on their page"}><Icon size={15} aria-hidden />{label}</button>
                ))}
              </span>
            </div>
            {answer === "friend" && (
              <label className="who-field"><span className="who-label">Met<span className="sub"> · optional</span></span>
                <input value={met} onChange={(e) => setMet(e.target.value)} maxLength={60} placeholder="2015, summer 2019, at university" /></label>
            )}
          </div>
          {same && <p className="note">{same.name} is already someone here ({fmt(same.named + same.suggested)} faces): these {fmt(faces)} faces join them.</p>}
          <span className="who-do">
            <button className="btn primary" disabled={busy || !ready}>{same ? <><Combine size={16} aria-hidden />Join to {same.name}</> : answer === "friend" && !typed && stand ? `Keep as ${stand}` : <><Check size={16} aria-hidden />Save {typed || ""}</>}</button>
            {answer === "friend" && !ready && <span className="sub">Type their name, or pick whose friend they are.</span>}
            {ready && <span className="sub">Then add where they are known from and their links, on their page.</span>}
          </span>
        </form>
      )}
      {answer === "stranger" && (
        <div className="who-body">
          <p className="sub">The {fmt(faces)} faces stay on their photos, are given to no one, and this group is not asked again. History can undo it.</p>
          <span className="who-do"><button type="button" className="btn primary" onClick={strangers} disabled={busy}><UserMinus size={16} aria-hidden />Mark the {fmt(faces)} faces not family</button></span>
        </div>
      )}
      {answer === "unsure" && (
        <div className="who-body">
          <p className="sub">Out of the way, under Not sure who at the bottom of People, with the whole photos a click away. It can be put back.</p>
          <span className="who-do"><button type="button" className="btn primary" onClick={onAside} disabled={busy}><CircleHelp size={16} aria-hidden />Put aside</button></span>
        </div>
      )}
    </section>
  );
}
