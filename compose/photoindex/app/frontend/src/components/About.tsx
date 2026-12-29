import { Check, Plus, Search, Users, UserRound, X } from "lucide-react";
import { useEffect, useState } from "react";

import { TreeSearch, type TreeData } from "@/components/TreeBits";
import { request } from "@/lib/api";
import { Problem, Skeleton } from "@/components/ui";
import { useData } from "@/lib/hooks";
import type { Done } from "@/components/History";

export type Tie = { rel: string; to: string; key: string; name: string };
export type Tied = { rel: string; key: string; name: string; kind: string };
type Label = { id: string; label: string };
type Kinds = { kinds: Label[]; not_tree: string[]; ties: Label[]; circle_kinds: (Label & { roles: string[] })[]; roles: Label[] };
export type Membership = { circle: number; name: string; kind: string; place: string; role: string; since: string; until: string };
type CircleCard = { id: number; name: string; kind: string; place: string; people: number };
type Here = { key: string; name: string; gramps_id: string; kind?: string; faces: number[]; named: number; suggested: number };

/** Who someone is besides a name: family (the family tree is theirs), a friend (of whom, how and when met),
 * or a known figure (met, or seen in person). Kinds and ties come from the server, so a new one (a colleague,
 * a neighbour) needs no change here. */
export function AboutPanel({ id, name, kind, note, met, ties, tied, changed, linked, tree, everyone, busy, act }: {
  id: string; name: string; kind: string; note: string; met: string; ties: Tie[]; tied: Tied[]; changed: string; linked: boolean;
  tree: TreeData | null; everyone: Here[]; busy: boolean; act: (work: () => Promise<Done | null>) => void;
}) {
  const kinds = useData<Kinds>("/people-kinds", 3_600_000).data;
  const [k, setK] = useState(kind);
  const [n, setN] = useState(note);
  const [m, setM] = useState(met);
  const [t, setT] = useState<Tie[]>(ties);
  useEffect(() => { setK(kind); setN(note); setM(met); setT(ties); }, [kind, note, met, ties]);
  const notTree = (x: string) => !!kinds?.not_tree.includes(x);
  const dirty = k !== kind || n !== note || m !== met || t.map((x) => x.rel + x.to).join() !== ties.map((x) => x.rel + x.to).join();
  const save = () => act(() => request<Done>(`/people/${id}/about`, { method: "PUT", body: JSON.stringify({
    kind: k, note: n, met: m, ties: t.filter((x) => k === "friend" || x.rel !== "friend_of").map((x) => ({ rel: x.rel, to: x.to })), expect: changed }) }));
  const add = (rel: string, to: string, label: string, key = "") => {
    if (!t.some((x) => x.to === to && x.rel === rel)) setT([...t, { rel, to, key, name: label }]);
  };
  const first = name ? name.split(" ")[0] : "them";
  const friends = tied.filter((x) => x.rel === "friend_of");
  const label = (x: string) => kinds?.kinds.find((y) => y.id === x)?.label ?? x;
  return (
    <section className="about" aria-labelledby="about-h">
      <div className="about-head">
        <b id="about-h"><UserRound size={16} aria-hidden /> Who {name ? first : "they"} {name ? "is" : "are"}</b>
        <span className="seg" role="radiogroup" aria-label="Kind">
          {(kinds?.kinds ?? []).map((x) => (
            <button key={x.id} type="button" role="radio" aria-checked={k === x.id} className={k === x.id ? "on" : ""}
              disabled={busy || (linked && notTree(x.id))} title={linked && notTree(x.id) ? "Linked to the family tree: unlink first" : undefined}
              onClick={() => setK(x.id)}>{x.label}</button>
          ))}
        </span>
      </div>
      {k === "" && <p className="note">Not said yet. Family is who belongs in the family tree; friends and known figures are named in the photos but never put in the tree.</p>}
      {k === "family" && !linked && <p className="note">Of the family: link {first} to the family tree below, or add them to it.</p>}
      {(kinds?.ties ?? []).filter((r) => r.id !== "friend_of" || k === "friend").filter((r) => k === "friend" || k === "figure" || t.some((x) => x.rel === r.id)).map((r) => (
        <div key={r.id} className="about-row">
          <span className="sub">{r.label}</span>
          <span className="about-ties">
            {t.filter((x) => x.rel === r.id).map((x) => (
              <span key={x.to} className="tree-chip">
                {x.key ? <a href={`#/people/${x.key}`}>{x.name}</a> : x.name}
                <button type="button" className="icon-btn" aria-label={`Not ${r.label.toLowerCase()} ${x.name}`} onClick={() => setT(t.filter((y) => !(y.to === x.to && y.rel === r.id)))}><X size={12} /></button>
              </span>
            ))}
            {!t.some((x) => x.rel === r.id) && <span className="sub">no one yet</span>}
          </span>
          {tree && <TreeSearch people={tree.people} exclude={t.filter((x) => x.rel === r.id).map((x) => x.to)}
            placeholder={r.id === "friend_of" ? "Add: whose friend (the family tree, or named here)" : "Add: who you met them through"}
            onPick={(p) => add(r.id, p.id, p.name)}
            more={everyone.filter((p) => p.key !== id && p.name && !p.gramps_id && !t.some((x) => x.to === p.key && x.rel === r.id))
              .map((p) => ({ key: p.key, name: p.name, face: p.faces[0] ?? null, faces: p.named + p.suggested }))}
            onMore={(key) => add(r.id, key, everyone.find((p) => p.key === key)?.name ?? "", key)}
            moreHint={"named here"} moreHead="Named in the photos:" />}
        </div>
      ))}
      {(k === "friend" || k === "figure") && (
        <>
          <label className="about-row"><span className="sub">{k === "friend" ? "Met" : "Seen or met"}</span>
            <input value={m} onChange={(e) => setM(e.target.value)} maxLength={60} placeholder="When: 2015, summer 2019, at university" /></label>
          <label className="about-row top"><span className="sub">Note</span>
            <textarea value={n} onChange={(e) => setN(e.target.value)} maxLength={4000} rows={3}
              placeholder={k === "friend" ? "How and where you met, who introduced you…" : "Who they are, where you saw or met them…"} /></label>
        </>
      )}
      {k === "family" && note && <p className="note">Note: {note}</p>}
      {dirty && (
        <div className="about-do">
          <button className="btn primary small" onClick={save} disabled={busy}><Check size={14} aria-hidden />Save</button>
          <button className="btn small ghost" onClick={() => { setK(kind); setN(note); setM(met); setT(ties); }} disabled={busy}>Cancel</button>
          {kind === "friend" && k !== "friend" && ties.length > 0 && <span className="note">No longer a friend: “friend of” is cleared.</span>}
        </div>
      )}
      {friends.length > 0 && (
        <div className="about-row">
          <span className="sub">Friends</span>
          <span className="about-ties">{friends.map((x) => <a key={x.key} className="tree-chip" href={`#/people/${x.key}`}>{x.name}</a>)}</span>
        </div>
      )}
      {notTree(kind) && <p className="note">A {label(kind).toLowerCase()}: named in the photos, never put in the family tree, and not listed under “Not in the tree yet”.</p>}
    </section>
  );
}

