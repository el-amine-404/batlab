import { ArrowLeft, Check, Combine, ExternalLink, ImageOff, PenLine, RefreshCw, Save, UserPlus, UserX, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { CopyPath, useCopyRoot } from "@/components/Actions";
import { Problem, Skeleton } from "@/components/ui";
import { ApiError, post, request } from "@/lib/api";
import { Pager } from "@/components/Pager";
import { fmt, useData, useDismiss, usePersisted, useTabState } from "@/lib/hooks";

type Card = { key: string; name: string; gramps_id: string; named: number; suggested: number; faces: number[]; paths: string[] };
type Overview = { people: Card[]; groups: Card[]; alone: number; faces: number; named: number; found: number; in_videos: number; too_small: number };
type Face = { id: number; file_id: number; path: string | null; named: boolean };
type Detail = { key: string; name: string; gramps_id: string; total: number; offset: number; named: number; faces: Face[] };

// The family tree (Gramps Web) shows a person at /person/<their id>.
const TREE = "https://family.homelab.lan";
const GRAMPS_ID = /^I\d+$/;

const GROUP_SIZES = ["24", "48", "96", "192"] as const;
const FACE_SIZES = ["48", "96", "192", "480"] as const;

const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
const go = (hash: string) => { location.hash = hash; };

/** #/people: everyone the faces were grouped into; #/people/<key>: one of them. */
export function PeoplePage({ path }: { path: string }) {
  const key = path.split("/")[2];
  return <main className="wrap">{key ? <Person key={key} id={key} /> : <Everyone />}</main>;
}

function Everyone() {
  const { data, error, reload } = useData<Overview>("/people", 120_000);
  // Kept for the tab: open a group, come back, and the page and the ticks are as they were.
  const [picked, setPicked] = useTabState<string[]>("people:picked", []);
  const [page, setPage] = useTabState<number>("people:page", 0);
  const [sizeText, setSizeText] = usePersisted("people:groups-per-page", "48", GROUP_SIZES);
  const GROUPS_PAGE = Number(sizeText);
  // A new size keeps the first group shown where it was.
  const resize = (n: number) => { setPage(Math.floor((Math.min(page, pages - 1) * GROUPS_PAGE) / n)); setSizeText(String(n) as (typeof GROUP_SIZES)[number]); };
  const [busy, setBusy] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const toggle = (k: string) => setPicked((p) => (p.includes(k) ? p.filter((x) => x !== k) : [...p, k]));
  const all = data ? [...data.people, ...data.groups] : [];
  const pages = data ? Math.max(1, Math.ceil(data.groups.length / GROUPS_PAGE)) : 1;
  const shownPage = Math.min(page, pages - 1);
  const turn = (n: number) => { setPage(n); document.getElementById("not-named")?.scrollIntoView({ block: "start", behavior: "smooth" }); };
  // A ticked group that is gone (joined, grouped again) is dropped.
  useEffect(() => { if (data) setPicked((p) => p.filter((k) => all.some((c) => c.key === k))); }, [data]); // eslint-disable-line react-hooks/exhaustive-deps
  const regroup = async () => {
    setBusy("Grouping the faces again, about a minute…");
    setProblem(null);
    try { await post("/people-regroup", {}); await reload(); } catch (e) { setProblem(said(e)); } finally { setBusy(null); }
  };
  const [done, setDone] = useState<string | null>(null);
  // Groups added to someone already named, from the list: stay where you are, and say what happened.
  const addTo = async (keys: string[], person: Card) => {
    setBusy(`Adding to ${person.name}…`);
    setProblem(null);
    setDone(null);
    try {
      await post<{ key: string }>("/people-merge", { keys: [...keys.filter((k) => k !== person.key), person.key], into: person.key });
      const faces = keys.reduce((n, k) => { const c = all.find((x) => x.key === k); return n + (c ? c.named + c.suggested : 0); }, 0);
      setPicked((p) => p.filter((k) => !keys.includes(k)));
      await reload();
      setDone(`Added ${keys.length === 1 ? "1 group" : `${keys.length} groups`} (${fmt(faces)} faces) to ${person.name}.`);
    } catch (e) { setProblem(said(e)); } finally { setBusy(null); }
  };
  // A group named from the list: it becomes a person, and the list stays where it was.
  const nameGroup = async (key: string, name: string) => {
    setBusy(`Naming ${name}…`);
    setProblem(null);
    setDone(null);
    try {
      await request<{ key: string }>(`/people/${key}`, { method: "PUT", body: JSON.stringify({ name, gramps_id: "" }) });
      const c = all.find((x) => x.key === key);
      setPicked((p) => p.filter((k) => k !== key));
      await reload();
      setDone(`Named ${name}${c ? ` (${fmt(c.named + c.suggested)} faces)` : ""}. It is now under Named.`);
    } catch (e) { setProblem(said(e)); } finally { setBusy(null); }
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
      {done && !busy && <p className="note done-note" role="status"><Check size={15} aria-hidden />{done}<button className="icon-btn" aria-label="Close" onClick={() => setDone(null)}><X size={14} /></button></p>}
      {problem && <Problem text={problem} />}
      {picked.length > 0 ? <JoinPanel picked={picked.map((k) => all.find((x) => x.key === k)).filter((c): c is Card => !!c)}
        busy={!!busy} onJoin={merge} onClear={() => setPicked([])} onDrop={toggle} people={data?.people ?? []} onAdd={addTo} />
        : all.length > 1 && <p className="join-hint">Same person in two groups? Tick <span className="tick" aria-hidden /> on both cards to join them.</p>}
      {error ? <Problem text={error} /> : !data ? <Skeleton height={420} /> : all.length === 0 ? (
        <div className="empty">No groups yet: the faces are grouped in the build, after the duplicates.</div>
      ) : (
        <>
          {data.people.length > 0 && <h2 className="ppl-h">Named <span className="sub">{fmt(data.people.length)} {data.people.length === 1 ? "person" : "people"}</span></h2>}
          <div className="ppl">{data.people.map((c) => <PersonCard key={c.key} c={c} picked={picked.includes(c.key)} onPick={toggle} />)}</div>
          <h2 className="ppl-h" id="not-named">Not named yet <span className="sub">{fmt(data.groups.length)} {data.groups.length === 1 ? "group" : "groups, biggest first"}{data.alone ? ` · ${fmt(data.alone)} faces alike no other` : ""}</span></h2>
          <Pager page={shownPage} size={GROUPS_PAGE} total={data.groups.length} onPage={turn} label="Pages of groups" sizes={GROUP_SIZES.map(Number)} onSize={resize} unit="groups a page" />
          <div className="ppl">{data.groups.slice(shownPage * GROUPS_PAGE, (shownPage + 1) * GROUPS_PAGE).map((c) => <PersonCard key={c.key} c={c} picked={picked.includes(c.key)} onPick={toggle} people={data.people} onAdd={addTo} onName={nameGroup} busy={!!busy} />)}</div>
          <Pager page={shownPage} size={GROUPS_PAGE} total={data.groups.length} onPage={turn} label="Pages of groups" sizes={GROUP_SIZES.map(Number)} onSize={resize} unit="groups a page" />
        </>
      )}
    </section>
  );
}

/** The picked groups, a face of each, and one button to join them under a name. */
function JoinPanel({ picked, busy, onJoin, onClear, onDrop, people, onAdd }: {
  picked: Card[]; busy: boolean; onJoin: (into: string) => void; onClear: () => void; onDrop: (k: string) => void;
  people: Card[]; onAdd: (keys: string[], person: Card) => void;
}) {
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
      <span className="join-title">{picked.length < 2 ? "Join" : `Join ${picked.length}`}</span>
      <div className="join-list">
        {picked.map((c) => (
          <span key={c.key} className="join-item" title={`${fmt(c.named + c.suggested)} faces`}>
            {c.faces[0] !== undefined && <img src={`/api/v1/faces/${c.faces[0]}.jpg`} alt="" width={26} height={26} />}
            {c.name || "Not named"}
            <button className="icon-btn" aria-label={`Leave out ${c.name || "this group"}`} onClick={() => onDrop(c.key)}><X size={13} /></button>
          </span>
        ))}
      </div>
      {picked.length < 2 ? <span className="sub" style={{ fontSize: 13 }}>with… tick another card, or add it to someone</span> : names.length > 1 && (
        <div className="join-names" role="radiogroup" aria-label="The name to keep">
          <span className="sub">Keep the name</span>
          {names.map((c) => (
            <label key={c.key}><input type="radio" name="keep" checked={into === c.key} onChange={() => setChoice(c.key)} />{c.name}</label>
          ))}
        </div>
      )}
      <span className="join-end">
        {people.length > 0 && <AddTo people={people.filter((p) => !picked.some((c) => c.key === p.key))} busy={busy}
          label={picked.length === 1 ? "Add to…" : "Add all to…"} onPick={(person) => onAdd(picked.map((c) => c.key), person)} />}
        {picked.length >= 2 && <button className="btn primary small" onClick={() => into && onJoin(into)} disabled={busy}>
          <Combine size={15} aria-hidden />Join as {target?.name || "one person"} · {fmt(total)} faces
        </button>}
        <button className="icon-btn" aria-label="Pick none" onClick={onClear}><X size={16} /></button>
      </span>
    </div>
  );
}

