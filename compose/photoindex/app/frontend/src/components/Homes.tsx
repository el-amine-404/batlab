import "@/styles/homes.css";
/** #/my-places?tab=homes: your homes on a line of years. The years you lived at each of your own homes make the
 * home guess for the family folders of those years; two homes in the same year make none (which one was it?),
 * so those years are marked, with the way out. Each home's years are changed here, in place; the rest of it
 * (its point, its name, whose) on Your places. */
import { AlertTriangle, Check, House, MapPin, Pencil } from "lucide-react";
import { Suspense, lazy, useEffect, useMemo, useState } from "react";

import { said } from "@/components/FoundPlaces";
import type { Place } from "@/components/PlaceForm";
import { Problem, Skeleton } from "@/components/ui";
import { post, request } from "@/lib/api";
import { fmt, type Palette } from "@/lib/hooks";

const PlaceMap = lazy(() => import("@/components/PlaceMap"));

type Home = { id: number; name: string; whose: string; who: string; since: number | null; until: number | null; lat: number; lon: number; private: boolean; folders: number; files: number };
type Homes = { homes: Home[]; clashes: { from: number; to: number; homes: number[] }[]; unguessed: { folders: number; files: number }; first: number | null; last: number | null; now: number };
const WHOSE: Record<string, string> = { ours: "Yours", family: "A family member's", friend: "A friend's", other: "Someone else's" };
const span = (h: Home) => (h.since ? `${h.since}–${h.until ?? "now"}` : "No years yet");

export function HomesPage({ dark, p, onChanged }: { dark: boolean; p: Palette; onChanged: (text: string) => void }) {
  const [data, setData] = useState<Homes | null>(null);
  const [places, setPlaces] = useState<Place[]>([]);
  const [problem, setProblem] = useState<string | null>(null);
  const load = () => Promise.all([request<Homes>("/places/homes"), request<Place[]>("/saved-places?q=")])
    .then(([h, all]) => { setData(h); setPlaces(all); }, (e) => setProblem(said(e)));
  useEffect(() => { void load(); }, []);
  // Years are kept in the place's details: the others sent back as they are.
  const setYears = async (h: Home, since: number | null, until: number | null) => {
    const place = places.find((x) => x.id === h.id);
    if (!place) return;
    setProblem(null);
    try {
      const details = { ...place.details, since: since ? String(since) : "", until: until ? String(until) : "" };
      await post(`/saved-places/${h.id}/edit`, { details });
      onChanged(`${h.name}: ${since ? `${since}–${until ?? "now"}` : "no years"}.`);
      await load();
    } catch (e) { setProblem(said(e)); }
  };
  const ours = data?.homes.filter((h) => h.whose === "ours") ?? [];
  const others = data?.homes.filter((h) => h.whose !== "ours") ?? [];
  const byId = useMemo(() => new Map((data?.homes ?? []).map((h) => [h.id, h])), [data]);
  if (problem && !data) return <Problem text={problem} />;
  if (!data) return <Skeleton height={320} />;
  if (!data.homes.length) return <p className="empty">No home yet. On Your places, New place, then A home: its years make the guess for the family photos of those years.</p>;
  return (
    <div className="hm">
      {problem && <Problem text={problem} />}
      {data.clashes.map((c) => {
        const two = c.homes.map((i) => byId.get(i)).filter((h): h is Home => !!h).sort((a, b) => (a.since ?? 0) - (b.since ?? 0));
        // The one that started last: each started before it and still lived in then can end the year before.
        const late = two.reduce<Home | null>((a, h) => (!a || (h.since ?? 0) > (a.since ?? 0) ? h : a), null);
        const ends = late?.since ? two.filter((h) => h.since && h.since < late.since! && (h.until === null || h.until >= late.since!)) : [];
        const years = c.from === c.to ? `${c.from}` : `${c.from} to ${c.to}`;
        return (
          <div key={`${c.from}-${c.homes.join(",")}`} className="hm-clash" role="alert">
            <AlertTriangle size={18} aria-hidden />
            <div>
              <b>{years}: {two.map((h) => h.name).join(" and ")}, both</b>
              <span className="sub">The family photos of {c.from === c.to ? "that year" : "those years"} get no home guess: which one was it? End the first one earlier, or start the other later.
                A year you moved in stays shared (set those folders by hand).</span>
              {ends.length > 0 && late && (
                <span className="hm-clash-do">
                  {ends.map((h) => <button key={h.id} type="button" className="btn small" onClick={() => void setYears(h, h.since, late.since! - 1)}>End {h.name} in {late.since! - 1}</button>)}
                </span>
              )}
            </div>
          </div>
        );
      })}
      {data.unguessed.folders > 0 && (
        <p className="sub hm-left">{fmt(data.unguessed.folders)} family {data.unguessed.folders === 1 ? "folder" : "folders"} ({fmt(data.unguessed.files)} files) of years you had a home get no home guess:
          {data.clashes.length ? " two homes in one of their years, or" : ""} photos of years no home covers all of.</p>
      )}
      <section aria-labelledby="hm-ours">
        <h2 id="hm-ours" className="hm-head">Your homes<span className="sub">the years make the guess for family folders of those years</span></h2>
        <Timeline homes={ours} first={data.first ?? data.now} last={data.last ?? data.now} now={data.now} clashes={data.clashes} onYears={setYears} />
      </section>
      {others.length > 0 && (
        <section aria-labelledby="hm-others">
          <h2 id="hm-others" className="hm-head">Homes of family and friends<span className="sub">not guessed for folders: photos there are set by hand</span></h2>
          <Timeline homes={others} first={data.first ?? data.now} last={data.last ?? data.now} now={data.now} clashes={[]} onYears={setYears} />
        </section>
      )}
      <Suspense fallback={<Skeleton height={360} />}>
        <PlaceMap dark={dark} p={p} height={360} fit={data.homes.map((h) => ({ lat: h.lat, lon: h.lon }))} label="Map of your homes and your photos" />
      </Suspense>
    </div>
  );
}

