import { Building2, CalendarDays, CalendarRange, Copy, FileJson, FilePen, FileSpreadsheet, HeartPulse, Image as ImageIcon, Images, LayoutDashboard, ListChecks, LogOut, Map as MapIcon, MapPin, Menu, Monitor, Moon, Network, Sun, Trash2, User, Users, Wand2, X, ChevronDown } from "lucide-react";
import { lazy, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { Page } from "@/components/Crash";

import { catHeight, categorical } from "@/lib/categorical";

// The family tree page draws with d3 (family-chart): loaded when opened.
const FamilyPage = lazy(() => import("@/cards/Family").then((m) => ({ default: m.FamilyPage })));
const PAGE_WAIT = <main className="wrap"><Skeleton height={560} /></main>;
// Each page is its own file, fetched when it is opened: the first screen compiles only its own code.
const PhotosPage = lazy(() => import("@/cards/Photos").then((m) => ({ default: m.PhotosPage })));
const DevicePage = lazy(() => import("@/components/Device").then((m) => ({ default: m.DevicePage })));
const MyPlacesPage = lazy(() => import("@/components/MyPlaces").then((m) => ({ default: m.MyPlacesPage })));
const PeoplePage = lazy(() => import("@/cards/People").then((m) => ({ default: m.PeoplePage })));
const PlacesPage = lazy(() => import("@/components/Shown").then((m) => ({ default: m.PlacesPage })));
const CirclePage = lazy(() => import("@/components/Orgs").then((m) => ({ default: m.CirclePage })));
const OrganizationsPage = lazy(() => import("@/components/Orgs").then((m) => ({ default: m.OrganizationsPage })));
const EventsPage = lazy(() => import("@/components/Events").then((m) => ({ default: m.EventsPage })));
const WritePage = lazy(() => import("@/components/Write").then((m) => ({ default: m.WritePage })));
const FillPage = lazy(() => import("@/components/Fill").then((m) => ({ default: m.FillPage })));
const TrashPage = lazy(() => import("@/components/Trash").then((m) => ({ default: m.TrashPage })));
const Duplicates = lazy(() => import("@/cards/Duplicates").then((m) => ({ default: m.Duplicates })));
const MapCard = lazy(() => import("@/cards/MapCard").then((m) => ({ default: m.MapCard })));
const TimelineCard = lazy(() => import("@/cards/Charts").then((m) => ({ default: m.TimelineCard })));
const CalendarCard = lazy(() => import("@/cards/Charts").then((m) => ({ default: m.CalendarCard })));
const FormatsCard = lazy(() => import("@/cards/Charts").then((m) => ({ default: m.FormatsCard })));
const FoldersCard = lazy(() => import("@/cards/Charts").then((m) => ({ default: m.FoldersCard })));
const CamerasCard = lazy(() => import("@/cards/Charts").then((m) => ({ default: m.CamerasCard })));
import { Chart } from "@/components/Chart";
import { Later } from "@/components/Later";
import { TodoNext, TodoPage } from "@/components/Todo";
import { ThisDay } from "@/components/ThisDay";
import { ViewPicker } from "@/components/ViewPicker";
import { CopyPath, DownloadMenu, useCopyRoot } from "@/components/Actions";
import { HeatChip, JobStrip } from "@/components/Status";
import { Count, Problem, Skeleton } from "@/components/ui";
import { post, type Faces, type Fix, type Health, type Heat, type Job, type Me, type Overview, type Ring } from "@/lib/api";
import { fmt, palette, reduceMotion, setTheme, themeChosen, useData, useDark, usePersisted, type Palette, type Theme } from "@/lib/hooks";

// ---- the top bar -------------------------------------------------------------------------------

// Every page, in the menu's order. Overview, Map, Timeline and Health are parts of the first page.
const SECTIONS = [
  { href: "#overview", label: "Overview", icon: LayoutDashboard, hint: "How much there is, and what is left to do" },
  { href: "#map", label: "Map", icon: MapIcon, hint: "Where the photos were taken" },
  { href: "#time", label: "Timeline", icon: CalendarDays, hint: "When they were taken" },
  { href: "#/events", label: "Events", icon: CalendarRange, hint: "Your outings: the photos of one day out, with who and where" },
  { href: "#/photos", label: "Photos", icon: Images, hint: "Find and fix any photo or video" },
  { href: "#/people", label: "People", icon: Users, hint: "The faces, named" },
  { href: "#/tree", label: "Family", icon: Network, hint: "The family tree" },
  { href: "#/my-places", label: "Places", icon: MapPin, hint: "Your places (homes, parks…) and the places photos show" },
  { href: "#/circles", label: "Organizations", icon: Building2, hint: "Schools, workplaces, clubs" },
  { href: "#/todo", label: "To do", icon: ListChecks, hint: "What is left, the quickest and surest first" },
  { href: "#/fill", label: "Fill the gaps", icon: Wand2, hint: "Dates and places missing that the files round them say" },
  { href: "#/write", label: "Write into files", icon: FilePen, hint: "What step 7 will put into the files, before it runs" },
  { href: "#health", label: "Health", icon: HeartPulse, hint: "Damaged, moved or unreadable files" },
  { href: "#/duplicates", label: "Duplicates", icon: Copy, hint: "Copies of the same photo" },
  { href: "#/trash", label: "Trash", icon: Trash2, hint: "Photos put in the trash: restore them, or empty it" },
];
// The row on a wide screen: the pages used most; the others under More.
const MAIN = ["#overview", "#/todo", "#/photos", "#map", "#time", "#/events", "#/people", "#/my-places"];
const MORE_GROUPS = [{ title: "Who", hrefs: ["#/tree", "#/circles"] }, { title: "Tidy", hrefs: ["#/fill", "#/write"] }, { title: "Care", hrefs: ["#/duplicates", "#health", "#/trash"] }];
// The phone menu's groups.
const GROUPS: { title: string; hrefs: string[] }[] = [
  { title: "The library", hrefs: ["#overview", "#/todo", "#/photos", "#map", "#time", "#/events"] },
  { title: "Who and where", hrefs: ["#/people", "#/tree", "#/circles", "#/my-places"] },
  { title: "Tidy", hrefs: ["#/fill", "#/write"] },
  { title: "Care", hrefs: ["#/duplicates", "#health", "#/trash"] },
];
const sectionOf = (hash: string) => (hash.startsWith("#/devices/") ? SECTIONS.find((x) => x.href === "#/photos") : hash.startsWith("#/places") ? SECTIONS.find((x) => x.href === "#/my-places") : null) ?? SECTIONS.find((x) => x.href.startsWith("#/") && (hash === x.href || hash.startsWith(`${x.href}/`) || hash.startsWith(`${x.href}?`)))
  ?? SECTIONS.find((x) => x.href === hash) ?? null;

/** The pages: a row of links on a wide screen; on a phone, one button with the page's name that opens them all. */
function Sections() {
  const [hash, setHash] = useState(location.hash);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const changed = () => { setHash(location.hash); setOpen(false); };
    window.addEventListener("hashchange", changed);
    return () => window.removeEventListener("hashchange", changed);
  }, []);
  useEffect(() => {
    if (!open) return;
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [open]);
  const now = sectionOf(hash);
  const current = (x: typeof SECTIONS[number]) => (now === x ? "page" : undefined);
  const Now = now?.icon ?? LayoutDashboard;
  return (
    <>
      <nav className="sections" aria-label="Sections">
        {MAIN.map((h) => SECTIONS.find((x) => x.href === h)!).map((x) => <a key={x.href} href={x.href} aria-current={current(x)} title={x.hint}>{x.label}</a>)}
        <MoreMenu now={now} />
      </nav>
      <button className="sections-btn" aria-expanded={open} aria-controls="sections-sheet" onClick={() => setOpen(!open)}
        aria-label={open ? "Close the menu" : `Menu (now: ${now?.label ?? "Overview"})`} title="Menu">
        {open ? <X size={20} aria-hidden /> : <Menu size={20} aria-hidden />}
      </button>
      {open && createPortal(
        <>
          <div className="sections-shade" onClick={() => setOpen(false)} aria-hidden />
          <nav id="sections-sheet" className="sections-sheet" aria-label="Sections">
            <div className="sheet-head"><Now size={18} aria-hidden /><b>{now?.label ?? "Overview"}</b>
              <button type="button" className="icon-btn" onClick={() => setOpen(false)} aria-label="Close the menu"><X size={20} /></button></div>
            {GROUPS.map((g) => (
              <div key={g.title} className="sheet-group">
                <span className="sheet-title">{g.title}</span>
                {g.hrefs.map((h) => SECTIONS.find((x) => x.href === h)!).map((x) => {
                  const Icon = x.icon;
                  return (
                    <a key={x.href} href={x.href} aria-current={current(x)} onClick={() => setOpen(false)}>
                      <Icon size={20} aria-hidden /><span><b>{x.label}</b><small>{x.hint}</small></span>
                    </a>
                  );
                })}
              </div>
            ))}
          </nav>
        </>, document.body,
      )}
    </>
  );
}

