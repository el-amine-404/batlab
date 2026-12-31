import "@/styles/whoisthis.css";
import "@/styles/orgs.css";
/** Organizations (circles: a school or class, a workplace, a club, a neighbourhood) and links to someone on the
 * web. A person's page has their circles (now first), who was there at the same time, and their links; the
 * Organizations page finds who was at a place in a period; admins rename, merge and delete. */
import { Building2, Check, MapPin, ExternalLink, Globe, GraduationCap, Home, Link2, Merge, Pencil, Plus, Search, Trash2, Users, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { siFacebook, siGithub, siInstagram, siPinterest, siSnapchat, siTelegram, siThreads, siTiktok, siWhatsapp, siX, siYoutube } from "simple-icons";

import type { Kinds } from "@/components/About";
import { Crumbs } from "@/components/Crumbs";
import { Tip } from "@/components/Tip";
import { LastNote, type Done, type Last } from "@/components/History";
import { Problem, Skeleton } from "@/components/ui";
import { ApiError, post, request } from "@/lib/api";
import { fmt, useData } from "@/lib/hooks";

export type Membership = { circle: number; name: string; kind: string; place: string; wikidata: string; parent: number | null;
  parent_name: string; role: string; since: string; until: string; now: boolean; short_name?: string; logo?: string };
export type Together = { circle: string; circle_id: number; role: string; since: string; until: string;
  with: { key: string; name: string; role: string; since: string; until: string; part: string }[] };
export type LinkRow = { url: string; kind: string; handle: string; label: string; site: string };
type Card = { id: number; name: string; kind: string; place: string; wikidata: string; parent: number | null; parent_name: string; people: number; parts?: number;
  short_name: string; aka: string[]; about: string; website: string; logo: string; address?: string; official?: string };
type Known = { qid: string; name: string; about: string; match: string };
/** What Wikidata says of one organization. */
type Org = { qid: string; name: string; names: string[]; short_names: string[]; aka: string[]; about: string; website: string; logo: string | null;
  city: string; city_is: "headquarters" | "in"; country: string; founded: string; url: string; wikidata_url: string };
/** What a circle keeps of it. */
type Described = { wikidata: string; short_name: string; aka: string[]; about: string; website: string; logo: string; address?: string; official?: string };
const NOTHING: Described = { wikidata: "", short_name: "", aka: [], about: "", website: "", logo: "", address: "", official: "" };
/** A school of Morocco's official lists (the Ministry of Education's): schools.card. */
type Official = { key: string; name: string; official_name: string; name_ar: string; address: string; address_ar: string; commune: string;
  province: string; region: string; level: string; level_label: string; source: string; short_name?: string; parent?: string };
/** Where they may have studied or worked, from their photos (orghints.py). */
type Hints = { named: { name: string; city: string; photos: number }[]; map: { name: string; kind: string; circle: string; town: string; days: number }[];
  towns: { name: string; days: number }[]; photos: number; with_place: number };
type NewPick = { name: string; kind: string; place: string; official?: Official };
const PRIVATE_TEXT = "Private schools of higher education (HEM, EMSI, Sup de Co…) and schools abroad are in no open list: "
  + "the Ministry of Higher Education only publishes the public universities. Add it as new: Wikidata may know it, in the next step.";
const OFFICIAL_TEXT = "Morocco's Ministry of Education publishes the list of every school (private, and public primary, middle and high schools) with "
  + "its name and address in French and Arabic; the Ministry of Higher Education, the public universities and their faculties and schools (ENSA, FST, ENCG…). "
  + "Both on data.gov.ma, open licence (ODbL). photoindex keeps a copy on lab2 and fetches them again each month, so a search here asks no other server.";
type Member = { key: string; name: string; role: string; since: string; until: string; now: boolean; part: string; part_id: number | null };
type Circle = Card & { path: { id: number; name: string; short_name: string }[]; parts: { id: number; name: string; people: number; parent: number | null }[];
  people: Member[]; alike: Card[] };
type Found = { key: string; name: string; role: string; since: string; until: string; now: boolean; circle: string; circle_id: number; dates_known: boolean };

const said = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong.");
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const DATE = /^((19|20)\d\d(-(0[1-9]|1[0-2]))?)?$/;
/** 2008-09 → Sep 2008. */
export const day = (d: string) => (d.length === 7 ? `${MONTHS[Number(d.slice(5)) - 1]} ${d.slice(0, 4)}` : d);
export const years = (m: { since: string; until: string }) =>
  m.since && m.until ? `${day(m.since)} – ${day(m.until)}` : m.since ? `since ${day(m.since)}` : m.until ? `until ${day(m.until)}` : "";
const KIND_ICON: Record<string, typeof Building2> = { school: GraduationCap, work: Building2, club: Users, home: Home, other: Users };

/** Its short name first when it has one (NASA), the full name in the hover. */
const brief = (c: { name: string; short_name?: string }) => c.short_name || c.name;

export const WIKIDATA_TEXT = "Wikidata is the free database behind Wikipedia, kept by volunteers. Each known organization, place or person has one id there (NASA is Q23548), with its official names, abbreviations, logo and website. Linking it here keeps one entry per organization (NASA and its full name are the same one) and fills those in for you. Only the name you type is sent, to search it.";

/** An (i) that explains Wikidata, on hover or focus. */
export function WikidataInfo() {
  return <Tip text={WIKIDATA_TEXT} label="Wikidata" />;
}

/** Searches Wikidata for an organization (abbreviations too: NASA) and gives what it says of the one picked. */
function WikidataPick({ initial, onPick, onCancel }: { initial: string; onPick: (o: Org) => void; onCancel: () => void }) {
  const [text, setText] = useState(initial);
  const [found, setFound] = useState<Known[] | null | "asking">(null);
  const [getting, setGetting] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const ask = async () => {
    if (!text.trim()) return;
    setFound("asking"); setProblem(null);
    try { setFound(await request<Known[]>(`/circles/known?q=${encodeURIComponent(text.trim())}`)); }
    catch (e) { setProblem(said(e)); setFound(null); }
  };
  useEffect(() => { if (initial.trim()) ask(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const take = async (k: Known) => {
    setGetting(k.qid); setProblem(null);
    try { onPick(await request<Org>(`/circles/known/${k.qid}`)); }
    catch (e) { setProblem(said(e)); } finally { setGetting(null); }
  };
  return (
    <div className="wd-pick" onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onCancel(); } }}>
      <div className="where-search">
        <label className="tree-search-box"><Search size={15} aria-hidden />
          <input value={text} onChange={(e) => setText(e.target.value)} maxLength={120} placeholder="Its name or abbreviation: NASA, Acme…" autoComplete="off"
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); ask(); } }} /></label>
        <button type="button" className="btn small" onClick={ask} disabled={found === "asking" || !text.trim()}><Search size={14} aria-hidden />{found === "asking" ? "Searching…" : "Search Wikidata"}</button>
        <WikidataInfo />
        <button type="button" className="btn small ghost" onClick={onCancel}>Cancel</button>
      </div>
      {found === "asking" && <ul className="known-list" aria-busy="true">{[0, 1, 2].map((i) => <li key={i} className="known small"><span className="text-wait" style={{ width: 260, height: 14 }} /></li>)}</ul>}
      {Array.isArray(found) && (
        <ul className="known-list">
          {found.length === 0 && <li className="name-list-head">Nothing on Wikidata by that name. Check the spelling (an abbreviation must be exact), try the full name, or leave it: a small one needs no Wikidata.</li>}
          {found.map((k) => (
            <li key={k.qid} className="known small">
              <span className="known-text"><b>{k.name}</b><span className="sub">{[k.about, k.match && `also called ${k.match}`].filter(Boolean).join(" · ")}</span></span>
              <span className="about-do">
                <a className="btn small ghost" href={`https://www.wikidata.org/wiki/${k.qid}`} target="_blank" rel="noopener noreferrer" title="Its Wikidata page (a new tab)">{k.qid}</a>
                <button type="button" className="btn small primary" onClick={() => take(k)} disabled={getting !== null}>{getting === k.qid ? "Getting it…" : "This one"}</button>
              </span>
            </li>
          ))}
        </ul>
      )}
      {problem && <Problem text={problem} />}
    </div>
  );
}