const years = (m: { since: string; until: string }) =>
  m.since && m.until ? `${m.since}–${m.until}` : m.since ? `since ${m.since}` : m.until ? `until ${m.until}` : "";

type Wanted = { circle?: number; new?: { name: string; kind: string; place: string }; role: string; since: string; until: string;
  name: string; kind: string; place: string };

/** Where someone is known from: a school or class, a workplace, a club, a neighbourhood. One circle each, with
 * the role and years: a classmate (2008–2011), then a coworker (2016–) is two lines, not a new kind of person. */
export function CirclesPanel({ id, name, circles, busy, act }: {
  id: string; name: string; circles: Membership[]; busy: boolean; act: (work: () => Promise<Done | null>) => void;
}) {
  const kinds = useData<Kinds>("/people-kinds", 3_600_000).data;
  const [list, setList] = useState<Wanted[]>([]);
  const [adding, setAdding] = useState(false);
  const mine = (c: Membership[]): Wanted[] => c.map((m) => ({ circle: m.circle, role: m.role, since: m.since, until: m.until, name: m.name, kind: m.kind, place: m.place }));
  useEffect(() => { setList(mine(circles)); setAdding(false); }, [circles]);
  const sig = (w: Wanted[]) => w.map((x) => [x.circle ?? x.name, x.role, x.since, x.until].join("|")).join();
  const dirty = sig(list) !== sig(mine(circles));
  const role = (r: string) => kinds?.roles.find((x) => x.id === r)?.label ?? r;
  const kindLabel = (k: string) => kinds?.circle_kinds.find((x) => x.id === k)?.label ?? k;
  const save = () => act(() => request<Done>(`/people/${id}/circles`, { method: "PUT", body: JSON.stringify({
    circles: list.map((w) => ({ circle: w.circle, new: w.circle ? undefined : w.new, role: w.role, since: w.since, until: w.until })) }) }));
  const first = name ? name.split(" ")[0] : "them";
  return (
    <section className="about circles" aria-labelledby="circles-h">
      <div className="about-head">
        <b id="circles-h"><Users size={16} aria-hidden /> Where {first} {name ? "is" : "are"} known from</b>
        {!adding && <button type="button" className="btn small" onClick={() => setAdding(true)} disabled={busy}><Plus size={14} aria-hidden />A school, work, club or neighbourhood</button>}
      </div>
      {list.length === 0 && !adding && <p className="note">Nowhere said yet. A class, a workplace, a club or a building where you lived: one each, with the role and the years, so a classmate who became a coworker is both.</p>}
      {list.length > 0 && (
        <ul className="circle-list">
          {list.map((w, i) => (
            <li key={`${w.circle ?? w.name}-${w.role}-${i}`}>
              <span className="circle-role">{role(w.role)}</span>
              <span><b>{w.name}</b>{w.place ? `, ${w.place}` : ""} <span className="sub">{[kindLabel(w.kind), years(w)].filter(Boolean).join(" · ")}</span></span>
              {w.circle && <a className="sub" href={`#/circles/${w.circle}`} target="_blank" rel="noopener" title="Everyone in it (a new tab)">who else</a>}
              <button type="button" className="icon-btn" aria-label={`Not in ${w.name} as ${role(w.role).toLowerCase()}`} onClick={() => setList(list.filter((_, j) => j !== i))} disabled={busy}><X size={12} /></button>
            </li>
          ))}
        </ul>
      )}
      {adding && kinds && <CircleAdd kinds={kinds} onAdd={(w) => { setList([...list, w]); setAdding(false); }} onCancel={() => setAdding(false)} />}
      {dirty && (
        <div className="about-do">
          <button className="btn primary small" onClick={save} disabled={busy}><Check size={14} aria-hidden />Save</button>
          <button className="btn small ghost" onClick={() => setList(mine(circles))} disabled={busy}>Cancel</button>
        </div>
      )}
    </section>
  );
}