/** A button that opens the people already named, searchable; picking one adds to them. */
function AddTo({ people, busy, label, onPick, small, onNew }: {
  people: Card[]; busy: boolean; label: string; onPick: (person: Card) => void; small?: boolean; onNew?: (name: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const box = useRef<HTMLDivElement>(null);
  useDismiss(box, open, () => setOpen(false));
  const typed = text.trim().replace(/\s+/g, " ");
  const shown = people.filter((p) => p.name.toLowerCase().includes(typed.toLowerCase())).slice(0, 30);
  const same = people.find((p) => p.name.trim().toLowerCase() === typed.toLowerCase());
  const fresh = onNew && typed && !same ? typed : null;
  const enter = () => {
    if (same) onPick(same);
    else if (fresh) onNew!(fresh);
    else if (shown[0]) onPick(shown[0]);
    else return;
    setOpen(false);
  };
  return (
    <div className="add-to" ref={box}>
      <button type="button" className={`btn small${small ? " ghost" : ""}`} onClick={() => { setOpen((o) => !o); setText(""); }} disabled={busy} aria-expanded={open}>
        {onNew ? <PenLine size={14} aria-hidden /> : <UserPlus size={14} aria-hidden />}{label}
      </button>
      {open && (
        <div className="add-to-pop" role="dialog" aria-label="Add to someone already named">
          <input autoFocus value={text} onChange={(e) => setText(e.target.value)} maxLength={120}
            placeholder={onNew ? "First name and family name" : "Search a name"} aria-label={onNew ? "Their name" : "Search a name"}
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); enter(); } }} />
          {fresh && (
            <button type="button" className="btn primary small" onClick={() => { onNew!(fresh); setOpen(false); }}>
              <PenLine size={14} aria-hidden />Name this group “{fresh}”
            </button>
          )}
          {onNew && shown.length > 0 && <div className="name-list-head">{same ? `${same.name} is already named: pick to add this group to them` : typed ? "Or add to someone already named" : "Already named: pick one to add this group to them"}</div>}
          <ul className="name-list in-pop" role="listbox">
            {shown.map((p) => (
              <li key={p.key} role="option" aria-selected={false}>
                <button type="button" onClick={() => { onPick(p); setOpen(false); }}>
                  {p.faces[0] !== undefined && <img src={`/api/v1/faces/${p.faces[0]}.jpg`} alt="" width={32} height={32} />}
                  <span><b>{p.name}</b><span className="sub">{fmt(p.named + p.suggested)} faces{p.gramps_id ? ` · ${p.gramps_id}` : ""}</span></span>
                </button>
              </li>
            ))}
            {shown.length === 0 && !onNew && <li className="name-list-head">No one named so.</li>}
          </ul>
        </div>
      )}
    </div>
  );
}