/** What Wikidata said, to check before saving: the name to use (of its names), the short name, the logo. */
function Described({ org, name, setName, short, setShort, place, setPlace }: {
  org: Org; name: string; setName: (n: string) => void; short: string; setShort: (n: string) => void; place: string; setPlace: (p: string) => void;
}) {
  return (
    <div className="wd-found">
      {org.logo && <img src={org.logo} alt="" className="org-logo" width={64} height={64} />}
      <div className="wd-found-text">
        <p><b>{org.name}</b> <span className="sub">{[org.about, org.founded && `since ${org.founded}`, [org.city, org.country].filter(Boolean).join(", ")].filter(Boolean).join(" · ")}</span></p>
        {org.names.length > 1 && (
          <label className="sub">Name to use <select value={name} onChange={(e) => setName(e.target.value)}>
            {[...new Set([name, ...org.names])].map((n) => <option key={n} value={n}>{n}</option>)}</select></label>
        )}
        <label className="sub">Short name <input value={short} onChange={(e) => setShort(e.target.value)} maxLength={30} placeholder="NASA" list={`short-${org.qid}`} />
          <datalist id={`short-${org.qid}`}>{org.short_names.map((n) => <option key={n} value={n} />)}</datalist></label>
        {org.city && org.city_is === "in" && <p className="note">Wikidata only says it is in {[org.city, org.country].filter(Boolean).join(", ")}: check it is this one (its page is linked above) before linking it.</p>}
        {org.city && org.city_is === "headquarters" && place !== org.city && <p className="note">Its headquarters are in {org.city}. The town here is where they were{place ? ` (${place})` : ""}: <button type="button" className="btn small ghost" onClick={() => setPlace(org.city)}>Use {org.city}</button></p>}
      </div>
    </div>
  );
}

/** Its other names, without its name and short name, and without those that differ only by capitals or accents. */
const flat = (n: string) => n.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
const others = (c: { name: string; short_name: string; aka: string[] }) => {
  const seen = new Set([flat(c.name), flat(c.short_name)]);
  return c.aka.filter((a) => { const f = flat(a); if (!f || seen.has(f)) return false; seen.add(f); return true; });
};

const describe = (o: Org, short: string): Described => ({ wikidata: o.qid, short_name: short, aka: o.aka, about: o.about, website: o.website, logo: o.logo ?? "" });

function useKinds() {
  return useData<Kinds>("/people-kinds", 3_600_000).data;
}

// ---- links ---------------------------------------------------------------------------------------------------

const LOGOS: Record<string, { path: string; hex: string }> = {
  instagram: siInstagram, facebook: siFacebook, x: siX, tiktok: siTiktok, youtube: siYoutube, github: siGithub,
  whatsapp: siWhatsapp, telegram: siTelegram, snapchat: siSnapchat, threads: siThreads, pinterest: siPinterest,
};

/** A site's mark: its logo (Simple Icons, CC0), "in" for LinkedIn (which asks for its logo not to be in such
 * sets), a globe for a website. Drawn here: nothing is fetched from the site. */
export function SiteIcon({ kind, size = 18 }: { kind: string; size?: number }) {
  const logo = LOGOS[kind];
  if (logo) return <svg className="site-icon" width={size} height={size} viewBox="0 0 24 24" role="img" aria-hidden><path d={logo.path} fill="currentColor" /></svg>;
  if (kind === "linkedin") return <span className="site-icon site-in" style={{ width: size, height: size, fontSize: size * 0.62 }} aria-hidden>in</span>;
  return <Globe className="site-icon" size={size} aria-hidden />;
}

type Checked = { ok: boolean; url?: string; kind?: string; site?: string; handle?: string; problem: string };

/** Someone's links: paste an address, see at once what it is (the site and the name in it, worked out here:
 * the site is not asked), and Add keeps it. Taking one away is kept at once too; History can undo both. */
export function LinksPanel({ id, name, links, busy, act }: {
  id: string; name: string; links: LinkRow[]; busy: boolean; act: (work: () => Promise<Done | null>) => void;
}) {
  const [adding, setAdding] = useState(false);
  const [url, setUrl] = useState("");
  const [label, setLabel] = useState("");
  const [naming, setNaming] = useState(false);
  const [checked, setChecked] = useState<Checked | null>(null);
  const typed = url.trim();
  useEffect(() => {
    if (!typed) { setChecked(null); return; }
    const t = setTimeout(() => request<Checked>(`/links/check?url=${encodeURIComponent(typed)}`).then(setChecked, () => setChecked(null)), 200);
    return () => clearTimeout(t);
  }, [typed]);
  const close = () => { setAdding(false); setUrl(""); setLabel(""); setNaming(false); setChecked(null); };
  useEffect(close, [id]);
  const current = links.map((l) => ({ url: l.url, label: l.label }));
  const twice = !!checked?.url && links.some((l) => l.url === checked.url);
  const ready = !!checked?.ok && checked.url !== undefined && checked.url !== "" && !twice && !busy;
  const keep = (list: { url: string; label: string }[]) => act(() => request<Done>(`/people/${id}/links`, { method: "PUT", body: JSON.stringify({ links: list }) }));
  const add = () => { if (ready) { keep([...current, { url: checked!.url!, label: label.trim() }]); close(); } };
  const first = name ? name.split(" ")[0] : "them";
  return (
    <section className="about" aria-labelledby="links-h">
      <div className="about-head">
        <b id="links-h"><Link2 size={16} aria-hidden /> {first} on the web</b>
        {!adding && <button type="button" className="btn small" onClick={() => setAdding(true)} disabled={busy} title="Instagram, Facebook, LinkedIn, their own site…"><Plus size={16} aria-hidden />A link</button>}
      </div>
      {links.length === 0 && !adding && <p className="note">No links yet: Instagram, Facebook, LinkedIn, their own site. Only the address is kept; nothing is asked of those sites until a link is clicked.</p>}
      {links.length > 0 && (
        <ul className="link-list">
          {links.map((l) => (
            <li key={l.url}>
              <a href={l.url} target="_blank" rel="noopener noreferrer nofollow" className={`site-link site-${l.kind}`}
                title={`${l.url}\nOpens in a new tab: that site then sees the visit.`}>
                <SiteIcon kind={l.kind} size={16} /><span><b>{l.label || l.site}</b>{l.handle ? <span className="sub"> {l.handle}</span> : null}</span>
                <ExternalLink size={14} aria-hidden />
              </a>
              <button type="button" className="icon-btn" title={`Take away ${l.label || l.site} (History can undo it)`} aria-label={`Take away ${l.label || l.site}`}
                onClick={() => keep(current.filter((x) => x.url !== l.url))} disabled={busy}><X size={14} /></button>
            </li>
          ))}
        </ul>
      )}
      {adding && (
        <form className="link-add" onSubmit={(e) => { e.preventDefault(); add(); }} onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } }}>
          <label className="link-add-label" htmlFor={`link-url-${id}`}>Address of their page</label>
          <div className="link-add-row">
            <span className="tree-search-box link-add-box"><SiteIcon kind={checked?.kind ?? "website"} size={16} />
              <input id={`link-url-${id}`} autoFocus value={url} onChange={(e) => setUrl(e.target.value)} maxLength={500} placeholder="https://…"
                autoComplete="off" inputMode="url" aria-describedby={`link-said-${id}`} aria-invalid={!!typed && checked?.ok === false} /></span>
            <button className="btn primary" disabled={!ready} title={ready ? `Keep this link for ${first}` : "Paste an address first"}><Plus size={16} aria-hidden />Add</button>
            <button type="button" className="btn ghost" onClick={close}>Cancel</button>
          </div>
          <p id={`link-said-${id}`} className={`link-said${checked && (!checked.ok || checked.problem || twice) ? " warn" : ""}`} aria-live="polite">
            {!typed ? "Copy it from the address bar of their profile or site, then paste it here."
              : !checked ? "Looking…"
              : !checked.ok ? checked.problem
              : twice ? `${first} has this link already.`
              : <>{checked.problem ? <>{checked.problem} </> : <><Check size={14} aria-hidden /> </>}<span><b>{checked.site}</b>{checked.handle ? `, ${checked.handle}` : ""}</span>
                {" "}<a href={checked.url} target="_blank" rel="noopener noreferrer nofollow" title="Opens it in a new tab, to see it is their page (that site then sees the visit)">see it <ExternalLink size={12} aria-hidden /></a></>}
          </p>
          {naming
            ? <label className="link-add-label">A name for it <input value={label} onChange={(e) => setLabel(e.target.value)} maxLength={80} placeholder="Her shop, His band…" /></label>
            : <button type="button" className="link-btn" onClick={() => setNaming(true)}>Give it a name (optional), for a shop or a second account</button>}
        </form>
      )}
    </section>
  );
}