/** The homes as bars on a line of years, each with its years to change in place. */
function Timeline({ homes, first, last, now, clashes, onYears }: {
  homes: Home[]; first: number; last: number; now: number; clashes: Homes["clashes"]; onYears: (h: Home, since: number | null, until: number | null) => Promise<void>;
}) {
  const lo = Math.min(first, now - 1), hi = Math.max(last, now) + 1;
  const at = (y: number) => `${((y - lo) / (hi - lo)) * 100}%`;
  const ticks = useMemo(() => {
    const step = hi - lo > 30 ? 10 : hi - lo > 12 ? 5 : hi - lo > 6 ? 2 : 1;
    const out: number[] = [];
    for (let y = Math.ceil(lo / step) * step; y < hi; y += step) out.push(y);
    return out;
  }, [lo, hi]);
  return (
    <ol className="hm-line">
      <li className="hm-axis" aria-hidden>
        <span />
        <span className="hm-track">{ticks.map((y) => <span key={y} className="hm-tick" style={{ left: at(y) }}>{y}</span>)}</span>
      </li>
      {homes.map((h) => <HomeRow key={h.id} h={h} at={at} now={now} clashes={clashes} onYears={onYears} />)}
    </ol>
  );
}

function HomeRow({ h, at, now, clashes, onYears }: {
  h: Home; at: (y: number) => string; now: number; clashes: Homes["clashes"]; onYears: (h: Home, since: number | null, until: number | null) => Promise<void>;
}) {
  const [since, setSince] = useState(h.since ? String(h.since) : "");
  const [until, setUntil] = useState(h.until ? String(h.until) : "");
  const [busy, setBusy] = useState(false);
  useEffect(() => { setSince(h.since ? String(h.since) : ""); setUntil(h.until ? String(h.until) : ""); }, [h.since, h.until]);
  const year = (t: string) => (/^\d{4}$/.test(t.trim()) ? Number(t.trim()) : null);
  const bad = (since.trim() && !year(since)) || (until.trim() && !year(until)) || (year(since) && year(until) && year(until)! < year(since)!) || (until.trim() && !since.trim());
  const changed = (year(since) ?? null) !== h.since || (year(until) ?? null) !== h.until;
  const keep = async () => {
    if (bad || !changed) return;
    setBusy(true);
    await onYears(h, year(since), year(until));
    setBusy(false);
  };
  const end = h.until ?? now;
  const mine = clashes.filter((c) => c.homes.includes(h.id));
  return (
    <li className={`hm-row${h.since ? "" : " bare"}`}>
      <div className="hm-about">
        <a className="hm-name" href={`#/my-places?place=${h.id}`} title="Open it on Your places: its point, its name, whose it is">
          <House size={15} aria-hidden /><b>{h.name}</b><Pencil size={13} aria-hidden className="hm-pen" /></a>
        <span className="sub">{WHOSE[h.whose] ?? "Someone's"}{h.who ? ` · ${h.who}` : ""} · {span(h)}
          {h.whose === "ours" && h.since ? ` · guess of ${fmt(h.folders)} ${h.folders === 1 ? "folder" : "folders"}${h.files ? ` (${fmt(h.files)} files)` : ""}` : ""}</span>
        <form className="hm-years" onSubmit={(e) => { e.preventDefault(); void keep(); }}>
          <label>From<input value={since} onChange={(e) => setSince(e.target.value)} onBlur={() => void keep()} inputMode="numeric" maxLength={4} placeholder="Year" aria-invalid={!!bad} /></label>
          <label>Until<input value={until} onChange={(e) => setUntil(e.target.value)} onBlur={() => void keep()} inputMode="numeric" maxLength={4} placeholder="now" aria-invalid={!!bad} /></label>
          {busy ? <span className="sub">Keeping…</span> : changed && !bad ? <button type="submit" className="btn small"><Check size={14} aria-hidden />Keep</button> : null}
          {bad && <span className="sub warn">{until.trim() && !since.trim() ? "A From year first" : "Years as 2019, Until after From"}</span>}
        </form>
      </div>
      <div className="hm-track" aria-hidden>
        {mine.map((c) => <span key={c.from} className="hm-clash-band" style={{ left: at(c.from), width: `calc(${at(c.to + 1)} - ${at(c.from)})` }} />)}
        {h.since ? <span className={`hm-bar${h.until ? "" : " open"}`} style={{ left: at(h.since), width: `calc(${at(end + 1)} - ${at(h.since)})` }}>
          <span className="hm-bar-text">{span(h)}</span></span>
          : <span className="hm-none"><MapPin size={13} aria-hidden /> Give it its years to use it for guesses</span>}
      </div>
    </li>
  );
}
