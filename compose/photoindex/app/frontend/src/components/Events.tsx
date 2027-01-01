import "@/styles/events.css";
import { CalendarRange, ChevronLeft, FolderOpen, Images, MapPin, Route, Search, Video, X } from "lucide-react";
import { lazy, Suspense, useEffect, useState } from "react";

import { PhotoView } from "@/components/LazyPhotoView";
import { Problem, Skeleton } from "@/components/ui";
import { fmt, useData, type Palette } from "@/lib/hooks";
import type { Stop as MapStop } from "@/components/RouteMap";

const RouteMap = lazy(() => import("@/components/RouteMap"));

// ---- #/events: the outings (GET /events, photoindex/events.py) and one event's page (#/events/e123) ---------

type Person = { key: string; name: string; age: string; files: number };
type Card = {
  id: string; name: string; name_from: "folder" | "place" | "town" | "people" | "theme"; folder: string; start: string; end: string; days: number;
  photos: number; videos: number; cover: number; people: Person[]; more_people: number; stops: number; km: number;
};
type List = { total: number; offset: number; events: Card[]; years: { year: number; count: number }[]; all: number };
type Stop = MapStop & { start: string; end: string; file: number; place: string };
type Detail = Card & { files: number[]; stop_list: Stop[] };

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const PAGE = 40;

/** 2019-05-04T10:02 to 2019-05-04T16:40 as "Sat 4 May 2019 · 10:02–16:40"; over days "4–6 May 2019". */
export function span(start: string, end: string) {
  const a = new Date(`${start}:00`), b = new Date(`${end}:00`);
  const hm = (d: Date) => `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  if (start.slice(0, 10) === end.slice(0, 10)) {
    const day = `${WEEKDAYS[a.getDay()]} ${a.getDate()} ${MONTHS[a.getMonth()]} ${a.getFullYear()}`;
    return start === end ? `${day} · ${hm(a)}` : `${day} · ${hm(a)}–${hm(b)}`;
  }
  if (a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth()) return `${a.getDate()}–${b.getDate()} ${MONTHS[a.getMonth()]} ${a.getFullYear()}`;
  return `${a.getDate()} ${MONTHS[a.getMonth()]} – ${b.getDate()} ${MONTHS[b.getMonth()]} ${b.getFullYear()}`;
}
const hm = (t: string) => t.slice(11, 16);
const counts = (c: { photos: number; videos: number }) =>
  [c.photos ? `${fmt(c.photos)} ${c.photos === 1 ? "photo" : "photos"}` : "", c.videos ? `${fmt(c.videos)} ${c.videos === 1 ? "video" : "videos"}` : ""].filter(Boolean).join(" · ");
const FROM: Record<Card["name_from"], string> = {
  folder: "Named after its folder", place: "Named after the saved place most of it was taken at", town: "Named after the town it was taken in",
  people: "Named after who is in it: nothing else says what it was", theme: "Named after its theme: nothing else says what it was",
};
const who = (people: Person[], more: number) => {
  const firsts = people.map((p) => p.name.split(" ")[0]);
  const said = people.map((p, i) => { const n = firsts.indexOf(firsts[i]) !== firsts.lastIndexOf(firsts[i]) ? p.name : firsts[i]; return p.age ? `${n}, ${p.age}` : n; });
  return said.join(" · ") + (more ? ` · ${fmt(more)} more` : "");
};

function EventCard({ e }: { e: Card }) {
  return (
    <li className="event-card">
      <a href={`#/events/${e.id}`} className="event-link">
        <span className="event-cover"><img src={`/api/v1/files/${e.cover}/thumb.jpg`} alt="" loading="lazy" width={320} height={200} />
          {e.videos > 0 && <span className="event-badge"><Video size={12} aria-hidden />{fmt(e.videos)}</span>}</span>
        <span className="event-text">
          <b className="event-name" title={FROM[e.name_from]}>{e.name}</b>
          <span className="sub">{span(e.start, e.end)}</span>
          <span className="sub">{counts(e)}{e.stops > 1 ? ` · ${e.stops} stops, ${fmt(e.km, e.km < 10 ? 1 : 0)} km` : ""}</span>
          {e.people.length > 0 && <span className="event-who">{who(e.people.slice(0, 4), Math.max(e.people.length - 4, 0) + e.more_people)}</span>}
        </span>
      </a>
    </li>
  );
}