/** The pages that don't fit the row, in a menu: each with what it is. Shows the page's name when it is one of them. */
function MoreMenu({ now }: { now: typeof SECTIONS[number] | null }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === "Escape" : !box.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", close); };
  }, [open]);
  const inside = now && !MAIN.includes(now.href) ? now : null;
  return (
    <div className="more-menu" ref={box}>
      <button type="button" className="more-btn" aria-expanded={open} aria-haspopup="menu" aria-current={inside ? "page" : undefined} onClick={() => setOpen(!open)}>
        {inside ? inside.label : "More"}<ChevronDown size={15} aria-hidden /></button>
      {open && (
        <div className="more-panel" role="menu">
          {MORE_GROUPS.map((g) => (
            <div key={g.title} className="more-group">
              <span className="more-title">{g.title}</span>
              {g.hrefs.map((h) => SECTIONS.find((x) => x.href === h)!).map((x) => {
                const Icon = x.icon;
                return (
                  <a key={x.href} href={x.href} role="menuitem" aria-current={now === x ? "page" : undefined} onClick={() => setOpen(false)}>
                    <Icon size={18} aria-hidden /><span><b>{x.label}</b><small>{x.hint}</small></span>
                  </a>
                );
              })}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/** Light or dark at one tap (the header's sun or moon); System, which follows the device, is in the account menu. */
function ThemeButton() {
  const dark = useDark();
  return (
    <button type="button" className="acct-btn theme-btn" onClick={() => setTheme(dark ? "light" : "dark")}
      aria-label={dark ? "Light theme" : "Dark theme"} title={dark ? "Light theme" : "Dark theme"}>
      {dark ? <Sun size={18} aria-hidden /> : <Moon size={18} aria-hidden />}
    </button>
  );
}

function ThemeChoice() {
  const [t, setT] = useState<Theme>(themeChosen);
  useDark(); // drawn again when the header's button changes it
  const pick = (x: Theme) => { setTheme(x); setT(x); };
  const shown = themeChosen();
  return (
    <div className="theme-choice" role="group" aria-label="Theme">
      <span className="note">Theme</span>
      <span className="seg">
        {([["system", "System", Monitor], ["light", "Light", Sun], ["dark", "Dark", Moon]] as const).map(([k, label, Icon]) => (
          <button key={k} type="button" role="menuitemradio" aria-checked={(shown ?? t) === k} onClick={() => pick(k)} title={k === "system" ? "As the device is set" : undefined}>
            <Icon size={15} aria-hidden />{label}</button>
        ))}
      </span>
    </div>
  );
}

function Header({ me, job, heat, p, onSignedOut }: { me: Me; job: Job | null; heat: Heat | null; p: Palette; onSignedOut: () => void }) {
  const [open, setOpen] = useState(false);
  const menu = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === "Escape" : !menu.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);
  const signOut = async () => {
    await post("/auth/logout", {}).catch(() => undefined);
    onSignedOut();
  };
  return (
    <header className="top">
      <div className="wrap bar">
        <div className="logo"><i><ImageIcon size={18} aria-hidden /></i>Photos</div>
        <Sections />
        <HeatChip heat={heat} job={job} p={p} />
        <ThemeButton />
        <div className="menu" ref={menu}>
          <button className="acct-btn" aria-label="Account and sign out" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)}>
            <User size={18} aria-hidden />
          </button>
          {open && (
            <div role="menu">
              <div style={{ padding: "8px 12px 10px" }}><b>{me.name}</b><div className="note">{me.permissions.includes("admin") ? "Admin" : "Can see everything"}</div></div>
              <ThemeChoice />
              <button role="menuitem" onClick={signOut}><LogOut size={16} aria-hidden />Sign out</button>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}

// ---- totals ------------------------------------------------------------------------------------

function Totals({ o }: { o: Overview | null }) {
  const photoPct = o && o.files ? (100 * o.photos) / o.files : 0;
  const videoShare = o && o.bytes ? Math.round((100 * o.video_bytes) / o.bytes) : 0;
  const perVideo = o && o.videos ? (o.video_hours * 3600) / o.videos : 0;
  return (
    <section id="overview" className="row" aria-label="Totals">
      <div className="card" style={{ flex: "2 1 460px", display: "flex", flexDirection: "column", gap: "var(--space-5)" }}>
        <div className="head" style={{ margin: 0 }}>
          <span className="sub" style={{ fontSize: "var(--text-md)" }}>In the library</span>
          {o?.first_year && <span className="sub">{o.first_year} to {o.last_year}</span>}
        </div>
        <div><div className="big"><Count value={o?.files} /></div><div className="sub" style={{ marginTop: 6 }}>photos and videos</div></div>
        <div>
          <div style={{ display: "flex", gap: "var(--space-1)", height: 12 }} aria-hidden>
            <span style={{ width: `${photoPct}%`, background: "var(--acc)", borderRadius: 99, transition: "width 1s" }} />
            <span style={{ width: `${100 - photoPct}%`, background: "var(--acc2)", borderRadius: 99, transition: "width 1s" }} />
          </div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: "var(--space-2) var(--space-6)", marginTop: "var(--space-3)", fontSize: "var(--text-md)" }}>
            <span><b><Count value={o?.photos} /></b> <span className="sub">photos · {Math.round(photoPct)} %</span></span>
            <span><b><Count value={o?.videos} /></b> <span className="sub">videos · {o ? 100 - Math.round(photoPct) : 0} %</span></span>
          </div>
        </div>
      </div>
      <div style={{ flex: "1 1 300px", display: "flex", flexDirection: "column", gap: 16 }}>
        <div className="card" style={{ flex: 1 }}>
          <div className="sub" style={{ fontSize: "var(--text-md)" }}>Size on disk</div>
          <div style={{ marginTop: 6 }}><Count className="mid" value={o ? o.bytes / 1e9 : undefined} digits={1} /> <b className="sub">GB</b></div>
          <div className="note" style={{ marginTop: 6 }}>Videos are {videoShare} % of it</div>
        </div>
        <div className="card" style={{ flex: 1 }}>
          <div className="sub" style={{ fontSize: "var(--text-md)" }}>Video</div>
          <div style={{ marginTop: 6 }}><Count className="mid" value={o?.video_hours} digits={1} /> <b className="sub">hours</b></div>
          <div className="note" style={{ marginTop: 6 }}>
            {perVideo >= 60 ? `${Math.floor(perVideo / 60)} min ${Math.round(perVideo % 60)} s` : `${Math.round(perVideo)} s`} per video on average
          </div>
        </div>
      </div>
    </section>
  );
}

// ---- completeness ------------------------------------------------------------------------------

const C = 2 * Math.PI * 44;

function RingButton({ r, total, selected, onClick, p }: { r: Ring; total: number; selected: boolean; onClick: () => void; p: Palette }) {
  const all = r.total ?? total;
  const pct = all ? (100 * r.count) / all : 0;
  const [drawn, setDrawn] = useState(reduceMotion() ? pct : 0);
  useEffect(() => {
    const frame = requestAnimationFrame(() => requestAnimationFrame(() => setDrawn(pct)));
    return () => cancelAnimationFrame(frame);
  }, [pct]);
  return (
    <button className="ring" aria-pressed={selected} onClick={onClick}>
      <span style={{ position: "relative", display: "block" }}>
        <svg viewBox="0 0 104 104" aria-hidden>
          <circle cx="52" cy="52" r="44" fill="none" stroke={selected ? p.none : p.line} strokeWidth="9" />
          <circle className="arc" cx="52" cy="52" r="44" fill="none" stroke={pct < 50 ? p.acc2 : p.acc} strokeWidth="9"
            strokeLinecap="round" strokeDasharray={`${(C * drawn) / 100} ${C}`} />
        </svg>
        <span className="pct n"><span>{fmt(pct === 100 || pct === 0 ? pct : Math.min(Math.floor(pct * 10) / 10, 99.9), pct === 100 || pct === 0 ? 0 : 1)}<span style={{ fontSize: 12, color: "var(--muted)" }}>%</span></span></span>
      </span>
      <b>{r.label}</b>
      <small>{r.hint}</small>
    </button>
  );
}

function FixTable({ what }: { what: "gps" | "date" }) {
  const { data, error } = useData<Fix>(`/fix/${what}`);
  const root = useCopyRoot();
  if (error) return <Problem text={error} />;
  if (!data) return <Skeleton height={120} />;
  return (
    <>
      <div className="head" style={{ margin: "22px 0 8px" }}>
        <div><h3 style={{ fontSize: 16 }}>To fix, by folder</h3><span className="sub">{fmt(data.folders)} folders</span></div>
        <DownloadMenu choices={[
          { href: `/api/v1/fix/${what}/export.csv`, label: "Spreadsheet (CSV)", about: "Opens in LibreOffice or Excel: one row per file.", icon: <FileSpreadsheet size={18} aria-hidden /> },
          { href: `/api/v1/fix/${what}/export.json`, label: "For the offline app (JSON)", about: "The files to fix, grouped by folder, for the app.", icon: <FileJson size={18} aria-hidden /> },
        ]} />
      </div>
      {data.rows.length === 0 ? <div className="empty">Nothing to fix.</div> : (
        <div className="scroll" style={{ maxHeight: 440, overflowY: "auto" }}>
          <table className="stack">
            <thead><tr>
              <th scope="col" style={{ width: "52%" }}>Folder</th><th scope="col" className="num">Files</th>
              <th scope="col" className="num">{what === "gps" ? "No place" : "No date"}</th>
              {what === "gps" && <th scope="col" className="num">Approximate</th>}
            </tr></thead>
            <tbody>
              {data.rows.map((r) => {
                const [theme, ...rest] = r.folder.split("/");
                return (
                  <tr key={r.folder}>
                    <td data-l="Folder" style={{ fontWeight: 500 }}><span className="with-copy"><a className="fix-folder" href={`#/photos?folder=${r.folder}`} title="See every photo and video of this folder">{theme}{rest.length > 0 && <span className="sub"> / {rest.join(" / ")}</span>}</a><CopyPath path={r.folder} root={root} /></span></td>
                    <td data-l="Files" className="num"><a href={`#/photos?folder=${r.folder}&deep=false`} title="See them all">{fmt(r.files)}</a></td>
                    <td data-l={what === "gps" ? "No place" : "No date"} className="num"><a href={`#/photos?folder=${r.folder}&deep=false&${what === "gps" ? "place=none" : "date=none"}`} title={`See the ${fmt(r.missing)} with ${what === "gps" ? "no place" : "no date"}, and fix them`}><b>{fmt(r.missing)}</b></a></td>
                    {what === "gps" && <td data-l="Approximate" className="num">{r.approximate ? <a href={`#/photos?folder=${r.folder}&deep=false&place=1km,5km,50km`} title={`See the ${fmt(r.approximate)} whose place is approximate`}>{fmt(r.approximate)}</a> : "0"}</td>}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <p className="note" style={{ margin: "8px 0 0" }}>
        Click a folder or a number to see those photos and fix them one by one (each shows where it was taken and lets you add it).
        The files list every photo and video to fix, grouped by folder. The offline app opens the JSON one; what you fix there goes in the journal and is applied on lab2.
      </p>
    </>
  );
}

/** One ring's parts as a chart to hover: bars by default, or a donut or tiles; each part says what it means. */
function Breakdown({ parts, p, title }: { parts: { key: string; label: string; count: number; pct: number; hint: string; colour: string }[]; p: Palette; title: string }) {
  const [view, setView] = usePersisted("coverage.view", "bars", ["bars", "donut", "tiles"] as const);
  const rows = parts.map((x) => ({ name: x.label, value: x.count, colour: x.colour.startsWith("var(") ? p.muted : x.colour, tip: x.hint }));
  const option = useMemo(() => categorical(p, rows, view, (v) => fmt(v)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [parts, view, p]);
  return (
    <div style={{ marginTop: 12 }}>
      <div className="row" style={{ justifyContent: "flex-end" }}><ViewPicker views={["bars", "donut", "tiles"] as const} value={view} onChange={setView} /></div>
      <div className="row" style={{ alignItems: "center", gap: 24 }}>
        <div style={{ flex: "2 1 420px" }}><Later height={catHeight(view, rows.length)}><Chart option={option} height={catHeight(view, rows.length)} label={title} /></Later></div>
        <ul className="hints" style={{ flex: "1 1 240px" }}>
          {parts.map((x) => <li key={x.key}><i style={{ background: x.colour }} aria-hidden /><b>{x.label}</b> <span className="sub">{x.hint}</span></li>)}
        </ul>
      </div>
    </div>
  );
}

function Coverage({ rings, total, p }: { rings: Ring[] | null; total: number; p: Palette }) {
  const [selected, setSelected] = useState("gps");
  if (!rings) return <section id="coverage" className="card"><Skeleton height={1240} /></section>;
  const r = rings.find((x) => x.key === selected) ?? rings[0];
  const cols = [p.acc, p.light, p.acc2, p.muted, p.none];
  const parts = r.parts.map((x, i) => ({
    ...x, colour: /none|waiting|never|without/.test(x.key) ? p.none : x.key === "failed" || x.key === "rot" ? "var(--bad)" : cols[i],
  }));
  return (
    <section id="coverage" className="card" aria-labelledby="cov">
      <div className="head"><h2 id="cov">How complete the index is</h2><span className="sub">Pick one to see what is missing and where</span></div>
      <div className="rings">
        {rings.map((x) => <RingButton key={x.key} r={x} total={total} p={p} selected={x.key === r.key} onClick={() => setSelected(x.key)} />)}
      </div>
      <div aria-live="polite" className="ring-detail">
        <div className="head" style={{ margin: 0 }}><h3>{r.title}</h3><span className="sub n">{r.key === "play" ? `${fmt(r.total ?? 0)} videos` : `${fmt(r.total ?? total)} photos and videos`}</span></div>
        <p className="sub" style={{ margin: "var(--space-1) 0 0", maxWidth: "70ch" }}>{r.note}</p>
        {r.where && <p className="ring-where"><span className="sub">Kept in</span> <span className="with-copy"><code>{r.where.folder}</code><CopyPath path={r.where.folder} root="" /></span>
          <span className="sub"> · {r.where.size}{r.where.most ? ` of at most ${r.where.most}` : ""}</span></p>}
        <Breakdown parts={parts} p={p} title={r.title} />
        {r.fix && <FixTable key={r.key} what={r.key as "gps" | "date"} />}
      </div>
    </section>
  );
}

// ---- people and health -------------------------------------------------------------------------

function People() {
  const { data, error } = useData<Faces>("/faces?limit=48", 300_000);
  return (
    <section id="people" className="card" aria-labelledby="peoh">
      <div className="head"><div>
        <h2 id="peoh">People</h2>
        <div className="sub">{data ? `${fmt(data.total)} faces found, in photos and videos. ` : ""}The clear ones in photos (40 px or more) are grouped by person on the People page, where each group can be named and linked to the family tree.</div>
      </div><div className="tools"><a className="btn" href="#/people">Open People</a></div></div>
      {error ? <Problem text={error} /> : !data ? <Skeleton height={200} /> : data.faces.length === 0 ? (
        <div className="empty">No faces yet: they are found after the hashes, in the same run.</div>
      ) : (
        <div className="faces">
          {data.faces.map((f) => <img key={f.id} src={`/api/v1/faces/${f.id}.jpg`} alt={`A face in ${f.folder}`} title={f.folder} loading="lazy" width={192} height={192} />)}
        </div>
      )}
    </section>
  );
}

function HealthCard() {
  const { data, error } = useData<Health>("/health-report");
  const bad = data ? data.rot + data.unstable : 0;
  const tile = (value: number | undefined, label: string, colour?: string) => (
    <div style={{ flex: "1 1 160px" }}><div className="mid" style={{ color: colour }}><Count value={value} /></div><div className="sub">{label}</div></div>
  );
  return (
    <section id="health" className="card" aria-labelledby="hh">
      <div className="head"><div>
        <h2 id="hh">Damage check: {data ? (bad ? `${fmt(bad)} to look at` : "nothing damaged") : "…"}</h2>
        <div className="sub">Disks can silently change a few bytes of an old file. Each night 15 GB is read again and compared with its hash, so the whole library is checked about once a month.</div>
      </div></div>
      {error ? <Problem text={error} /> : (
        <div className="row">
          {tile(data?.checked_30_days, "checked in the last 30 days")}
          {tile(data?.rot, "damaged", data && !data.rot ? "var(--good)" : "var(--bad)")}
          {tile(data?.unstable, "unstable reads")}
          {tile(data?.moved_week, "moved this week, found again")}
          {data && data.unreadable_tags > 0 && tile(data.unreadable_tags, "tags couldn't be read")}
        </div>
      )}
    </section>
  );
}

// ---- the page ----------------------------------------------------------------------------------

export function Dashboard({ me, onSignedOut }: { me: Me; onSignedOut: () => void }) {
  const dark = useDark();
  const p = useMemo(() => palette(dark), [dark]);
  const overview = useData<Overview>("/overview");
  const coverage = useData<Ring[]>("/coverage");
  const job = useData<Job>("/job", 15_000);
  const heat = useData<Heat>("/heat", 30_000);
  // #/duplicates is a page of its own; any other #section is a part of the dashboard.
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    let page = location.hash.split("?")[0];
    const changed = () => {
      setHash(location.hash);
      // A new page starts at its top; the same page with other filters (#/photos?…) stays where it is.
      const now = location.hash.split("?")[0];
      if (location.hash.startsWith("#/") && now !== page) window.scrollTo(0, 0);
      page = now;
      if (location.hash.startsWith("#/")) return;
      requestAnimationFrame(() => document.getElementById(location.hash.slice(1))?.scrollIntoView());
    };
    window.addEventListener("hashchange", changed);
    return () => window.removeEventListener("hashchange", changed);
  }, []);
  if (hash.startsWith("#/photos")) {
    return (
      <>
        <Header me={me} job={job.data} heat={heat.data} p={p} onSignedOut={onSignedOut} />
        <Page fallback={PAGE_WAIT}><PhotosPage path={hash} /></Page>
      </>
    );
  }
  if (hash.startsWith("#/my-places")) {
    return (
      <>
        <Header me={me} job={job.data} heat={heat.data} p={p} onSignedOut={onSignedOut} />
        <Page fallback={PAGE_WAIT}><MyPlacesPage dark={dark} p={p} tab={hash.includes("tab=found") ? "found" : hash.includes("tab=homes") ? "homes" : "mine"} /></Page>
      </>
    );
  }
  if (hash.startsWith("#/devices/")) {
    return (
      <>
        <Header me={me} job={job.data} heat={heat.data} p={p} onSignedOut={onSignedOut} />
        <Page fallback={PAGE_WAIT}><DevicePage path={hash} /></Page>
      </>
    );
  }
  if (hash.startsWith("#/people")) {
    return (
      <>
        <Header me={me} job={job.data} heat={heat.data} p={p} onSignedOut={onSignedOut} />
        <Page fallback={PAGE_WAIT}><PeoplePage path={hash} /></Page>
      </>
    );
  }
  if (hash.startsWith("#/circles")) {
    const one = Number(hash.split("/")[2]);
    const admin = me.permissions.includes("admin");
    return (
      <>
        <Header me={me} job={job.data} heat={heat.data} p={p} onSignedOut={onSignedOut} />
        <Page fallback={PAGE_WAIT}>{one ? <CirclePage key={one} id={one} admin={admin} /> : <OrganizationsPage admin={admin} />}</Page>
      </>
    );
  }
  if (hash.startsWith("#/places")) {
    return (
      <>
        <Header me={me} job={job.data} heat={heat.data} p={p} onSignedOut={onSignedOut} />
        <Page fallback={PAGE_WAIT}><PlacesPage path={hash} /></Page>
      </>
    );
  }
  if (hash.startsWith("#/tree")) {
    return (
      <>
        <Header me={me} job={job.data} heat={heat.data} p={p} onSignedOut={onSignedOut} />
        <Page fallback={<main className="wrap"><Skeleton height={560} /></main>}><FamilyPage path={hash} /></Page>
      </>
    );
  }
  if (hash.startsWith("#/todo")) {
    return (
      <>
        <Header me={me} job={job.data} heat={heat.data} p={p} onSignedOut={onSignedOut} />
        <Page fallback={PAGE_WAIT}><TodoPage /></Page>
      </>
    );
  }
  if (hash.startsWith("#/events")) {
    return (
      <>
        <Header me={me} job={job.data} heat={heat.data} p={p} onSignedOut={onSignedOut} />
        <Page fallback={PAGE_WAIT}><EventsPage hash={hash} dark={dark} p={p} /></Page>
      </>
    );
  }
  if (hash.startsWith("#/write")) {
    return (
      <>
        <Header me={me} job={job.data} heat={heat.data} p={p} onSignedOut={onSignedOut} />
        <Page fallback={PAGE_WAIT}><WritePage /></Page>
      </>
    );
  }
  if (hash.startsWith("#/fill")) {
    return (
      <>
        <Header me={me} job={job.data} heat={heat.data} p={p} onSignedOut={onSignedOut} />
        <Page fallback={PAGE_WAIT}><FillPage dark={dark} p={p} tab={hash.includes("tab=places") ? "places" : hash.includes("tab=folders") ? "folders" : "dates"} /></Page>
      </>
    );
  }
  if (hash === "#/trash") {
    return (
      <>
        <Header me={me} job={job.data} heat={heat.data} p={p} onSignedOut={onSignedOut} />
        <Page fallback={PAGE_WAIT}><TrashPage /></Page>
      </>
    );
  }
  if (hash === "#/duplicates" || hash.startsWith("#/duplicates?")) {
    return (
      <>
        <Header me={me} job={job.data} heat={heat.data} p={p} onSignedOut={onSignedOut} />
        <Page fallback={PAGE_WAIT}><Duplicates key={hash} first={new URLSearchParams(hash.split("?")[1] ?? "").get("tab") ?? undefined} /></Page>
      </>
    );
  }
  return (
    <>
      <Header me={me} job={job.data} heat={heat.data} p={p} onSignedOut={onSignedOut} />
      <main className="wrap">
        <JobStrip job={job.data} heat={heat.data} />
        {overview.error && <Problem text={overview.error} />}
        <Totals o={overview.data} />
        <TodoNext />
        <ThisDay />
        <Coverage rings={coverage.data} total={overview.data?.files ?? 0} p={p} />
        <Later id="map" height={620}><MapCard p={p} dark={dark} /></Later>
        <Later id="time" height={520}><TimelineCard p={p} /></Later>
        <Later height={320}><CalendarCard p={p} /></Later>
        <Later height={420}><FormatsCard p={p} /></Later>
        <Later height={420}><FoldersCard p={p} /></Later>
        <Later height={420}><CamerasCard p={p} /></Later>
        <Later height={360}><People /></Later>
        <Later id="health" height={300}><HealthCard /></Later>
        <p className="note">Numbers are worked out from the index at most once a minute. Place names © GeoNames (CC BY 4.0); map © OpenStreetMap contributors, Protomaps.</p>
      </main>
    </>
  );
}
