import "@/styles/thisday.css";
import { CalendarHeart, ChevronRight } from "lucide-react";
import { useState } from "react";

import { PhotoView } from "@/components/LazyPhotoView";
import { fmt, useData } from "@/lib/hooks";

// ---- On this day (GET /this-day): what was taken on today's date in the years before, with who and how old ----

type Year = { year: number; ago: number; count: number; files: number[]; people: { key: string; name: string; age: string }[] };
type Answer = { month: number; day: number; years: Year[] };

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const SHOWN = 3;

function today() {
  const d = new Date();
  return { key: `${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`, words: `${d.getDate()} ${MONTHS[d.getMonth()]}` };
}

function YearRow({ y, month, day, onOpen }: { y: Year; month: number; day: number; onOpen: (id: number, list: number[]) => void }) {
  const date = `${y.year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
  const firsts = y.people.map((p) => p.name.split(" ")[0]);
  const who = y.people.map((p, i) => {
    const name = firsts.indexOf(firsts[i]) !== firsts.lastIndexOf(firsts[i]) ? p.name : firsts[i];
    return p.age ? `${name}, ${p.age}` : name;
  });
  return (
    <li className="thisday-year">
      <div className="thisday-head">
        <b>{y.ago === 1 ? "A year ago" : `${y.ago} years ago`}</b>
        <span className="sub">{y.year} · {y.count === 1 ? "1 photo or video" : `${fmt(y.count)} photos and videos`}</span>
        <a className="link-btn thisday-all" href={`#/photos?day=${date}`}>See {y.count === 1 ? "it" : y.count > y.files.length ? `all ${fmt(y.count)}` : "them"}<ChevronRight size={14} aria-hidden /></a>
      </div>
      {who.length > 0 && <p className="thisday-who">{who.join(" · ")}</p>}
      <ul className="thisday-strip" aria-label={`Taken ${y.ago === 1 ? "a year" : `${y.ago} years`} ago`}>
        {y.files.map((id) => (
          <li key={id}><button type="button" className="thisday-thumb" onClick={() => onOpen(id, y.files)} aria-label="Open it">
            <img src={`/api/v1/files/${id}/thumb.jpg`} alt="" width={96} height={96} loading="lazy" /></button></li>
        ))}
      </ul>
    </li>
  );
}

export function ThisDay() {
  const [{ key, words }] = useState(today);
  const { data } = useData<Answer>(`/this-day?day=${key}`, 3_600_000);
  const [all, setAll] = useState(false);
  const [open, setOpen] = useState<{ id: number; list: number[] } | null>(null);
  if (!data) return <section className="card thisday" aria-busy="true" style={{ minHeight: 220 }} />;
  if (!data.years.length) return null;
  const years = all ? data.years : data.years.slice(0, SHOWN);
  return (
    <section className="card thisday" aria-labelledby="thisday-title">
      <h2 id="thisday-title"><CalendarHeart size={18} aria-hidden /> On this day <span className="sub">{words} · taken in {data.years.length === 1 ? "1 earlier year" : `${data.years.length} earlier years`}</span></h2>
      <ul className="thisday-years">{years.map((y) => <YearRow key={y.year} y={y} month={data.month} day={data.day} onOpen={(id, list) => setOpen({ id, list })} />)}</ul>
      {data.years.length > SHOWN && !all && <button type="button" className="btn small" onClick={() => setAll(true)}>{fmt(data.years.length - SHOWN)} more {data.years.length - SHOWN === 1 ? "year" : "years"}</button>}
      {open && <PhotoView fileId={open.id} list={open.list.map((file_id) => ({ file_id }))} onClose={() => setOpen(null)} />}
    </section>
  );
}