function EventList() {
  const q0 = new URLSearchParams(location.hash.split("?")[1] ?? "");
  const [year, setYear] = useState<string>(q0.get("year") ?? "");
  const [text, setText] = useState(q0.get("q") ?? "");
  const [words, setWords] = useState(text);
  const [shown, setShown] = useState(PAGE);
  useEffect(() => { const t = setTimeout(() => setWords(text.trim()), 250); return () => clearTimeout(t); }, [text]);
  useEffect(() => {
    const q = new URLSearchParams(); if (year) q.set("year", year); if (words) q.set("q", words);
    const here = `#/events${q.size ? `?${q}` : ""}`;
    history.replaceState(null, "", here); sessionStorage.setItem("events-list", here); setShown(PAGE);
  }, [year, words]);
  const params = new URLSearchParams({ limit: String(shown) }); if (year) params.set("year", year); if (words) params.set("q", words);
  const { data, error } = useData<List>(`/events?${params}`, 600_000);
  return (
    <main className="wrap events-page">
      <section className="card">
        <h1>Events</h1>
        <p className="sub events-lead">Your outings: in each folder, the photos and videos taken with no more than 6 hours between them (3 or more).
          {data ? ` ${fmt(data.all)} in all.` : ""}</p>
        <div className="events-tools">
          <label className="events-search"><Search size={16} aria-hidden /><span className="visually-hidden">Find an event</span>
            <input type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder="A name, a folder or who was there" />
            {text && <button type="button" className="icon-btn" onClick={() => setText("")} aria-label="Clear"><X size={14} /></button>}</label>
        </div>
        {data && data.years.length > 1 && (
          <div className="events-years" role="group" aria-label="Year">
            <button type="button" className={`events-year${year ? "" : " on"}`} aria-pressed={!year} onClick={() => setYear("")}>All</button>
            {data.years.map((y) => (
              <button key={y.year} type="button" className={`events-year${String(y.year) === year ? " on" : ""}`} aria-pressed={String(y.year) === year}
                onClick={() => setYear(String(y.year) === year ? "" : String(y.year))}><b>{y.year}</b><span>{fmt(y.count)}</span></button>))}
          </div>
        )}
      </section>
      {error && <Problem text={error} />}
      {!data && !error && <Skeleton height={400} />}
      {data && (data.events.length === 0
        ? <div className="card empty">No event {words ? <>matches “{words}”</> : "in this year"}. <button type="button" className="link-btn" onClick={() => { setText(""); setYear(""); }}>Show them all</button></div>
        : <>
          <p className="events-count" aria-live="polite"><b>{fmt(data.total)}</b> {data.total === 1 ? "event" : "events"}{year ? ` in ${year}` : ""}{words ? ` with “${words}”` : ""}, the latest first</p>
          <ul className="events-grid">{data.events.map((e) => <EventCard key={e.id} e={e} />)}</ul>
          {data.total > data.events.length && <button type="button" className="btn events-more" onClick={() => setShown(shown + PAGE)}>Show {fmt(Math.min(PAGE, data.total - data.events.length))} more</button>}
        </>)}
    </main>
  );
}

