import "@/styles/duplicates.css";
import { Check, ChevronLeft, ChevronRight, Clapperboard, CopyCheck, Maximize2, RotateCcw, Sparkles, Trash2, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { CopyPath, useCopyRoot } from "@/components/Actions";
import { Problem, Skeleton } from "@/components/ui";
import { ApiError, request } from "@/lib/api";
import { fmt, size, useData, useSmall } from "@/lib/hooks";

type DupeFile = {
  id: number; path: string; name: string; folder: string; kind: "photo" | "video"; format: string; size: number;
  width: number | null; height: number | null; pixels: number; measured: boolean; duration: number | null;
  date: string | null; has_date: boolean; place: "exact" | "approximate" | "rough" | null; camera: string | null;
  people: string[]; tags: string[]; faces: number; sidecar: boolean; best: boolean; reasons: string[]; worse: string[]; why: string[];
};
type Group = { key: string; kinds: string[]; files: DupeFile[]; best: number; gains: string[]; spare: number;
  choice: { keep: number[]; at: string; by: string | null; applied: string | null } | null };
type Page = { tab: string; state: string; total: number; offset: number; groups: Group[]; chosen: { files_to_go: number; bytes_to_free: number } };
type Tab = { tab: string; label: string; about: string; groups: number; open: number; files: number };

const PLACE = { exact: "Exact", approximate: "Approximate", rough: "Rough" } as Record<string, string>;
const mp = (f: DupeFile) => (f.pixels ? `${fmt(f.pixels / 1e6, 1)} MP` : "");
const when = (d: string | null) => {
  if (!d) return null;
  const m = d.match(/^(\d{4})[:-](\d{2})[:-](\d{2})(?:[ T](\d{2}):(\d{2}))?/);
  if (!m) return d;
  const date = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) + (m[4] ? ` · ${m[4]}:${m[5]}` : "");
};
const length = (s: number | null) => (s == null ? null : s >= 60 ? `${Math.floor(s / 60)} min ${Math.round(s % 60)} s` : `${Math.round(s)} s`);

/** One fact per row for every copy, so that copies read across; a value that differs is shown in bold. */
const FACTS: { label: string; show: (f: DupeFile) => string | null; better?: (f: DupeFile, all: DupeFile[]) => boolean }[] = [
  { label: "Resolution", show: (f) => (f.width ? `${f.width} × ${f.height} · ${mp(f)}` : null), better: (f, all) => f.pixels > 0 && f.pixels >= 0.98 * Math.max(...all.map((g) => g.pixels)) },
  { label: "File size", show: (f) => size(f.size), better: (f, all) => f.size === Math.max(...all.map((g) => g.size)) },
  { label: "Format", show: (f) => f.format },
  { label: "Length", show: (f) => (f.kind === "video" ? length(f.duration) : null) },
  { label: "Taken", show: (f) => when(f.date), better: (f) => f.has_date },
  { label: "Place", show: (f) => (f.place ? PLACE[f.place] ?? f.place : null), better: (f) => f.place === "exact" },
  { label: "Camera", show: (f) => f.camera, better: (f) => !!f.camera },
  { label: "People", show: (f) => (f.people.length ? f.people.join(", ") : null), better: (f) => f.people.length > 0 },
  { label: "Faces found", show: (f) => (f.faces ? String(f.faces) : null) },
  { label: "Tags file (XMP)", show: (f) => (f.sidecar ? "Yes" : null), better: (f) => f.sidecar },
];

function Preview({ files, index, onClose }: { files: DupeFile[]; index: number; onClose: () => void }) {
  const [at, setAt] = useState(index);
  const f = files[at];
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      if (e.key === "ArrowRight") setAt((i) => (i + 1) % files.length);
      if (e.key === "ArrowLeft") setAt((i) => (i - 1 + files.length) % files.length);
    };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [files.length, onClose]);
  return (
    <div className="lightbox" role="dialog" aria-modal="true" aria-label={`${f.name}, copy ${at + 1} of ${files.length}`} onClick={onClose}>
      <figure onClick={(e) => e.stopPropagation()}>
        <img src={`/api/v1/files/${f.id}/thumb.jpg?big=true`} alt={f.name} />
        <figcaption>
          <b>{f.name}</b>{f.best && <span className="pill good">Best copy</span>}
          <span className="sub">{f.width ? `${f.width} × ${f.height}` : ""} · {size(f.size)} · {f.format} · copy {at + 1} of {files.length}</span>
          <span className="sub mono">{f.path}</span>
        </figcaption>
        {files.length > 1 && <>
          <button className="nav prev" aria-label="Copy before" onClick={() => setAt((at - 1 + files.length) % files.length)}><ChevronLeft size={22} /></button>
          <button className="nav next" aria-label="Copy after" onClick={() => setAt((at + 1) % files.length)}><ChevronRight size={22} /></button>
        </>}
        <button className="close" aria-label="Close" onClick={onClose}><X size={20} /></button>
      </figure>
    </div>
  );
}