function CircleAdd({ kinds, onAdd, onCancel }: { kinds: Kinds; onAdd: (w: Wanted) => void; onCancel: () => void }) {
  const [text, setText] = useState("");
  const [found, setFound] = useState<CircleCard[] | null>(null);
  const [picked, setPicked] = useState<{ circle?: number; name: string; kind: string; place: string } | null>(null);
  const [roleId, setRole] = useState("");
  const [since, setSince] = useState("");
  const [until, setUntil] = useState("");
  useEffect(() => {
    const t = setTimeout(() => request<CircleCard[]>(`/circles?q=${encodeURIComponent(text.trim())}&limit=8`).then(setFound, () => setFound([])), 180);
    return () => clearTimeout(t);
  }, [text]);
  const typed = text.trim().replace(/\s+/g, " ");
  const roles = picked ? [...(kinds.circle_kinds.find((k) => k.id === picked.kind)?.roles ?? []), ...kinds.roles.map((r) => r.id)]
    .filter((r, i, a) => a.indexOf(r) === i) : [];
  const year = (v: string) => /^((19|20)\d\d)?$/.test(v);
  const ok = picked && picked.name.trim() && roleId && year(since) && year(until) && !(since && until && until < since);
  return (
    <div className="circle-add" onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onCancel(); } }}>
      {!picked ? (
        <>
          <label className="tree-search-box"><Search size={15} aria-hidden />
            <input autoFocus value={text} onChange={(e) => setText(e.target.value)} maxLength={120} autoComplete="off" placeholder="The school, workplace, club or building: Lycée…, Acme…" /></label>
          <ul className="name-list in-pop" role="listbox">
            {(found ?? []).map((c) => (
              <li key={c.id} role="option" aria-selected={false}>
                <button type="button" onClick={() => setPicked({ circle: c.id, name: c.name, kind: c.kind, place: c.place })}>
                  <Users size={16} aria-hidden /><span><b>{c.name}</b> <span className="sub">{[c.place, kinds.circle_kinds.find((k) => k.id === c.kind)?.label, `${c.people} ${c.people === 1 ? "person" : "people"}`].filter(Boolean).join(" · ")}</span></span>
                </button>
              </li>
            ))}
            {typed && !(found ?? []).some((c) => c.name.toLowerCase() === typed.toLowerCase()) &&
              <li><button type="button" onClick={() => setPicked({ name: typed, kind: "school", place: "" })}><Plus size={14} aria-hidden /><span><b>New: “{typed}”</b></span></button></li>}
            {!typed && (found ?? []).length === 0 && <li className="name-list-head">No circles yet: type the name of the first.</li>}
          </ul>
          <span className="about-do"><button type="button" className="btn small ghost" onClick={onCancel}>Cancel</button></span>
        </>
      ) : (
        <form className="circle-form" onSubmit={(e) => { e.preventDefault(); if (ok) onAdd({ circle: picked.circle, new: picked.circle ? undefined : { name: picked.name.trim(), kind: picked.kind, place: picked.place.trim() }, role: roleId, since, until, name: picked.name.trim(), kind: picked.kind, place: picked.place.trim() }); }}>
          {picked.circle ? <b>{picked.name}{picked.place ? `, ${picked.place}` : ""}</b> : (
            <>
              <label className="sub">Name <input value={picked.name} onChange={(e) => setPicked({ ...picked, name: e.target.value })} maxLength={120} /></label>
              <label className="sub">What it is
                <select value={picked.kind} onChange={(e) => { setPicked({ ...picked, kind: e.target.value }); setRole(""); }}>
                  {kinds.circle_kinds.map((k) => <option key={k.id} value={k.id}>{k.label}</option>)}
                </select></label>
              <label className="sub">Town <input value={picked.place} onChange={(e) => setPicked({ ...picked, place: e.target.value })} maxLength={80} placeholder="optional" /></label>
            </>
          )}
          <span className="sub">As</span>
          <span className="seg" role="radiogroup" aria-label="Role">
            {roles.map((r) => <button key={r} type="button" role="radio" aria-checked={roleId === r} className={roleId === r ? "on" : ""} onClick={() => setRole(r)}>{kinds.roles.find((x) => x.id === r)?.label ?? r}</button>)}
          </span>
          <span className="circle-years">
            <label className="sub">Since <input value={since} onChange={(e) => setSince(e.target.value.trim())} maxLength={4} inputMode="numeric" placeholder="2008" aria-invalid={!year(since)} /></label>
            <label className="sub">Until <input value={until} onChange={(e) => setUntil(e.target.value.trim())} maxLength={4} inputMode="numeric" placeholder="now" aria-invalid={!year(until)} /></label>
          </span>
          <span className="about-do">
            <button className="btn primary small" disabled={!ok}><Plus size={14} aria-hidden />Add</button>
            <button type="button" className="btn small ghost" onClick={() => setPicked(null)}>Back</button>
            <button type="button" className="btn small ghost" onClick={onCancel}>Cancel</button>
          </span>
          <p className="note">Add it once for each role: a classmate, then a coworker, is two lines. Saved with Save below.</p>
        </form>
      )}
    </div>
  );
}

