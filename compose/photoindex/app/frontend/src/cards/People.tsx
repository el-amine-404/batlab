import { ArrowLeft, Check, Combine, ExternalLink, ImageOff, RefreshCw, Save, UserX, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { CopyPath, useCopyRoot } from "@/components/Actions";
import { Problem, Skeleton } from "@/components/ui";
import { ApiError, post, request } from "@/lib/api";
import { fmt, useData } from "@/lib/hooks";

type Card = { key: string; name: string; gramps_id: string; named: number; suggested: number; faces: number[]; paths: string[] };
type Overview = { people: Card[]; groups: Card[]; alone: number; faces: number; named: number; found: number; in_videos: number; too_small: number };
type Face = { id: number; file_id: number; path: string | null; named: boolean };
type Detail = { key: string; name: string; gramps_id: string; total: number; offset: number; named: number; faces: Face[] };

// The family tree (Gramps Web) shows a person at /person/<their id>.
const TREE = "https://family.homelab.lan";
const GRAMPS_ID = /^I\d+$/;

const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
const go = (hash: string) => { location.hash = hash; };

/** #/people: everyone the faces were grouped into; #/people/<key>: one of them. */
export function PeoplePage({ path }: { path: string }) {
  const key = path.split("/")[2];
  return <main className="wrap">{key ? <Person key={key} id={key} /> : <Everyone />}</main>;
}

function Everyone() {
  const { data, error, reload } = useData<Overview>("/people", 120_000);
  const [picked, setPicked] = useState<string[]>([]);
  const [shown, setShown] = useState(48);
  const [busy, setBusy] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const toggle = (k: string) => setPicked((p) => (p.includes(k) ? p.filter((x) => x !== k) : [...p, k]));
  const all = data ? [...data.people, ...data.groups] : [];
  const regroup = async () => {
    setBusy("Grouping the faces again, about a minute…");
    setProblem(null);
    try { await post("/people-regroup", {}); await reload(); } catch (e) { setProblem(said(e)); } finally { setBusy(null); }
  };
  const merge = async (into: string) => {
    setBusy("Merging…");
    setProblem(null);
    try {
      const { key } = await post<{ key: string }>("/people-merge", { keys: picked, into });
      setPicked([]);
      await reload();
      go(`#/people/${key}`);
    } catch (e) { setProblem(said(e)); } finally { setBusy(null); }
  };
  return (
    <section className="card" aria-labelledby="pph">
      <div className="head">
        <div>
          <h1 id="pph" style={{ fontSize: 22, margin: 0 }}>People</h1>
          <div className="sub" style={{ maxWidth: "75ch" }}>
            {data ? <>Of the {fmt(data.found)} faces found, {fmt(data.faces)} are grouped, one group per person as far as the computer can tell; {fmt(data.named)} named.
              Not grouped yet: {fmt(data.in_videos)} in videos (no picture of them to show yet) and {fmt(data.too_small)} too small or too unsure to recognise. </> : null}
            Open a group to name it and link it to the family tree, or take out faces that aren't that person.
            Nothing is written to the photos from here: names go into their tags later, after you agree the plan.
          </div>
        </div>
        <div className="tools"><button className="btn" onClick={regroup} disabled={!!busy}><RefreshCw size={16} aria-hidden />Group again</button></div>
      </div>
      {busy && <p className="note" role="status">{busy}</p>}
      {problem && <Problem text={problem} />}
      {picked.length > 0 ? <JoinPanel picked={picked.map((k) => all.find((x) => x.key === k)).filter((c): c is Card => !!c)}
        busy={!!busy} onJoin={merge} onClear={() => setPicked([])} onDrop={toggle} />
        : all.length > 1 && <p className="join-hint">Same person in two groups? Tick <span className="tick" aria-hidden /> on both cards to join them.</p>}
      {error ? <Problem text={error} /> : !data ? <Skeleton height={420} /> : all.length === 0 ? (
        <div className="empty">No groups yet: the faces are grouped in the build, after the duplicates.</div>
      ) : (
        <>
          {data.people.length > 0 && <h2 className="ppl-h">Named <span className="sub">· {fmt(data.people.length)}</span></h2>}
          <div className="ppl">{data.people.map((c) => <PersonCard key={c.key} c={c} picked={picked.includes(c.key)} onPick={toggle} />)}</div>
          <h2 className="ppl-h">Not named yet <span className="sub">· {fmt(data.groups.length)} groups, biggest first{data.alone ? ` · ${fmt(data.alone)} faces alike no other` : ""}</span></h2>
          <div className="ppl">{data.groups.slice(0, shown).map((c) => <PersonCard key={c.key} c={c} picked={picked.includes(c.key)} onPick={toggle} />)}</div>
          {data.groups.length > shown && <button className="btn" style={{ marginTop: 14 }} onClick={() => setShown((n) => n + 48)}>Show {fmt(Math.min(48, data.groups.length - shown))} more</button>}
        </>
      )}
    </section>
  );
}

/** The picked groups, a face of each, and one button to join them under a name. */
function JoinPanel({ picked, busy, onJoin, onClear, onDrop }: { picked: Card[]; busy: boolean; onJoin: (into: string) => void; onClear: () => void; onDrop: (k: string) => void }) {
  // The names among them, each once; the first is the biggest group's.
  const names = useMemo(() => {
    const seen = new Map<string, Card>();
    for (const c of [...picked].sort((a, b) => b.named + b.suggested - (a.named + a.suggested)))
      if (c.name && !seen.has(c.name.toLowerCase())) seen.set(c.name.toLowerCase(), c);
    return [...seen.values()];
  }, [picked]);
  const [choice, setChoice] = useState<string | null>(null);
  const into = (choice && picked.some((c) => c.key === choice) ? choice : null) ?? names[0]?.key ?? [...picked].sort((a, b) => b.named + b.suggested - (a.named + a.suggested))[0]?.key;
  const total = picked.reduce((n, c) => n + c.named + c.suggested, 0);
  const target = picked.find((c) => c.key === into);
  return (
    <div className="join" role="region" aria-label="Join groups">
      <div className="join-top">
        <b>Join {picked.length} {picked.length === 1 ? "group" : "groups"} into one person</b>
        <button className="icon-btn" aria-label="Pick none" onClick={onClear}><X size={16} /></button>
      </div>
      <div className="join-list">
        {picked.map((c) => (
          <span key={c.key} className="join-item">
            {c.faces[0] !== undefined && <img src={`/api/v1/faces/${c.faces[0]}.jpg`} alt="" width={36} height={36} />}
            <span><b>{c.name || "Not named"}</b><span className="sub">{fmt(c.named + c.suggested)} faces</span></span>
            <button className="icon-btn" aria-label={`Leave out ${c.name || "this group"}`} onClick={() => onDrop(c.key)}><X size={14} /></button>
          </span>
        ))}
      </div>
      {picked.length < 2 ? <p className="sub" style={{ margin: 0 }}>Tick one more card: the group to join it with.</p> : (
        <>
          {names.length > 1 && (
            <div className="join-names" role="radiogroup" aria-label="The name to keep">
              <span className="sub">They have different names. Keep:</span>
              {names.map((c) => (
                <label key={c.key}><input type="radio" name="keep" checked={into === c.key} onChange={() => setChoice(c.key)} />{c.name}</label>
              ))}
            </div>
          )}
          <button className="btn primary" onClick={() => into && onJoin(into)} disabled={busy}>
            <Combine size={16} aria-hidden />Join as {target?.name || "one person"} · {fmt(total)} faces
          </button>
        </>
      )}
    </div>
  );
}

function PersonCard({ c, picked, onPick }: { c: Card; picked: boolean; onPick: (k: string) => void }) {
  const total = c.named + c.suggested;
  return (
    <div className={`ppl-card${picked ? " picked" : ""}`}>
      <a href={`#/people/${c.key}`} className="ppl-faces" aria-label={`${c.name || "Unnamed group"}, ${total} faces`}>
        {c.faces.slice(0, 4).map((f, i) => <img key={f} src={`/api/v1/faces/${f}.jpg`} alt="" title={c.paths?.[i] ?? ""} loading="lazy" width={96} height={96} />)}
      </a>
      <div className="ppl-text">
        <a href={`#/people/${c.key}`}><b>{c.name || "Who is this?"}</b></a>
        <span className="sub">{fmt(total)} faces{c.named && c.suggested ? ` · ${fmt(c.suggested)} to check` : ""}{c.gramps_id ? ` · ${c.gramps_id}` : ""}</span>
      </div>
      <label className="ppl-pick" title="Tick to join with another group"><input type="checkbox" checked={picked} onChange={() => onPick(c.key)} /><span className="visually-hidden">Join {c.name || "this group"} with another group</span></label>
    </div>
  );
}

function Person({ id }: { id: string }) {
  const [limit, setLimit] = useState(96);
  const root = useCopyRoot();
  const { data, error, reload } = useData<Detail>(`/people/${id}?limit=${limit}`, 300_000);
  const everyone = useData<Overview>("/people", 120_000);
  const [listOpen, setListOpen] = useState(false);
  const [name, setName] = useState("");
  const [tree, setTree] = useState("");
  const [picked, setPicked] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => { if (data) { setName(data.name); setTree(data.gramps_id); } }, [data?.key, data?.name, data?.gramps_id]); // eslint-disable-line react-hooks/exhaustive-deps
  const act = async (work: () => Promise<{ key: string }>) => {
    setBusy(true);
    setProblem(null);
    try {
      const { key } = await work();
      setPicked([]);
      if (key !== id) go(`#/people/${key}`);
      else await reload();
    } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  // Someone already named so (another person): saving joins this group to them instead of naming it twice.
  const others = (everyone.data?.people ?? []).filter((c) => c.key !== id && c.name);
  const sameName = others.find((c) => c.name.trim().toLowerCase() === name.trim().replace(/\s+/g, " ").toLowerCase());
  const matches = others.filter((c) => !name.trim() || c.name.toLowerCase().includes(name.trim().toLowerCase())).slice(0, 12);
  const save = () => sameName
    ? act(() => post<{ key: string }>("/people-merge", { keys: [id, sameName.key], into: sameName.key }))
    : act(() => request<{ key: string }>(`/people/${id}`, { method: "PUT", body: JSON.stringify({ name, gramps_id: tree }) }));
  const out = (notAFace: boolean) => act(() => post(`/people/${id}/remove`, { faces: picked, not_a_face: notAFace }));
  const confirm = () => act(() => post(`/people/${id}/confirm`, {}));
  const toggle = (f: number) => setPicked((p) => (p.includes(f) ? p.filter((x) => x !== f) : [...p, f]));
  const suggested = data ? data.total - data.named : 0;
  return (
    <section className="card" aria-labelledby="one">
      <nav className="trail" style={{ marginBottom: 12 }}><a href="#/people"><ArrowLeft size={14} aria-hidden /> People</a></nav>
      {error ? <Problem text={error} /> : !data ? <Skeleton height={420} /> : (
        <>
          <div className="head">
            <div>
              <h1 id="one" style={{ fontSize: 22, margin: 0 }}>{data.name || "Who is this?"}</h1>
              <div className="sub">{fmt(data.total)} faces{data.named ? ` · ${fmt(data.named)} named` : ""}{suggested && data.named ? ` · ${fmt(suggested)} suggested, look alike` : ""}</div>
            </div>
          </div>
          <form className="ppl-form" onSubmit={(e) => { e.preventDefault(); save(); }}>
            <div className="name-pick">
              <label>Name<input value={name} onChange={(e) => { setName(e.target.value); setListOpen(true); }} onFocus={() => setListOpen(true)}
                onBlur={() => setTimeout(() => setListOpen(false), 150)} onKeyDown={(e) => { if (e.key === "Escape") setListOpen(false); }}
                maxLength={120} placeholder="First name and family name" autoComplete="off" role="combobox" aria-expanded={listOpen && matches.length > 0} aria-controls="named-list" /></label>
              {listOpen && matches.length > 0 && (
                <ul id="named-list" className="name-list" role="listbox" aria-label="Already named">
                  <li className="name-list-head" aria-hidden>Already named · pick one to join this group to them</li>
                  {matches.map((c) => (
                    <li key={c.key} role="option" aria-selected={sameName?.key === c.key}>
                      <button type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => { setName(c.name); setListOpen(false); }}>
                        {c.faces[0] !== undefined && <img src={`/api/v1/faces/${c.faces[0]}.jpg`} alt="" width={32} height={32} />}
                        <span><b>{c.name}</b><span className="sub">{fmt(c.named + c.suggested)} faces{c.gramps_id ? ` · ${c.gramps_id}` : ""}</span></span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <label>Family tree id<input value={tree} onChange={(e) => setTree(e.target.value.trim())} maxLength={40} placeholder="I0042" autoComplete="off" /></label>
            {sameName
              ? <button className="btn primary" disabled={busy}><Combine size={16} aria-hidden />Join to {sameName.name}</button>
              : <button className="btn primary" disabled={busy || (name === data.name && tree === data.gramps_id)}><Save size={16} aria-hidden />Save</button>}
            {GRAMPS_ID.test(data.gramps_id) && <a className="btn" href={`${TREE}/person/${data.gramps_id}`} target="_blank" rel="noreferrer noopener"><ExternalLink size={16} aria-hidden />Open in the family tree</a>}
          </form>
          <p className="note" style={{ margin: "6px 0 14px" }}>
            {sameName ? <>{sameName.name} is already a person ({fmt(sameName.named + sameName.suggested)} faces): this group's {fmt(data.total)} faces join them.</>
              : "The id is the one the family tree shows on the person's page (I followed by digits)."}
          </p>
          {problem && <Problem text={problem} />}
          <div className="ppl-actions" aria-live="polite">
            {picked.length ? (
              <>
                <span><b>{picked.length}</b> picked</span>
                <button className="btn" onClick={() => out(false)} disabled={busy}><UserX size={16} aria-hidden />Not {data.name || "this person"}</button>
                <button className="btn" onClick={() => out(true)} disabled={busy}><ImageOff size={16} aria-hidden />Not a face</button>
                <button className="btn" onClick={() => setPicked([])}>Pick none</button>
              </>
            ) : (
              <>
                <span className="sub">Click faces that don't belong, then say why.</span>
                {data.key.startsWith("p") && suggested > 0 && <button className="btn" onClick={confirm} disabled={busy}><Check size={16} aria-hidden />The {fmt(suggested)} suggested are {data.name || "this person"} too</button>}
              </>
            )}
          </div>
          <div className="faces big">
            {data.faces.map((f) => (
              <figure key={f.id} className="face-cell">
                <button className={`face${picked.includes(f.id) ? " picked" : ""}${f.named ? "" : " guess"}`} onClick={() => toggle(f.id)}
                  aria-pressed={picked.includes(f.id)} aria-label={`${f.named ? "Named" : "Suggested"} face from ${f.path ?? "a photo"}`} title={`${root && f.path ? `${root}/` : ""}${f.path ?? ""}\n${f.named ? "Named" : "Suggested: looks alike"} · click to pick`}>
                  <img src={`/api/v1/faces/${f.id}.jpg`} alt="" loading="lazy" decoding="async" width={192} height={192} />
                </button>
                {f.path && <figcaption><span title={root ? `${root}/${f.path}` : f.path}>{f.path.split("/").pop()}</span><CopyPath path={f.path} root={root} /></figcaption>}
              </figure>
            ))}
          </div>
          {data.total > data.faces.length && <button className="btn" style={{ marginTop: 14 }} onClick={() => setLimit((n) => Math.min(n + 96, 3000))}>
            Show {fmt(Math.min(96, data.total - data.faces.length))} more of {fmt(data.total - data.faces.length)}
          </button>}
        </>
      )}
    </section>
  );
}