// ---- a person's circles ----------------------------------------------------------------------------------------

type NewCircle = { name: string; kind: string; place: string; wikidata?: string; parent?: number; parent_name?: string } & Partial<Omit<Described, "wikidata">>;
type Wanted = { circle?: number; new?: NewCircle; role: string; since: string; until: string; name: string; kind: string; place: string; parent_name: string; short_name?: string };

/** Where someone is known from: one line per circle and role, with the dates (a year or a month): a classmate
 * (2008–2011), then a coworker (since 2016), is two lines. Now (a start, no end) comes first. */
export function CirclesPanel({ id, name, circles, together, busy, act }: {
  id: string; name: string; circles: Membership[]; together: Together[]; busy: boolean; act: (work: () => Promise<Done | null>) => void;
}) {
  const kinds = useKinds();
  const [adding, setAdding] = useState(false);
  useEffect(() => setAdding(false), [id]);
  const list: Wanted[] = circles.map((m) => ({ circle: m.circle, role: m.role, since: m.since, until: m.until, name: m.name,
    kind: m.kind, place: m.place, parent_name: m.parent_name, short_name: m.short_name }));
  const role = (r: string) => kinds?.roles.find((x) => x.id === r)?.label ?? r;
  const kindLabel = (k: string) => kinds?.circle_kinds.find((x) => x.id === k)?.label ?? k;
  // Each add or take away is kept at once (History can undo it): no second Save to forget.
  const keep = (next: Wanted[]) => act(() => request<Done>(`/people/${id}/circles`, { method: "PUT", body: JSON.stringify({
    circles: next.map((w) => ({ circle: w.circle, new: w.circle ? undefined : w.new, role: w.role, since: w.since, until: w.until })) }) }));
  const first = name ? name.split(" ")[0] : "them";
  const now = circles.filter((m) => m.now);
  const whole = (w: { name: string; parent_name: string; short_name?: string }) => (w.parent_name ? `${brief(w)}, ${w.parent_name}` : brief(w));
  return (
    <section className="about circles" aria-labelledby="circles-h">
      <div className="about-head">
        <b id="circles-h"><Users size={16} aria-hidden /> Where {first} {name ? "is" : "are"} known from</b>
        {!adding && <button type="button" className="btn small" onClick={() => setAdding(true)} disabled={busy}><Plus size={16} aria-hidden />A school, work, club or neighbourhood</button>}
      </div>
      {now.length > 0 && (
        <p className="circle-now"><span className="sub">Now:</span> {now.map((m, i) => (
          <span key={`${m.circle}-${m.role}`}>{i > 0 && " · "}{role(m.role).toLowerCase()} at <a href={`#/circles/${m.circle}`}>{whole(m)}</a></span>))}</p>
      )}
      {list.length === 0 && !adding && <p className="note">Nowhere said yet. A class, a workplace, a club or a building where you lived: one each, with the role and the dates, so a classmate who became a coworker is both.</p>}
      {list.length > 0 && (
        <ul className="circle-list">
          {list.map((w, i) => {
            const Icon = KIND_ICON[w.kind] ?? Users;
            return (
              <li key={`${w.circle ?? w.name}-${w.role}-${i}`}>
                <span className="circle-role">{role(w.role)}</span>
                <Icon size={16} aria-hidden className="sub" />
                <span><b title={w.short_name ? w.name : undefined}>{whole(w)}</b>{w.place ? `, ${w.place}` : ""} <span className="sub">{w.short_name ? `${w.name} · ` : ""}{[kindLabel(w.kind), years(w)].filter(Boolean).join(" · ")}</span></span>
                {w.circle && <a className="sub" href={`#/circles/${w.circle}`} title="Everyone in it">who else</a>}
                <button type="button" className="icon-btn" aria-label={`Not in ${w.name} as ${role(w.role).toLowerCase()}`} title={`Not in ${w.name} as ${role(w.role).toLowerCase()} (History can undo it)`} onClick={() => keep(list.filter((_, j) => j !== i))} disabled={busy}><X size={14} /></button>
              </li>
            );
          })}
        </ul>
      )}
      {adding && kinds && <CircleAdd kinds={kinds} person={id} onAdd={(w) => { keep([...list, w]); setAdding(false); }} onCancel={() => setAdding(false)} />}
      {together.length > 0 && (
        <div className="together">
          <b className="sub">There at the same time</b>
          {together.map((t) => (
            <p key={`${t.circle_id}-${t.role}-${t.since}`}>
              <a href={`#/circles/${t.circle_id}`}>{t.circle}</a> <span className="sub">({years(t)})</span>:{" "}
              {t.with.map((o, i) => <span key={o.key}>{i > 0 && ", "}<a href={`#/people/${o.key}`}>{o.name}</a>
                <span className="sub"> {role(o.role).toLowerCase()}{o.part ? `, ${o.part}` : ""}, {years(o)}</span></span>)}
            </p>
          ))}
        </div>
      )}
    </section>
  );
}

/** One circle to pick: those there first (by name, town, what they are part of); a new one last, with names
 * alike shown before it is made, and its Wikidata id when it is a known organization. */
function CirclePick({ kinds, onPick, placeholder, exclude = [] }: {
  kinds: Kinds; onPick: (c: Card | { new: string }) => void; placeholder: string; exclude?: number[];
}) {
  const [text, setText] = useState("");
  const [found, setFound] = useState<Card[] | null>(null);
  useEffect(() => {
    const t = setTimeout(() => request<Card[]>(`/circles?q=${encodeURIComponent(text.trim())}&limit=8`).then(setFound, () => setFound([])), 180);
    return () => clearTimeout(t);
  }, [text]);
  const typed = text.trim().replace(/\s+/g, " ");
  const shown = (found ?? []).filter((c) => !exclude.includes(c.id));
  return (
    <>
      <label className="tree-search-box"><Search size={15} aria-hidden />
        <input autoFocus value={text} onChange={(e) => setText(e.target.value)} maxLength={120} autoComplete="off" placeholder={placeholder} /></label>
      <ul className="name-list in-pop" role="listbox" aria-busy={found === null}>
        {shown.map((c) => {
          const Icon = KIND_ICON[c.kind] ?? Users;
          return (
            <li key={c.id} role="option" aria-selected={false}>
              <button type="button" onClick={() => onPick(c)}>
                <Icon size={16} aria-hidden /><span><b>{c.name}</b>{c.short_name ? ` (${c.short_name})` : ""}{c.parent_name ? `, ${c.parent_name}` : ""} <span className="sub">{[c.place, kinds.circle_kinds.find((k) => k.id === c.kind)?.label,
                  `${c.people} ${c.people === 1 ? "person" : "people"}`].filter(Boolean).join(" · ")}</span></span>
              </button>
            </li>
          );
        })}
        {typed && !shown.some((c) => c.name.toLowerCase() === typed.toLowerCase()) &&
          <li><button type="button" onClick={() => onPick({ new: typed })}><Plus size={14} aria-hidden /><span><b>New: “{typed}”</b></span></button></li>}
        {!typed && found !== null && shown.length === 0 && <li className="name-list-head">None yet: type the name of the first.</li>}
      </ul>
    </>
  );
}