function GroupCard({ tab, group, onDone }: { tab: string; group: Group; onDone: (message: string) => void }) {
  const decided = group.choice;
  const [keep, setKeep] = useState<Set<number>>(() => new Set(decided ? decided.keep : [group.best]));
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [preview, setPreview] = useState<number | null>(null);
  const root = useCopyRoot();
  // The best copy first, then the rest as the server sent them.
  const files = useMemo(() => [...group.files].sort((a, b) => Number(b.best) - Number(a.best)), [group.files]);
  const going = files.filter((f) => !keep.has(f.id));
  const frees = going.reduce((a, f) => a + f.size, 0);
  const differs = (fact: (typeof FACTS)[number]) => new Set(files.map((f) => fact.show(f) ?? "")).size > 1;
  const toggle = (id: number) => {
    if (decided) return;
    const next = new Set(keep);
    if (next.has(id)) next.delete(id); else next.add(id);
    setKeep(next);
  };
  const save = async (ids: number[]) => {
    setBusy(true); setProblem(null);
    try {
      await request(`/dupes/${tab}/${group.key}`, { method: "PUT", body: JSON.stringify({ keep: ids }) });
      onDone(ids.length === files.length ? "Saved: keep every copy." : `Saved: keep ${ids.length}, delete ${files.length - ids.length} later.`);
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : "The choice wasn't saved.");
    } finally { setBusy(false); }
  };
  const undo = async () => {
    setBusy(true);
    try {
      await request(`/dupes/${tab}/${group.key}`, { method: "DELETE" });
      onDone("Choice undone: the group is back in To review.");
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : "It wasn't undone.");
    } finally { setBusy(false); }
  };
  const shown = FACTS.filter((fact) => files.some((f) => fact.show(f)));
  const small = useSmall();
  const copyCard = (f: (typeof files)[number], i: number) => (
          <div key={f.id} className={`copy ${keep.has(f.id) ? "kept" : "goes"}`}>
            <button className="shot" onClick={() => setPreview(i)} aria-label={`Look at ${f.name} larger`}>
              <img src={`/api/v1/files/${f.id}/thumb.jpg?big=true`} alt="" loading="lazy" />
              {f.kind === "video" && <span className="badge-v"><Clapperboard size={14} aria-hidden />{length(f.duration)}</span>}
              <span className="zoom" aria-hidden><Maximize2 size={14} /></span>
            </button>
            <label className="keep">
              <input type="checkbox" checked={keep.has(f.id)} disabled={!!decided} onChange={() => toggle(f.id)} />
              {keep.has(f.id) ? "Keep" : "Delete"}
              {f.best && <span className="pill good"><Sparkles size={12} aria-hidden />Best copy</span>}
            </label>
            {f.best && f.why.length > 0 && (
              <div className="best-why">
                <b>Why this one</b>
                <ol>{f.why.map((w) => <li key={w}>{w}</li>)}</ol>
              </div>
            )}
            <div className="why">
              {!f.best && f.reasons.map((r) => <span key={r} className="ok"><Check size={13} aria-hidden />{r}</span>)}
              {f.worse.map((r) => <span key={r} className="bad">{r}</span>)}
            </div>
          </div>
  );
  const factClass = (fact: (typeof shown)[number], f: (typeof files)[number]) => {
    const good = !!fact.better && fact.better(f, files) && !files.every((g) => fact.better!(g, files)) && differs(fact);
    return `fact ${differs(fact) ? "diff" : ""} ${good ? "good" : ""}`;
  };
  return (
    <article className="card dupe" aria-label={`${files.length} copies of ${files[0].name}`}>
      <div className="head" style={{ marginBottom: 12 }}>
        <div>
          <h3 style={{ margin: 0 }}>{files.length} copies · {group.kinds.join(", ")}</h3>
          <div className="sub">Keeping only the best copy frees {size(group.spare)}.{group.gains.length > 0 && ` The best copy has no ${group.gains.join(" or ")}: ${group.gains.length === 1 ? "it gets it" : "it gets them"} from another copy before the others go.`}</div>
        </div>
      </div>
      {small ? (
        <div className="copies stacked">
          {files.map((f, i) => (
            <div key={f.id} className="copy-block">
              {copyCard(f, i)}
              <dl>
                {shown.map((fact) => <div key={fact.label} style={{ display: "contents" }}><dt>{fact.label}</dt><dd className={factClass(fact, f)}>{fact.show(f) ?? <span className="none">None</span>}</dd></div>)}
                <dt>Where</dt><dd className="mono path"><span className="with-copy">{f.path}<CopyPath path={f.path} root={root} /></span></dd>
              </dl>
            </div>
          ))}
        </div>
      ) : (
      <div className="copies" style={{ gridTemplateColumns: `150px repeat(${files.length}, minmax(220px, 1fr))` }}>
        <div />
        {files.map((f, i) => copyCard(f, i))}
        {shown.map((fact) => (
          <div key={fact.label} className="fact-row" style={{ display: "contents" }}>
            <div className="fact-name">{fact.label}</div>
            {files.map((f) => <div key={f.id} className={factClass(fact, f)}>{fact.show(f) ?? <span className="none">None</span>}</div>)}
          </div>
        ))}
        <div className="fact-name">Where</div>
        {files.map((f) => <div key={f.id} className="fact mono path" title={f.path}><span className="with-copy">{f.path}<CopyPath path={f.path} root={root} /></span></div>)}
      </div>
      )}
      <div className="dupe-foot">
        {problem && <Problem text={problem} />}
        {decided ? (
          <>
            <span className="sub">Saved{decided.by ? ` by ${decided.by}` : ""}: keep {decided.keep.length}, delete {files.length - decided.keep.length}{decided.applied ? " · carried out" : " · not carried out yet"}.</span>
            {!decided.applied && <button onClick={undo} disabled={busy}><RotateCcw size={16} aria-hidden />Undo</button>}
          </>
        ) : (
          <>
            <span className="sub">{going.length ? <>Delete {going.length} {going.length === 1 ? "copy" : "copies"}, frees <b>{size(frees)}</b>.</> : "Keep every copy: nothing is deleted."}</span>
            <button onClick={() => save(files.map((f) => f.id))} disabled={busy}>Keep all</button>
            <button className="primary" onClick={() => save([...keep])} disabled={busy || keep.size === 0}>
              {going.length ? <Trash2 size={16} aria-hidden /> : <CopyCheck size={16} aria-hidden />}Save choice
            </button>
          </>
        )}
      </div>
      {preview !== null && <Preview files={files} index={preview} onClose={() => setPreview(null)} />}
    </article>
  );
}