type Circle = { id: number; name: string; kind: string; place: string; people: { key: string; name: string; role: string; since: string; until: string }[] };

/** #/circles/<id>: everyone known from one school, workplace, club or neighbourhood. */
export function CirclePage({ id }: { id: number }) {
  const { data, error } = useData<Circle>(`/circles/${id}`, 600_000);
  const kinds = useData<Kinds>("/people-kinds", 3_600_000).data;
  const role = (r: string) => kinds?.roles.find((x) => x.id === r)?.label ?? r;
  return (
    <main className="wrap">
      <section className="card">
        <a className="sub" href="#/people">← People</a>
        {error && <Problem text={error} />}
        {!data && !error && <Skeleton height={200} />}
        {data && (
          <>
            <h2>{data.name}{data.place ? `, ${data.place}` : ""}</h2>
            <p className="sub">{kinds?.circle_kinds.find((k) => k.id === data.kind)?.label ?? data.kind} · {data.people.length} {data.people.length === 1 ? "person" : "people"}</p>
            <ul className="circle-list">
              {data.people.map((m, i) => (
                <li key={`${m.key}-${m.role}-${i}`}>
                  <span className="circle-role">{role(m.role)}</span>
                  <a href={`#/people/${m.key}`}><b>{m.name}</b></a>
                  <span className="sub">{years(m)}</span>
                </li>
              ))}
            </ul>
          </>
        )}
      </section>
    </main>
  );
}