/** The first step of adding an organization: one search over everything known of it. As the name is typed (a
 * town at its end is understood: "EMSI casablanca" is EMSI, in Casablanca), it shows the ones already here, the Ministries'
 * lists (schools, public universities), the schools and workplaces where their photos were taken on many days,
 * and a new one with the name and town worked out. Typed nothing yet: what their photos suggest. */
function OrgFinder({ kinds, person, onPick, onNew }: {
  kinds: Kinds; person?: string; onPick: (c: Card) => void; onNew: (n: NewPick) => void;
}) {
  const [text, setText] = useState("");
  const [here, setHere] = useState<Card[] | null>(null);
  const [split, setSplit] = useState<{ name: string; place: string }>({ name: "", place: "" });
  const [town, setTown] = useState<string | null>(null);  // picked from their photos' towns; else the typed one
  const [lists, setLists] = useState<Official[] | null>(null);
  const [hints, setHints] = useState<Hints | null>(null);
  useEffect(() => {
    if (!person) return;
    request<Hints>(`/people/${person}/org-hints`).then(setHints, () => setHints(null));
  }, [person]);
  const typed = text.trim().replace(/\s+/g, " ");
  useEffect(() => {
    const t = setTimeout(() => {
      request<Card[]>(`/circles?q=${encodeURIComponent(typed)}&limit=6`).then(setHere, () => setHere([]));
      if (typed.length < 2) { setSplit({ name: typed, place: "" }); setLists(null); return; }
      request<{ name: string; place: string }>(`/circles/split?q=${encodeURIComponent(typed)}`).then(setSplit, () => setSplit({ name: typed, place: "" }));
    }, 200);
    return () => clearTimeout(t);
  }, [typed]);
  const name = split.name || typed;
  const place = town ?? split.place;
  useEffect(() => {
    if (name.length < 2) { setLists(null); return; }
    const t = setTimeout(() => request<Official[]>(`/circles/official?q=${encodeURIComponent(name)}&place=${encodeURIComponent(place)}`)
      .then(setLists, () => setLists([])), 120);
    return () => clearTimeout(t);
  }, [name, place]);
  const words = name.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").split(" ").filter(Boolean);
  const fits = (n: string) => { const w = n.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, ""); return words.every((x) => w.includes(x)); };
  const fromPhotos = [
    ...(hints?.named ?? []).map((h) => ({ name: h.name, kind: "school", town: h.city, what: "named in their photos", n: `${h.photos} photos` })),
    ...(hints?.map ?? []).map((h) => ({ name: h.name, kind: h.circle, town: h.town, what: h.kind, n: `${h.days} days` })),
  ].filter((h) => !words.length || fits(h.name)).slice(0, typed ? 5 : 8);
  const shownHere = (here ?? []).slice(0, typed ? 6 : 4);
  const kindLabel = (k: string) => kinds.circle_kinds.find((x) => x.id === k)?.label ?? k;
  const asked = typed.length >= 2;
  return (
    <div className="org-finder">
      <label className="tree-search-box"><Search size={15} aria-hidden />
        <input autoFocus value={text} onChange={(e) => setText(e.target.value)} maxLength={120} autoComplete="off" enterKeyHint="search"
          placeholder="Its name, and the town if you like: EMSI casablanca, Lycée Ibn Sina…" aria-label="The organization's name" /></label>
      {(place || (hints?.towns.length ?? 0) > 0) && (
        <div className="org-towns">
          <span className="sub">Town:</span>
          {place && <span className="tree-chip on">{place}<button type="button" className="icon-btn" aria-label="Any town"
            onClick={() => { setTown(""); }}><X size={12} /></button></span>}
          {(hints?.towns ?? []).filter((t) => t.name !== place).slice(0, 5).map((t) => (
            <button key={t.name} type="button" className="chip-btn" onClick={() => setTown(t.name)} title={`Their photos were taken in ${t.name} on ${t.days} days`}>
              {t.name} <span className="sub">{t.days} d</span></button>
          ))}
          {hints && hints.towns.length > 0 && <Tip text="The towns their photos were taken in, most days first: pick one to look there first, and to fill in the town of a new one." label="Town" size={13} />}
        </div>
      )}
      <div className="org-results" role="listbox" aria-label="Organizations found" aria-busy={here === null}>
        {shownHere.length > 0 && <OrgGroup title={typed ? "Already here" : "Already here, most people first"}>
          {shownHere.map((c) => {
            const Icon = KIND_ICON[c.kind] ?? Users;
            return <OrgRow key={`c${c.id}`} icon={<Icon size={16} aria-hidden />} onClick={() => onPick(c)}
              title={<>{c.name}{c.short_name ? ` (${c.short_name})` : ""}{c.parent_name ? `, ${c.parent_name}` : ""}</>}
              sub={[c.place, kindLabel(c.kind), `${c.people} ${c.people === 1 ? "person" : "people"}`].filter(Boolean).join(" · ")} />;
          })}
        </OrgGroup>}
        {asked && lists && lists.length > 0 && <OrgGroup title="In the Ministries' lists" tip={OFFICIAL_TEXT}>
          {lists.slice(0, 6).map((o) => <OrgRow key={o.key} icon={<GraduationCap size={16} aria-hidden />} onClick={() => onNew({ name: o.name, kind: "school", place: o.commune, official: o })}
            title={<>{o.name}{o.short_name ? ` (${o.short_name})` : ""}{o.parent ? <span className="sub">, {o.parent}</span> : null}</>}
            sub={[o.level_label, o.commune, o.address].filter(Boolean).join(" · ")} extra={o.name_ar ? <bdi className="sub" dir="rtl" lang="ar">{o.name_ar}</bdi> : null} />)}
        </OrgGroup>}
        {fromPhotos.length > 0 && <OrgGroup title={typed ? "Where their photos were taken" : "Maybe: where their photos were taken on many days"}
          tip="Schools and workplaces of the map within 150 m of where their photos were taken (on two days or more), and the places named in their photos. Only a suggestion: pick it if it is right.">
          {fromPhotos.map((h) => { const Icon = KIND_ICON[h.kind] ?? Building2;
            return <OrgRow key={`h${h.name}${h.town}`} icon={<Icon size={16} aria-hidden />} onClick={() => onNew({ name: h.name, kind: h.kind, place: h.town })}
              title={<>{h.name}</>} sub={[h.what, h.town, h.n].filter(Boolean).join(" · ")} />; })}
        </OrgGroup>}
        {typed && !shownHere.some((c) => c.name.toLowerCase() === name.toLowerCase()) && (
          <OrgGroup title="Not found?">
            <OrgRow icon={<Plus size={16} aria-hidden />} onClick={() => onNew({ name, kind: "school", place })}
              title={<>New: “{name}”{place ? ` in ${place}` : ""}</>} sub="Its kind, its town, and Wikidata in the next step" />
          </OrgGroup>
        )}
        {asked && lists && lists.length === 0 && <p className="note org-none"><b>Not in the Ministries' lists.</b> {PRIVATE_TEXT}</p>}
        {!typed && here !== null && !shownHere.length && !fromPhotos.length && <p className="note">Type its name: the ones already here, the Ministries' lists and the map are searched.</p>}
      </div>
    </div>
  );
}

function OrgGroup({ title, tip, children }: { title: string; tip?: string; children: React.ReactNode }) {
  return (
    <div className="org-group" role="group" aria-label={title}>
      <span className="org-group-title">{title}{tip && <Tip text={tip} label={title} size={13} />}</span>
      {children}
    </div>
  );
}

function OrgRow({ icon, title, sub, extra, onClick }: { icon: React.ReactNode; title: React.ReactNode; sub: string; extra?: React.ReactNode; onClick: () => void }) {
  return (
    <button type="button" role="option" aria-selected={false} className="org-row" onClick={onClick}>
      {icon}<span className="org-row-text"><b>{title}</b><span className="sub">{sub}</span>{extra}</span>
    </button>
  );
}

function CircleAdd({ kinds, person, onAdd, onCancel }: { kinds: Kinds; person?: string; onAdd: (w: Wanted) => void; onCancel: () => void }) {
  const [picked, setPicked] = useState<{ circle?: number; name: string; kind: string; place: string; parent_name: string } | null>(null);
  const [newOne, setNewOne] = useState<NewCircle & { parent_label?: string } | null>(null);
  const [roleId, setRole] = useState("");
  const [since, setSince] = useState("");
  const [until, setUntil] = useState("");
  const [alike, setAlike] = useState<Card[]>([]);
  const [org, setOrg] = useState<Org | null>(null);
  const [finding, setFinding] = useState(false);
  const [partOf, setPartOf] = useState(false);
  const [official, setOfficial] = useState<Official | null>(null);
  const [officials, setOfficials] = useState<Official[]>([]);
  // A school: the official lists' entries named so, as the name (and the town) is typed.
  useEffect(() => {
    if (!newOne || newOne.kind !== "school" || official || newOne.name.trim().length < 3) { setOfficials([]); return; }
    const t = setTimeout(() => request<Official[]>(`/circles/official?q=${encodeURIComponent(newOne.name)}&place=${encodeURIComponent(newOne.place)}`)
      .then(setOfficials, () => setOfficials([])), 250);
    return () => clearTimeout(t);
  }, [newOne?.name, newOne?.place, newOne?.kind, official]); // eslint-disable-line react-hooks/exhaustive-deps
  // Names alike, as the new one's name, kind and town are typed.
  useEffect(() => {
    if (!newOne?.name.trim()) { setAlike([]); return; }
    const t = setTimeout(() => request<Card[]>(`/circles/alike?name=${encodeURIComponent(newOne.name)}&kind=${newOne.kind}&place=${encodeURIComponent(newOne.place)}`)
      .then(setAlike, () => setAlike([])), 250);
    return () => clearTimeout(t);
  }, [newOne?.name, newOne?.kind, newOne?.place]); // eslint-disable-line react-hooks/exhaustive-deps
  const kind = picked?.kind ?? newOne?.kind ?? "school";
  const roles = [...(kinds.circle_kinds.find((k) => k.id === kind)?.roles ?? []), ...kinds.roles.map((r) => r.id)].filter((r, i, a) => a.indexOf(r) === i);
  const ok = (picked || newOne?.name.trim()) && roleId && DATE.test(since) && DATE.test(until) && !(since && until && (until.length === 7 ? until : `${until}-12`) < (since.length === 7 ? since : `${since}-01`));
  const finish = () => {
    if (!ok) return;
    if (picked) { onAdd({ circle: picked.circle, role: roleId, since, until, name: picked.name, kind: picked.kind, place: picked.place, parent_name: picked.parent_name }); return; }
    const n = newOne!;
    const told = org ? describe(org, n.short_name ?? "") : null;
    // The official list's entry: its key, address and Arabic name, with what Wikidata says kept too.
    const listed = official ? { official: official.key, address: official.address,
      aka: [...(told?.aka ?? []), official.name_ar, official.official_name !== n.name.trim() ? official.official_name : ""].filter(Boolean),
      about: told?.about || official.level_label } : {};
    onAdd({ new: { name: n.name.trim(), kind: n.kind, place: n.place.trim(), parent: n.parent, parent_name: n.parent ? undefined : n.parent_name, ...(told ?? {}), ...listed, wikidata: told?.wikidata || undefined },
      role: roleId, since, until, name: n.name.trim(), kind: n.kind, place: n.place.trim(), parent_name: n.parent_label ?? n.parent_name ?? "", short_name: told?.short_name });
  };
  if (!picked && !newOne) {
    return (
      <div className="circle-add" onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onCancel(); } }}>
        <p className="who-step circle-step"><span className="who-n">1</span> Where: the school, work, club or neighbourhood</p>
        <OrgFinder kinds={kinds} person={person}
          onPick={(c) => setPicked({ circle: c.id, name: c.name, kind: c.kind, place: c.place, parent_name: c.parent_name })}
          onNew={(n) => { setNewOne({ name: n.name, kind: n.kind, place: n.place, short_name: n.official?.short_name || undefined }); if (n.official) setOfficial(n.official); }} />
        <span className="about-do"><button type="button" className="btn small ghost" onClick={onCancel}>Cancel</button></span>
      </div>
    );
  }
  return (
    <form className="circle-form" onSubmit={(e) => { e.preventDefault(); finish(); }} onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onCancel(); } }}>
      <p className="who-step circle-step"><span className="who-n">1</span> Where</p>
      {picked ? <b>{picked.name}{picked.parent_name ? `, ${picked.parent_name}` : ""}{picked.place ? ` (${picked.place})` : ""}</b> : newOne && (
        <>
          <label className="sub">Name <input value={newOne.name} onChange={(e) => setNewOne({ ...newOne, name: e.target.value })} maxLength={120} /></label>
          <label className="sub">What it is
            <select value={newOne.kind} onChange={(e) => { setNewOne({ ...newOne, kind: e.target.value }); setRole(""); }}>
              {kinds.circle_kinds.map((k) => <option key={k.id} value={k.id}>{k.label}</option>)}
            </select></label>
          <label className="sub">Town <input value={newOne.place} onChange={(e) => setNewOne({ ...newOne, place: e.target.value })} maxLength={80} placeholder="optional" /></label>
          <div className="circle-part">
            <span className="sub">Part of</span>
            {newOne.parent || newOne.parent_name ? (
              <span className="tree-chip">{newOne.parent_label ?? newOne.parent_name}{!newOne.parent && " (new)"}
                <button type="button" className="icon-btn" aria-label="Not part of it" onClick={() => setNewOne({ ...newOne, parent: undefined, parent_name: undefined, parent_label: undefined })}><X size={12} /></button></span>
            ) : partOf ? null : <button type="button" className="btn small ghost" onClick={() => setPartOf(true)}>Part of a school or company… (a class, an office)</button>}
          </div>
          {partOf && !newOne.parent && !newOne.parent_name && (
            <div className="circle-add">
              <CirclePick kinds={kinds} placeholder="What it is part of: the school, the company" onPick={(c) => {
                setPartOf(false);
                setNewOne("new" in c ? { ...newOne, parent_name: c.new, parent_label: c.new } : { ...newOne, parent: c.id, parent_label: c.name, place: newOne.place || c.place, kind: c.kind });
              }} />
            </div>
          )}
          {newOne.kind === "school" && (
            <div className="circle-part official">
              <span className="sub">Official list <Tip text={OFFICIAL_TEXT} label="Official list" /></span>
              {official ? (
                <span className="official-chosen">
                  <span className="official-text"><span><Check size={14} aria-hidden /> <b>{official.name}</b> <span className="sub">· {official.level_label}</span></span>
                    {official.name_ar && <bdi className="sub" dir="rtl" lang="ar">{official.name_ar}</bdi>}
                    <span className="sub">{official.address}, {official.commune}</span></span>
                  <button type="button" className="icon-btn" title="Not that one" aria-label="Not that one" onClick={() => setOfficial(null)}><X size={14} /></button>
                </span>
              ) : officials.length ? (
                <ul className="official-list" aria-label="In the Ministry of Education's list">
                  {officials.map((o) => (
                    <li key={o.key}>
                      <span className="official-text"><span><b>{o.name}</b> <span className="sub">· {o.level_label}</span></span>
                        {o.name_ar && <bdi className="sub" dir="rtl" lang="ar">{o.name_ar}</bdi>}
                        <span className="sub">{o.address}, {o.commune}, {o.region}</span></span>
                      <button type="button" className="btn small" title="Use its official name, town and address"
                        onClick={() => { setOfficial(o); setNewOne({ ...newOne, name: o.name, place: o.commune }); }}>This one</button>
                    </li>
                  ))}
                </ul>
              ) : <span className="sub">{newOne.name.trim().length < 3 ? "Type its name: the schools of that name are shown" : "No school of that name in the list (a university, a school abroad?)"}</span>}
            </div>
          )}
          <div className="circle-part">
            <span className="sub">Known organization <WikidataInfo /></span>
            {org ? <span className="tree-chip">Wikidata {org.qid}<button type="button" className="icon-btn" aria-label="Not that one" onClick={() => { setOrg(null); setNewOne({ ...newOne, short_name: "" }); }}><X size={12} /></button></span>
              : !finding && <button type="button" className="btn small ghost" onClick={() => setFinding(true)} disabled={!newOne.name.trim()}>
                <Globe size={14} aria-hidden />Find it on Wikidata (NASA, big companies, universities)</button>}
          </div>
          {finding && !org && <WikidataPick initial={newOne.name} onCancel={() => setFinding(false)}
            onPick={(o) => { setOrg(o); setFinding(false); setNewOne({ ...newOne, name: o.name, short_name: o.short_names[0] ?? "" }); }} />}
          {org && <Described org={org} name={newOne.name} setName={(n) => setNewOne({ ...newOne, name: n })} short={newOne.short_name ?? ""}
            setShort={(v) => setNewOne({ ...newOne, short_name: v })} place={newOne.place} setPlace={(v) => setNewOne({ ...newOne, place: v })} />}
          {alike.length > 0 && (
            <div className="circle-alike" role="status">
              <b>Is it one of these?</b> Using it keeps everyone in one place.
              {alike.map((c) => (
                <button key={c.id} type="button" className="btn small" onClick={() => { setPicked({ circle: c.id, name: c.name, kind: c.kind, place: c.place, parent_name: c.parent_name }); setNewOne(null); }}>
                  {c.name}{c.parent_name ? `, ${c.parent_name}` : ""}{c.place ? ` (${c.place})` : ""} · {c.people} {c.people === 1 ? "person" : "people"}</button>
              ))}
            </div>
          )}
        </>
      )}
      <p className="who-step circle-step"><span className="who-n">2</span> As what</p>
      <span className="seg seg-wrap" role="radiogroup" aria-label="Role">
        {roles.map((r) => <button key={r} type="button" role="radio" aria-checked={roleId === r} className={roleId === r ? "on" : ""} onClick={() => setRole(r)}>{kinds.roles.find((x) => x.id === r)?.label ?? r}</button>)}
      </span>
      <p className="who-step circle-step"><span className="who-n">3</span> When <span className="sub">(a year, or a month: 2008-09; no end if still there)</span></p>
      <span className="circle-years">
        <label className="sub">Since <input value={since} onChange={(e) => setSince(e.target.value.trim())} maxLength={7} placeholder="2008 or 2008-09" aria-invalid={!DATE.test(since)} /></label>
        <label className="sub">Until <input value={until} onChange={(e) => setUntil(e.target.value.trim())} maxLength={7} placeholder="still there" aria-invalid={!DATE.test(until)} /></label>
      </span>
      <span className="about-do">
        <button className="btn primary small" disabled={!ok}><Plus size={14} aria-hidden />Add</button>
        <button type="button" className="btn small ghost" onClick={() => { setPicked(null); setNewOne(null); setOrg(null); }}>Back</button>
        <button type="button" className="btn small ghost" onClick={onCancel}>Cancel</button>
      </span>
      <p className="note">One line for each role: a classmate who became a coworker is two. Add keeps it at once (History can undo it).</p>
    </form>
  );
}

