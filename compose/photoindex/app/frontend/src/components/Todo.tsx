import "@/styles/todo.css";
import { ArrowRight, CircleCheck, Hourglass, ScanEye, Zap } from "lucide-react";

import { Problem, Skeleton } from "@/components/ui";
import { fmt, useData } from "@/lib/hooks";

// ---- #/todo: what to do next (GET /todo, photoindex/todo.py) -------------------------------------------------
// Every task left, the quickest and surest first, each with how many, what it gives and a button to where it is
// done; how far the library is at the top. The Overview shows the first three.

type Face = { key: string; face: number | null; faces?: number; videos?: number; name?: string };
type Progress = { label: string; done: number; total: number; pct: number; after: number };
export type Task = { key: string; kind: "sure" | "eye" | "long"; title: string; about: string; count: number; href: string; action: string;
  progress: Progress | null; faces?: Face[] };
type Summary = { key: string; label: string; done: number; total: number; pct: number };
export type TodoData = { tasks: Task[]; summary: Summary[]; seconds: number };

const KINDS = [
  { kind: "sure", title: "Quick and sure", about: "One press does many, and the app is sure of them.", icon: Zap },
  { kind: "eye", title: "Needs your eye", about: "You say who or what: each answer counts for many photos.", icon: ScanEye },
  { kind: "long", title: "Takes a while", about: "Looked at one by one, when there is time.", icon: Hourglass },
] as const;

const shown = (pct: number) => `${pct < 100 ? Math.floor(pct) : 100} %`;

/** A bar of how far; `after`: how far once the task is done, the gain drawn lighter. */
function Bar({ pct, after, label }: { pct: number; after?: number; label: string }) {
  return (
    <span className="todo-bar" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct} aria-label={label}>
      <span style={{ width: `${Math.max(pct, pct > 0 ? 1.5 : 0)}%` }} />
      {after !== undefined && after > pct && <span className="todo-gain" style={{ width: `${Math.max(after - pct, 1)}%` }} />}
    </span>
  );
}

function Faces({ faces }: { faces: Face[] }) {
  return (
    <span className="todo-faces">
      {faces.map((f) => (
        <a key={f.key} href={`#/people/${f.key}`} title={f.name ? `${f.name}: ${fmt(f.videos ?? 0)} videos` : `${fmt(f.faces ?? 0)} faces, no one named`}>
          {f.face ? <img src={`/api/v1/faces/${f.face}.jpg?v=2`} alt={f.name ?? "An unnamed group of faces"} width={44} height={44} loading="lazy" /> : <span className="todo-noface" />}
          <span className="todo-face-n">{fmt(f.faces ?? f.videos ?? 0)}</span>
        </a>
      ))}
    </span>
  );
}

export function TaskCard({ t, first }: { t: Task; first: boolean }) {
  return (
    <li className="todo-task">
      <div className="todo-text">
        <h3>{t.title}</h3>
        <p className="sub">{t.about}</p>
        {t.faces && t.faces.length > 0 && <Faces faces={t.faces} />}
        {t.progress && shown(t.progress.after) !== shown(t.progress.pct) && (
          <p className="todo-progress sub" title={`${fmt(t.progress.done)} of ${fmt(t.progress.total)} now`}>
            <Bar pct={t.progress.pct} after={t.progress.after} label={`${t.progress.label}: ${shown(t.progress.pct)}, ${shown(t.progress.after)} once done`} />
            <span>{t.progress.label}: {shown(t.progress.pct)} <ArrowRight size={12} aria-label="then" /> <b>{shown(t.progress.after)}</b></span>
          </p>)}
      </div>
      <a className={`btn${first ? " primary" : ""} todo-go`} href={t.href}>{t.action}<ArrowRight size={16} aria-hidden /></a>
    </li>
  );
}

export function TodoSummary({ summary }: { summary: Summary[] }) {
  return (
    <ul className="todo-summary" aria-label="How far the library is">
      {summary.map((s) => (
        <li key={s.key}>
          <span className="todo-summary-head"><span>{s.label}</span><b>{shown(s.pct)}</b></span>
          <Bar pct={s.pct} label={`${s.label}: ${s.pct} %`} />
          <span className="sub">{fmt(s.done)} of {fmt(s.total)}</span>
        </li>
      ))}
    </ul>
  );
}

export function TodoPage() {
  const { data, error } = useData<TodoData>("/todo", 120_000);
  const firstKey = data?.tasks[0]?.key;
  return (
    <main className="wrap todo-page">
      <section className="card">
        <h1>To do</h1>
        <p className="sub todo-lead">Everything left, the quickest and surest first. Each button opens the page where it is done; every change there can be undone.</p>
        {error && <Problem text={error} />}
        {!data && !error ? <Skeleton height={120} /> : data && <TodoSummary summary={data.summary} />}
      </section>
      {!data && !error && <section className="card"><Skeleton height={520} /></section>}
      {data && data.tasks.length === 0 && (
        <section className="card"><div className="empty"><CircleCheck size={28} aria-hidden />Nothing left to do: every photo is dated, placed and named as far as the app can tell.</div></section>
      )}
      {data && KINDS.map(({ kind, title, about, icon: Icon }) => {
        const tasks = data.tasks.filter((t) => t.kind === kind);
        if (!tasks.length) return null;
        return (
          <section key={kind} className="card" aria-labelledby={`todo-${kind}`}>
            <h2 id={`todo-${kind}`} className="todo-kind"><Icon size={18} aria-hidden />{title}<span className="sub">{fmt(tasks.length)}</span></h2>
            <p className="sub todo-kind-about">{about}</p>
            <ol className="todo-list">{tasks.map((t) => <TaskCard key={t.key} t={t} first={t.key === firstKey} />)}</ol>
          </section>
        );
      })}
    </main>
  );
}

/** The Overview's part: the first three tasks and a link to them all. */
export function TodoNext() {
  const { data } = useData<TodoData>("/todo", 120_000);
  if (!data) return <section className="card" aria-label="What to do next"><Skeleton height={220} /></section>;
  if (!data.tasks.length) return null;
  return (
    <section className="card todo-next" aria-labelledby="todo-next">
      <div className="todo-next-head">
        <h2 id="todo-next">What to do next</h2>
        <a href="#/todo" className="link-btn">All {fmt(data.tasks.length)} to do</a>
      </div>
      <ol className="todo-list">{data.tasks.slice(0, 3).map((t, i) => <TaskCard key={t.key} t={t} first={i === 0} />)}</ol>
    </section>
  );
}