function EventPage({ id, dark, p }: { id: string; dark: boolean; p: Palette }) {
  const { data, error } = useData<Detail>(`/events/${id}`, 600_000);
  const [open, setOpen] = useState<number | null>(null);
  const [all, setAll] = useState(false);
  const files = data ? (all ? data.files : data.files.slice(0, 120)) : [];
  const parts = data?.folder.split("/") ?? [];
  return (
    <main className="wrap events-page">
      <a className="link-btn events-back" href={sessionStorage.getItem("events-list") ?? "#/events"}>
        <ChevronLeft size={16} aria-hidden />Events</a>
      {error && <Problem text={error} />}
      {!data && !error && <Skeleton height={500} />}
      {data && <>
        <section className="card event-head">
          <h1>{data.name}</h1>
          <p className="event-facts">
            <span><CalendarRange size={15} aria-hidden />{span(data.start, data.end)}</span>
            <span><Images size={15} aria-hidden />{counts(data)}</span>
            {data.stops > 1 && <span><Route size={15} aria-hidden />{data.stops} stops, {fmt(data.km, data.km < 10 ? 1 : 0)} km</span>}
          </p>
          <p className="sub event-from">{FROM[data.name_from]}: <a href={`#/photos?folder=${encodeURIComponent(data.folder).replace(/%2F/g, "/")}&deep=false`}>
            <FolderOpen size={13} aria-hidden /> {parts.join(" › ")}</a></p>
          {data.people.length > 0 && (
            <ul className="event-people" aria-label="Who is in it">
              {data.people.map((x) => <li key={x.key}><a href={`#/people/${x.key}`} className="event-person">{x.name}{x.age ? <span className="sub">, {x.age}</span> : null}
                <span className="event-person-n" title={`In ${fmt(x.files)} of its photos and videos`}>{fmt(x.files)}</span></a></li>)}
            </ul>
          )}
        </section>
        {data.stop_list.length > 0 && (
          <section className="card" aria-labelledby="event-where">
            <h2 id="event-where">{data.stop_list.length > 1 ? "Where it went" : "Where it was"}</h2>
            <Suspense fallback={<Skeleton height={320} />}>
              <RouteMap stops={data.stop_list} dark={dark} p={p} label={`The stops of ${data.name} on the map`} onStop={(i) => setOpen(data.stop_list[i].file)} />
            </Suspense>
            <ol className="event-stops">
              {data.stop_list.map((s, i) => (
                <li key={i}><button type="button" className="event-stop" onClick={() => setOpen(s.file)}>
                  <span className="event-stop-n" aria-hidden>{i + 1}</span>
                  <span><b>{s.place || "A point on the map"}</b><span className="sub">{hm(s.start)}{s.end !== s.start ? `–${hm(s.end)}` : ""} · {s.count === 1 ? "1 photo" : `${fmt(s.count)} photos`}</span></span>
                  <MapPin size={14} aria-hidden className="event-stop-pin" /></button></li>))}
            </ol>
            {data.stop_list.reduce((n, s) => n + s.count, 0) < data.files.length && (
              <p className="sub">{fmt(data.files.length - data.stop_list.reduce((n, s) => n + s.count, 0))} of its photos and videos say nothing of where: they are not on the map.</p>)}
          </section>
        )}
        <section className="card" aria-labelledby="event-files">
          <h2 id="event-files">Its photos and videos <span className="sub">in the order they were taken</span></h2>
          <ul className="event-files">
            {files.map((f) => <li key={f}><button type="button" className="event-thumb" onClick={() => setOpen(f)} aria-label="Open it">
              <img src={`/api/v1/files/${f}/thumb.jpg`} alt="" width={120} height={120} loading="lazy" /></button></li>)}
          </ul>
          {data.files.length > files.length && <button type="button" className="btn" onClick={() => setAll(true)}>Show all {fmt(data.files.length)}</button>}
        </section>
        {open !== null && <PhotoView fileId={open} list={data.files.map((file_id) => ({ file_id }))} onClose={() => setOpen(null)} />}
      </>}
    </main>
  );
}

export function EventsPage({ hash, dark, p }: { hash: string; dark: boolean; p: Palette }) {
  const id = /^#\/events\/(e\d+)/.exec(hash)?.[1];
  return id ? <EventPage key={id} id={id} dark={dark} p={p} /> : <EventList />;
}