// ---- the Organizations page ---------------------------------------------------------------------------------------

function useAct(after: () => void) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [last, setLast] = useState<Last | null>(null);
  const act = async (work: () => Promise<Done | null>) => {
    setBusy(true); setProblem(null);
    try {
      const out = await work();
      if (out) setLast({ text: `${out.what || "Done"}.`, change: out.change });
      after();
    } catch (e) { setProblem(said(e)); } finally { setBusy(false); }
  };
  const note = (<>{last && !busy && <LastNote last={last} onClose={() => setLast(null)} onUndone={(next) => { setLast(next); after(); }} />}{problem && <Problem text={problem} />}</>);
  return { busy, act, note };
}

/** #/circles: every organization, who was at some in a period, and (admins) the ones maybe the same. */
export function OrganizationsPage({ admin }: { admin: boolean }) {
  const kinds = useKinds();
  const [text, setText] = useState("");
  const [kind, setKind] = useState("");
  const [list, setList] = useState<Card[] | null>(null);
  const [chosen, setChosen] = useState<Card[]>([]);
  const [since, setSince] = useState("");
  const [until, setUntil] = useState("");
  const [unknown, setUnknown] = useState(false);
  const [found, setFound] = useState<Found[] | null | "asking">(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [round, setRound] = useState(0);
  const load = () => request<Card[]>(`/circles?q=${encodeURIComponent(text.trim())}&kind=${kind}&limit=300`).then(setList, (e) => setProblem(said(e)));
  useEffect(() => { const t = setTimeout(load, 180); return () => clearTimeout(t); }, [text, kind, round]); // eslint-disable-line react-hooks/exhaustive-deps
  const { busy, act, note } = useAct(() => setRound((n) => n + 1));
  const dupes = useData<{ a: Card; b: Card }[]>(admin ? `/circles/duplicates?r=${round}` : null, 600_000);
  const ask = async () => {
    setFound("asking"); setProblem(null);
    try {
      setFound(await request<Found[]>(`/circles/period?ids=${chosen.map((c) => c.id).join(",")}&since=${since}&until=${until}&unknown=${unknown}`));
    } catch (e) { setProblem(said(e)); setFound(null); }
  };
  const toggle = (c: Card) => setChosen(chosen.some((x) => x.id === c.id) ? chosen.filter((x) => x.id !== c.id) : [...chosen, c]);
  const kindLabel = (k: string) => kinds?.circle_kinds.find((x) => x.id === k)?.label ?? k;
  const role = (r: string) => kinds?.roles.find((x) => x.id === r)?.label ?? r;
  const datesOk = DATE.test(since) && DATE.test(until);
  return (
    <main className="wrap">
      <section className="card" aria-labelledby="orgs-h">
        <h2 id="orgs-h">Organizations</h2>
        <p className="sub">Schools and classes, workplaces, clubs, neighbourhoods: where people are known from. They are made from a person's page (Where … is known from).</p>
        {note}
        {admin && dupes.data && dupes.data.length > 0 && <Duplicates pairs={dupes.data} busy={busy} act={act} kindLabel={kindLabel} />}
        <div className="orgs-period">
          <b>Who was there</b>
          <span className="sub">{chosen.length ? "At " : "Tick the organizations below, then the dates."}</span>
          {chosen.map((c) => <span key={c.id} className="tree-chip">{c.name}<button type="button" className="icon-btn" aria-label={`Not ${c.name}`} onClick={() => toggle(c)}><X size={12} /></button></span>)}
          <label className="sub">From <input value={since} onChange={(e) => setSince(e.target.value.trim())} maxLength={7} placeholder="2015 or 2015-09" aria-invalid={!DATE.test(since)} /></label>
          <label className="sub">To <input value={until} onChange={(e) => setUntil(e.target.value.trim())} maxLength={7} placeholder="2018" aria-invalid={!DATE.test(until)} /></label>
          <label className="pick-row sub"><input type="checkbox" checked={unknown} onChange={(e) => setUnknown(e.target.checked)} /> also those with no dates said</label>
          <button className="btn small primary" onClick={ask} disabled={!chosen.length || !datesOk || found === "asking"}><Users size={14} aria-hidden />Show who</button>
        </div>
        {found === "asking" && <Skeleton height={80} />}
        {Array.isArray(found) && (
          <table className="orgs-found">
            <caption className="sub">{found.length} {found.length === 1 ? "line" : "lines"}{since || until ? `, at some point ${since ? `from ${day(since)}` : ""}${until ? ` to ${day(until)}` : ""}` : ""}</caption>
            <thead><tr><th>Who</th><th>As</th><th>When</th><th>Where</th></tr></thead>
            <tbody>
              {found.map((f, i) => (
                <tr key={`${f.key}-${f.circle_id}-${f.role}-${i}`} className={f.dates_known ? "" : "sub"}>
                  <td><a href={`#/people/${f.key}`}>{f.name}</a></td><td>{role(f.role)}</td>
                  <td>{f.dates_known ? years(f) : "dates not said"}</td><td><a href={`#/circles/${f.circle_id}`}>{f.circle}</a></td>
                </tr>
              ))}
              {found.length === 0 && <tr><td colSpan={4} className="sub">No one with dates in that period.</td></tr>}
            </tbody>
          </table>
        )}
        {problem && <Problem text={problem} />}
        <div className="orgs-filter">
          <label className="tree-search-box"><Search size={15} aria-hidden /><input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search: a name, a town" maxLength={120} /></label>
          <span className="seg" role="radiogroup" aria-label="What it is">
            <button type="button" role="radio" aria-checked={!kind} className={!kind ? "on" : ""} onClick={() => setKind("")}>All</button>
            {kinds?.circle_kinds.map((k) => <button key={k.id} type="button" role="radio" aria-checked={kind === k.id} className={kind === k.id ? "on" : ""} onClick={() => setKind(k.id)}>{k.label}</button>)}
          </span>
        </div>
        {list === null ? <Skeleton height={160} /> : (
          <ul className="orgs-list">
            {list.length === 0 && <li className="sub">None yet. Add one from a person's page: Where … is known from.</li>}
            {list.map((c) => {
              const Icon = KIND_ICON[c.kind] ?? Users;
              const on = chosen.some((x) => x.id === c.id);
              return (
                <li key={c.id} className={on ? "on" : ""}>
                  <input type="checkbox" checked={on} onChange={() => toggle(c)} aria-label={`Who was at ${c.name}`} />
                  {c.logo ? <img src={c.logo} alt="" className="org-logo small" width={20} height={20} loading="lazy" /> : <Icon size={16} aria-hidden />}
                  <a href={`#/circles/${c.id}`}><b>{c.name}</b>{c.short_name ? ` (${c.short_name})` : ""}</a>
                  <span className="sub">{[c.parent_name && `part of ${c.parent_name}`, c.place, kindLabel(c.kind), `${fmt(c.people)} ${c.people === 1 ? "person" : "people"}`,
                    c.parts ? `${c.parts} ${c.parts === 1 ? "part" : "parts"}` : "", c.wikidata && "on Wikidata"].filter(Boolean).join(" · ")}</span>
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </main>
  );
}

function Duplicates({ pairs, busy, act, kindLabel }: { pairs: { a: Card; b: Card }[]; busy: boolean; act: (work: () => Promise<Done | null>) => void; kindLabel: (k: string) => string }) {
  const [asking, setAsking] = useState<{ from: Card; into: Card } | null>(null);
  const line = (c: Card) => `${c.name}${c.place ? ` (${c.place})` : ""} · ${c.people} ${c.people === 1 ? "person" : "people"}`;
  return (
    <div className="orgs-dupes" aria-labelledby="dupes-h">
      <b id="dupes-h">Maybe the same ({pairs.length})</b> <span className="sub">Names alike, the same kind and town. Only admins see this.</span>
      <ul>
        {pairs.slice(0, 20).map(({ a, b }) => (
          <li key={`${a.id}-${b.id}`}>
            <span><a href={`#/circles/${a.id}`}>{line(a)}</a> <span className="sub">and</span> <a href={`#/circles/${b.id}`}>{line(b)}</a> <span className="sub">{kindLabel(a.kind)}</span></span>
            {asking && ((asking.from.id === a.id && asking.into.id === b.id) || (asking.from.id === b.id && asking.into.id === a.id)) ? (
              <span className="about-do">
                <span>Everyone in {asking.from.name} goes to {asking.into.name}, and {asking.from.name} goes.</span>
                <button className="btn small primary" disabled={busy} onClick={() => { const x = asking; setAsking(null); act(() => post<Done>(`/circles/${x.from.id}/merge`, { into: x.into.id })); }}><Check size={14} aria-hidden />Merge</button>
                <button className="btn small ghost" onClick={() => setAsking(null)}>Cancel</button>
              </span>
            ) : (
              <span className="about-do">
                <button className="btn small" disabled={busy} onClick={() => setAsking({ from: b, into: a })}><Merge size={14} aria-hidden />One: keep “{a.name}”</button>
                <button className="btn small" disabled={busy} onClick={() => setAsking({ from: a, into: b })}><Merge size={14} aria-hidden />One: keep “{b.name}”</button>
                <button className="btn small ghost" disabled={busy} onClick={() => act(async () => { await post(`/circles/${a.id}/different`, { from: b.id }); return null; })}>Different</button>
              </span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** #/circles/<id>: one organization, what it is part of and its parts, everyone in it (now first); admins
 * change it, merge it into another or delete it. */
export function CirclePage({ id, admin }: { id: number; admin: boolean }) {
  const kinds = useKinds();
  const { data, error, reload } = useData<Circle>(`/circles/${id}`, 600_000);
  const { busy, act, note } = useAct(() => reload());
  const [editing, setEditing] = useState(false);
  const [merging, setMerging] = useState<Card | "pick" | null>(null);
  const [deleting, setDeleting] = useState(false);
  const role = (r: string) => kinds?.roles.find((x) => x.id === r)?.label ?? r;
  const now = useMemo(() => (data?.people ?? []).filter((p) => p.now), [data]);
  const before = useMemo(() => (data?.people ?? []).filter((p) => !p.now), [data]);
  const Row = ({ m }: { m: Member }) => (
    <li>
      <span className="circle-role">{role(m.role)}</span>
      <a href={`#/people/${m.key}`}><b>{m.name}</b></a>
      {m.part && m.part_id && <a className="sub" href={`#/circles/${m.part_id}`}>{m.part}</a>}
      <span className="sub">{years(m) || "dates not said"}</span>
    </li>
  );
  const crumbs = [{ label: "Organizations", href: "#/circles" }, ...(data?.path ?? []).map((p) => ({ label: brief(p), href: `#/circles/${p.id}` })),
    { label: data ? brief(data) : "…" }];
  if (error && !data) return <main className="wrap"><section className="card"><Crumbs items={crumbs} /><Problem text={error} /></section></main>;
  return (
    <main className="wrap">
      <section className="card org-page" aria-labelledby="org-h">
        <Crumbs items={crumbs} />
        {!data && <Skeleton height={200} />}
        {data && kinds && (
          <>
            <div className="head org-page-head">
              <div className="org-head">
                {data.logo && <img src={data.logo} alt={`${brief(data)} logo`} className="org-logo" width={56} height={56} />}
                <div>
                  <h1 id="org-h">{data.name}{data.short_name ? <span className="org-short">{data.short_name}</span> : null}</h1>
                  <div className="sub org-sub">{data.place && <span title="The town where the people here were"><MapPin size={13} aria-hidden /> {data.place}</span>}{data.about && <span>{data.about}</span>}</div>
                </div>
              </div>
              {admin && !editing && (
                <span className="about-do">
                  <button className="btn small" onClick={() => setEditing(true)} disabled={busy}><Pencil size={14} aria-hidden />Change</button>
                  <button className="btn small" onClick={() => setMerging("pick")} disabled={busy}><Merge size={14} aria-hidden />Merge into…</button>
                  <button className="btn small ghost" onClick={() => setDeleting(true)} disabled={busy}><Trash2 size={14} aria-hidden />Delete</button>
                </span>
              )}
            </div>
            <p className="sub org-meta">{kinds.circle_kinds.find((k) => k.id === data.kind)?.label} · {data.people.length} {data.people.length === 1 ? "person" : "people"}
              {data.website && <> · <a href={data.website} target="_blank" rel="noopener noreferrer">{data.website.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "")}</a></>}
              {data.wikidata ? <> · <a href={`https://www.wikidata.org/wiki/${data.wikidata}`} target="_blank" rel="noopener noreferrer">Wikidata {data.wikidata}</a> <WikidataInfo /></>
                : admin && <> · not linked to Wikidata <WikidataInfo /> (Change finds it)</>}
              {others(data).length > 0 && <> · also called {others(data).slice(0, 4).join(", ")}</>}</p>
            {data.official && <p className="sub org-official"><Check size={14} aria-hidden /> In the Ministry of Education's list{data.address ? `: ${data.address}` : ""}
              {" "}<Tip text={OFFICIAL_TEXT} label="Official list" /></p>}
            {note}
            {editing && <CircleEdit circle={data} kinds={kinds} busy={busy} onCancel={() => setEditing(false)}
              onSave={(fields) => { setEditing(false); act(() => request<Done>(`/circles/${id}`, { method: "PUT", body: JSON.stringify(fields) })); }} />}
            {merging === "pick" && (
              <div className="circle-add">
                <p className="sub">Merge {data.name} into which one? Everyone in it, and its parts, go there; {data.name} goes. History can undo it.</p>
                <CirclePick kinds={kinds} placeholder="The organization to keep" exclude={[data.id, ...data.parts.map((p) => p.id)]}
                  onPick={(c) => { if (!("new" in c)) setMerging(c); }} />
                <span className="about-do"><button className="btn small ghost" onClick={() => setMerging(null)}>Cancel</button></span>
              </div>
            )}
            {merging && merging !== "pick" && (
              <p className="circle-alike" role="alert">Everyone in {data.name} goes to {merging.name}, and {data.name} goes.
                <button className="btn small primary" disabled={busy} onClick={() => { const into = merging; setMerging(null); act(async () => { const out = await post<Done>(`/circles/${id}/merge`, { into: into.id }); location.hash = `#/circles/${into.id}`; return out; }); }}><Check size={14} aria-hidden />Merge</button>
                <button className="btn small ghost" onClick={() => setMerging(null)}>Cancel</button></p>
            )}
            {deleting && (
              <p className="circle-alike" role="alert">Delete {data.name}? The {data.people.filter((p) => !p.part).length} people in it are no longer in it{data.parts.length ? `; its ${data.parts.length} parts stay` : ""}. History can undo it.
                <button className="btn small primary" disabled={busy} onClick={() => { setDeleting(false); act(async () => { const out = await post<Done>(`/circles/${id}/delete`, {}); location.hash = data.parent ? `#/circles/${data.parent}` : "#/circles"; return out; }); }}><Trash2 size={14} aria-hidden />Delete</button>
                <button className="btn small ghost" onClick={() => setDeleting(false)}>Cancel</button></p>
            )}
            {data.alike.length > 0 && (
              <p className="circle-alike">Maybe the same: {data.alike.map((c, i) => <span key={c.id}>{i > 0 && ", "}<a href={`#/circles/${c.id}`}>{c.name}{c.place ? ` (${c.place})` : ""}</a></span>)}
                {admin ? <span className="sub"> (Merge into… joins them)</span> : <span className="sub"> (an admin can join them)</span>}</p>
            )}
            {data.parts.length > 0 && (
              <div className="circle-parts"><b>Parts:</b> {data.parts.map((p, i) => <span key={p.id}>{i > 0 && " · "}<a href={`#/circles/${p.id}`}>{p.name}</a> <span className="sub">({p.people})</span></span>)}</div>
            )}
            {now.length > 0 && <section className="org-section" aria-labelledby="org-now"><h2 id="org-now">Now</h2><ul className="circle-list">{now.map((m, i) => <Row key={`${m.key}-${m.role}-${i}`} m={m} />)}</ul></section>}
            {before.length > 0 && <section className="org-section" aria-labelledby="org-before"><h2 id="org-before">{now.length ? "Before, or dates not said" : "People"}</h2><ul className="circle-list">{before.map((m, i) => <Row key={`${m.key}-${m.role}-${i}`} m={m} />)}</ul></section>}
          </>
        )}
      </section>
    </main>
  );
}

function CircleEdit({ circle, kinds, busy, onSave, onCancel }: {
  circle: Circle; kinds: Kinds; busy: boolean; onSave: (fields: Record<string, unknown>) => void; onCancel: () => void;
}) {
  const [name, setName] = useState(circle.name);
  const [kind, setKind] = useState(circle.kind);
  const [place, setPlace] = useState(circle.place);
  const [short, setShort] = useState(circle.short_name);
  const [told, setTold] = useState<Described>({ wikidata: circle.wikidata, short_name: circle.short_name, aka: circle.aka, about: circle.about, website: circle.website, logo: circle.logo });
  const [org, setOrg] = useState<Org | null>(null);
  const [finding, setFinding] = useState(!circle.wikidata);
  const [parent, setParent] = useState<{ id: number; name: string } | null>(circle.parent ? { id: circle.parent, name: circle.parent_name } : null);
  const [picking, setPicking] = useState(false);
  const ok = name.trim().length > 0;
  const save = () => onSave({ name: name.trim(), kind, place: place.trim(), parent: parent?.id ?? null, ...told, short_name: short.trim() });
  return (
    <form className="circle-form" onSubmit={(e) => { e.preventDefault(); if (ok) save(); }} onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onCancel(); } }}>
      <div className="circle-part">
        <span className="sub">Known organization <WikidataInfo /></span>
        {told.wikidata ? <span className="tree-chip">Wikidata {told.wikidata}<button type="button" className="icon-btn" aria-label="Not linked to Wikidata"
          onClick={() => { setTold(NOTHING); setOrg(null); setFinding(true); }}><X size={12} /></button></span>
          : !finding && <button type="button" className="btn small ghost" onClick={() => setFinding(true)}><Globe size={14} aria-hidden />Find it on Wikidata</button>}
      </div>
      {finding && !told.wikidata && <WikidataPick initial={circle.short_name || circle.name} onCancel={() => setFinding(false)}
        onPick={(o) => { setOrg(o); setFinding(false); setName(o.name); const s = short || o.short_names[0] || ""; setShort(s); setTold(describe(o, s)); }} />}
      {org && <Described org={org} name={name} setName={setName} short={short} setShort={setShort} place={place} setPlace={setPlace} />}
      <label className="sub">Name <input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} /></label>
      <label className="sub">Short name <input value={short} onChange={(e) => setShort(e.target.value)} maxLength={30} placeholder="NASA, or nothing" /></label>
      <label className="sub">What it is <select value={kind} onChange={(e) => setKind(e.target.value)}>{kinds.circle_kinds.map((k) => <option key={k.id} value={k.id}>{k.label}</option>)}</select></label>
      <label className="sub">Town <input value={place} onChange={(e) => setPlace(e.target.value)} maxLength={80} placeholder="where they were" /></label>
      <div className="circle-part"><span className="sub">Part of</span>
        {parent ? <span className="tree-chip">{parent.name}<button type="button" className="icon-btn" aria-label="Not part of it" onClick={() => setParent(null)}><X size={12} /></button></span>
          : !picking && <button type="button" className="btn small ghost" onClick={() => setPicking(true)}>Nothing: pick…</button>}
      </div>
      {picking && <div className="circle-add"><CirclePick kinds={kinds} placeholder="What it is part of" exclude={[circle.id, ...circle.parts.map((p) => p.id)]}
        onPick={(c) => { if (!("new" in c)) { setParent({ id: c.id, name: c.name }); setPicking(false); } }} /></div>}
      <span className="about-do">
        <button className="btn primary small" disabled={!ok || busy}><Check size={14} aria-hidden />Save</button>
        <button type="button" className="btn small ghost" onClick={onCancel}>Cancel</button>
      </span>
    </form>
  );
}