export function Duplicates({ first }: { first?: string } = {}) {
  const tabs = useData<{ tabs: Tab[] }>("/dupes", 120_000);
  const [tab, setTab] = useState(first || "exact");
  const [state, setState] = useState<"open" | "decided">("open");
  const [limit, setLimit] = useState(12);
  const page = useData<Page>(`/dupes/${tab}?state=${state}&limit=${limit}`, 600_000);
  const [message, setMessage] = useState<string | null>(null);
  const current = tabs.data?.tabs.find((t) => t.tab === tab);
  const done = (text: string) => { setMessage(text); page.reload(); tabs.reload(); };
  useEffect(() => { setLimit(12); }, [tab, state]);
  return (
    <main className="wrap" id="duplicates">
      <section className="card">
        <div className="head"><div>
          <h2>Duplicates</h2>
          <div className="sub">Copies side by side, the best copy first, with why it won: the most real pixels (as decoded, not as the tags say), then the most tags, then the biggest file (the least compressed), then a name without a copy mark like "(1)". Tick the ones to keep and save. Nothing is deleted from this page: saved choices are carried out on lab2 by the photo tools, after you confirm, and the tags a kept copy lacks are copied from the others first.</div>
        </div></div>
        <div className="tabs" role="tablist" aria-label="Kind of duplicate">
          {(tabs.data?.tabs ?? []).map((t) => (
            <button key={t.tab} role="tab" aria-selected={t.tab === tab} onClick={() => { setTab(t.tab); history.replaceState(null, "", t.tab === "exact" ? "#/duplicates" : `#/duplicates?tab=${t.tab}`); }}>
              {t.label}<span className="count">{fmt(t.open)}</span>
            </button>
          ))}
        </div>
        {current && <p className="sub" style={{ margin: "10px 0 0" }}>{current.about} {fmt(current.groups)} groups, {fmt(current.files)} files.</p>}
        <div className="row" style={{ justifyContent: "space-between", alignItems: "center", marginTop: 14 }}>
          <div className="seg" role="group" aria-label="Which groups">
            <button aria-pressed={state === "open"} onClick={() => setState("open")}>To review</button>
            <button aria-pressed={state === "decided"} onClick={() => setState("decided")}>Decided</button>
          </div>
          {page.data && page.data.chosen.files_to_go > 0 && (
            <span className="sub">Saved so far: <b>{fmt(page.data.chosen.files_to_go)}</b> {page.data.chosen.files_to_go === 1 ? "file" : "files"} to delete, freeing <b>{size(page.data.chosen.bytes_to_free)}</b>. Ask Claude to carry them out.</span>
          )}
        </div>
        {message && <div className="note" role="status" style={{ marginTop: 10 }}>{message}</div>}
      </section>
      {page.error ? <Problem text={page.error} /> : !page.data ? <Skeleton height={420} /> : page.data.groups.length === 0 ? (
        <section className="card"><div className="empty">{state === "open"
          ? current && current.groups === 0 ? "None found. Duplicates are listed in step 5 of the build, after fingerprints and faces." : "All reviewed here."
          : "No choices saved yet."}</div></section>
      ) : (
        <>
          {page.data.groups.map((g) => <GroupCard key={`${g.key}-${state}`} tab={tab} group={g} onDone={done} />)}
          {page.data.total > page.data.groups.length && (
            <button style={{ alignSelf: "center", margin: "0 auto" }} onClick={() => setLimit(limit + 12)}>
              Show more ({fmt(page.data.total - page.data.groups.length)} left)
            </button>
          )}
        </>
      )}
    </main>
  );
}