function PersonCard({ c, picked, onPick, people, onAdd, onName, busy }: {
  c: Card; picked: boolean; onPick: (k: string) => void; people?: Card[]; onAdd?: (keys: string[], person: Card) => void;
  onName?: (key: string, name: string) => void; busy?: boolean;
}) {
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
      {people && onAdd && onName && <AddTo people={people} busy={!!busy} label="Name…" small onPick={(person) => onAdd([c.key], person)} onNew={(name) => onName(c.key, name)} />}
      <label className="ppl-pick" title="Tick to join with another group"><input type="checkbox" checked={picked} onChange={() => onPick(c.key)} /><span className="visually-hidden">Join {c.name || "this group"} with another group</span></label>
    </div>
  );
}

function Person({ id }: { id: string }) {
  const [page, setPage] = useTabState<number>(`people:${id}:page`, 0);
  const [sizeText, setSizeText] = usePersisted("people:faces-per-page", "96", FACE_SIZES);
  const FACES_PAGE = Number(sizeText);
  const resize = (n: number) => { setPage(Math.floor((page * FACES_PAGE) / n)); setSizeText(String(n) as (typeof FACE_SIZES)[number]); };
  const root = useCopyRoot();
  const { data, error, reload } = useData<Detail>(`/people/${id}?offset=${page * FACES_PAGE}&limit=${FACES_PAGE}`, 300_000);
  const turn = (n: number) => { setPage(n); document.getElementById("faces-top")?.scrollIntoView({ block: "start", behavior: "smooth" }); };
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
          <div id="faces-top" />
          <Pager page={page} size={FACES_PAGE} total={data.total} onPage={turn} label="Pages of faces" sizes={FACE_SIZES.map(Number)} onSize={resize} unit="faces a page" />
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
          <Pager page={page} size={FACES_PAGE} total={data.total} onPage={turn} label="Pages of faces" sizes={FACE_SIZES.map(Number)} onSize={resize} unit="faces a page" />
        </>
      )}
    </section>
  );
}
