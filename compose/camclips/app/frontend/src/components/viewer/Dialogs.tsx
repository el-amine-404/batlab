/** The windows over the page: the calendar, a photo to save, the details, the keyboard. */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronLeft, ChevronRight, Loader2, LogOut } from "lucide-react";
import { type CSSProperties, useState } from "react";
import { toast } from "sonner";

import { api, errorText, type Device, type Overview, type PhotoQuality, type Timeline, urls } from "@/lib/api";
import { signOut, useMe } from "@/lib/auth";
import { type CameraFormat, photoMb, readyShare } from "@/lib/formats";
import { keys } from "@/lib/queries";
import { fromMs, wallMs } from "@/lib/time";
import { DAY, useView, type View } from "@/lib/view";
import { formatBytes } from "@/lib/utils";

import { Choices, dayText, Icon, Modal, NAMED_NOTE, Seg, sizeText, Switch, timeText } from "./parts";

const MONTHS = "January February March April May June July August September October November December".split(" ");

export function Calendar({ view, onClose }: { view: View; onClose: () => void }) {
  const { t, cam } = view.state;
  const line = view.timeline(cam);
  const selected = fromMs(t).slice(0, 10);
  const days = new Map((line?.days ?? []).map((d) => [d.date, d]));
  const dates = [...days.keys()];
  const first = dates[0] ?? selected;
  const last = dates.at(-1) ?? selected;
  const [month, setMonth] = useState(selected.slice(0, 7));
  const [months, setMonths] = useState(false);
  const [year, number] = month.split("-").map(Number);
  const move = (by: number) => setMonth(new Date(Date.UTC(year, number - 1 + by, 1)).toISOString().slice(0, 7));
  const many = new Date(Date.UTC(year, number, 0)).getUTCDate();
  const before = (new Date(Date.UTC(year, number - 1, 1)).getUTCDay() + 6) % 7;
  const pick = (date: string) => {
    onClose();
    view.jump(wallMs(`${date}T00:00:00`) + (t % DAY));
  };
  const text = (date: string) => `${Number(date.slice(8))} ${MONTHS[Number(date.slice(5, 7)) - 1].slice(0, 3)}`;
  return (
    <Modal title={`${dates.length} days recorded`} className="cald" onClose={onClose}>
      <p className="sub">{text(first)} to {text(last)} {last.slice(0, 4)}</p>
      {months ? (
        <>
          <div className="mo">
            <button type="button" className="ic" aria-label="Year before" disabled={year <= Number(first.slice(0, 4))} onClick={() => move(-12)}><Icon of={ChevronLeft} /></button>
            <button type="button" onClick={() => setMonths(false)}>{year}</button>
            <button type="button" className="ic" aria-label="Year after" disabled={year >= Number(last.slice(0, 4))} onClick={() => move(12)}><Icon of={ChevronRight} /></button>
          </div>
          <div className="g3">
            {MONTHS.map((name, n) => {
              const key = `${year}-${String(n + 1).padStart(2, "0")}`;
              return <button key={name} type="button" disabled={key < first.slice(0, 7) || key > last.slice(0, 7)} aria-pressed={key === month}
                             onClick={() => { setMonth(key); setMonths(false); }}>{name.slice(0, 3)}</button>;
            })}
          </div>
        </>
      ) : (
        <>
          <div className="mo">
            <button type="button" className="ic" aria-label="Month before" disabled={month <= first.slice(0, 7)} onClick={() => move(-1)}><Icon of={ChevronLeft} /></button>
            <button type="button" onClick={() => setMonths(true)}>{MONTHS[number - 1]} {year}<Icon of={ChevronDown} /></button>
            <button type="button" className="ic" aria-label="Month after" disabled={month >= last.slice(0, 7)} onClick={() => move(1)}><Icon of={ChevronRight} /></button>
          </div>
          <div className="g7">
            {["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"].map((d) => <small key={d}>{d}</small>)}
            {Array.from({ length: before }, (_, n) => <i key={n} />)}
            {Array.from({ length: many }, (_, n) => {
              const date = `${month}-${String(n + 1).padStart(2, "0")}`;
              const day = days.get(date);
              const ready = day?.recorded ? Math.floor((day.ready / day.recorded) * 100) : 0;
              return (
                <button key={date} type="button" className="day" style={{ "--p": `${ready}%` } as CSSProperties} disabled={!day?.recorded}
                        aria-pressed={date === selected} aria-label={`${n + 1} ${MONTHS[number - 1]}`}
                        data-tip={day?.recorded ? `Recorded. Photos ready: ${ready}%` : "Nothing recorded"} onClick={() => pick(date)}><s>{n + 1}</s></button>
              );
            })}
          </div>
          <p className="sub">Green ring: photos ready</p>
        </>
      )}
    </Modal>
  );
}

const PHOTO_ABOUT: [PhotoQuality, string, string][] = [
  ["full", "Full size", "JPEG, opens everywhere."],
  ["png", "Full size, PNG", "No loss from the conversion, but a much bigger file."],
  ["hd", "HD", "1920 x 1080, JPEG."],
  ["sd", "SD", "640 x 360, JPEG. Smallest file."],
];

export function SavePhoto({ view, formats, onClose }: { view: View; formats: CameraFormat[]; onClose: () => void }) {
  // The moment when it was opened: the picture behind may go on.
  const [t] = useState(() => view.clamp(Math.floor(view.state.t / 1000) * 1000));
  const [cam, setCam] = useState(view.state.cam);
  const [quality, setQuality] = useState<PhotoQuality>("full");
  const [seen, setSeen] = useState<"loading" | "ok" | "bad">("loading");
  const named = useView(view, (s) => s.named);
  const chosen = cam === 2 ? view.cameras.map((_, n) => n) : [cam];
  const at = fromMs(t);
  const save = useMutation({
    mutationFn: async () => {
      for (const n of chosen) {
        const response = await fetch(urls.photo(view.cameras[n].id, at, quality, named));
        if (!response.ok) throw new Error(((await response.json().catch(() => null)) as { detail?: string } | null)?.detail ?? "The DVR didn't send the photo.");
        const name = /filename="([^"]+)"/.exec(response.headers.get("content-disposition") ?? "")?.[1] ?? "photo.jpg";
        const link = document.createElement("a");
        link.href = URL.createObjectURL(await response.blob());
        link.download = chosen.length > 1 && !named ? name.replace(".", `-${n + 1}.`) : name;
        link.click();
        window.setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
      }
    },
    onSuccess: onClose,
    onError: (error) => toast.error(errorText(error, "Couldn't save the photo.")),
  });
  return (
    <Modal title="Save photo" className="phd" onClose={onClose}>
      <div className="phi">
        <img key={chosen[0]} src={urls.frame(view.cameras[chosen[0]].id, at)} alt="" onLoad={() => setSeen("ok")} onError={() => setSeen("bad")} />
        {seen !== "ok" && <span role="status">{seen === "bad" ? "The DVR didn't send this picture" : "Loading"}</span>}
      </div>
      <Seg label="Camera" names={[...view.cameras.map((c) => c.name), "Both"]} value={cam} onChange={(n) => { setSeen("loading"); setCam(n); if (n === 2 && chosen[0] === 0) setSeen("ok"); }} />
      <p className="sub">{dayText(t)}, {timeText(t)}</p>
      <Choices name="pq" label="Quality" value={quality} onChange={(v) => setQuality(v as PhotoQuality)}
               choices={PHOTO_ABOUT.map(([value, name, about], n) => ({
                 value, name, about, aside: n < 2 ? chosen.map((c) => formats[c].size).join(" and ") : undefined,
                 size: sizeText(chosen.reduce((sum, c) => sum + photoMb(value, view.cameras[c].id), 0)),
               }))} />
      <Switch label="Add date, time and camera name" on={named} onChange={(on) => view.set({ named: on })} />
      <p className="sub">{NAMED_NOTE(named)}</p>
      <button type="button" className="go" disabled={save.isPending} onClick={() => save.mutate()}>
        {save.isPending && <Loader2 className="i animate-spin" />}{chosen.length > 1 ? `Save ${chosen.length} photos` : "Save photo"}
      </button>
    </Modal>
  );
}

function Table({ title, head, rows }: { title: string; head?: string[]; rows: React.ReactNode[][] }) {
  return (
    <>
      <h3>{title}</h3>
      <table>
        {head && <thead><tr>{head.map((h, n) => <th key={n}>{h}</th>)}</tr></thead>}
        <tbody>{rows.map((r, n) => <tr key={n}>{r.map((c, k) => <td key={k}>{c}</td>)}</tr>)}</tbody>
      </table>
    </>
  );
}

/** The DVR doesn't know what cameras are plugged in: the person writes it down once. */
function Model({ camera, model }: { camera: string; model: string }) {
  const client = useQueryClient();
  const [text, setText] = useState(model);
  const save = useMutation({
    mutationFn: () => api.setModel(camera, text.trim()),
    onSuccess: () => void client.invalidateQueries({ queryKey: keys.device }),
    onError: (error) => toast.error(errorText(error, "Couldn't save the model.")),
  });
  return (
    <form className="model" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      <input value={text} maxLength={60} placeholder="Type it here" aria-label="Camera model" onChange={(e) => setText(e.target.value)} />
      {text.trim() !== model && <button type="submit" disabled={save.isPending}>Save</button>}
    </form>
  );
}

const WAITING = {
  watching: "Paused while a recording plays, HD live is on, or a video is made. It goes on by itself.",
  hot: "Paused: the server is hot",
  done: "Up to date",
} as const;

export function Details({ view, device, error, overview, timeline, onClose }: {
  view: View;
  device: Device | undefined;
  error: unknown;
  overview: Overview;
  timeline: Timeline | undefined;
  onClose: () => void;
}) {
  const me = useMe();
  const { moving, live, quality, t } = view.state;
  const visible = view.visible();
  const codec = (c: string) => c || "?";
  const seen = visible.map((n) => {
    const main = device?.cameras[view.cameras[n].id]?.main;
    if (!moving) return quality ? "The DVR's picture of this second" : "Saved photo, 640 x 360, 1 per second";
    const size = quality === 2 ? (main ? `${main.width} x ${main.height}` : "full size") : quality ? "1920 x 1080" : live ? "960 x 576" : "640 x 360";
    return `${size} video, H.264`;
  });
  const ready = visible.map((n) => {
    const day = view.timeline(n)?.days.find((d) => d.date === fromMs(t).slice(0, 10));
    return day?.recorded ? `${Math.floor((day.ready / day.recorded) * 100)}% of this day` : "Nothing recorded this day";
  });
  const days = timeline?.cameras.map((c) => c.days) ?? [];
  const longest = days.reduce((a, b) => (b.length > a.length ? b : a), []);
  const making = timeline?.preparing;
  const cameras = view.cameras.map((c) => device?.cameras[c.id]);
  const row = (name: string, of: (camera: NonNullable<(typeof cameras)[number]>) => React.ReactNode) => [name, ...cameras.map((c) => (c ? of(c) : "?"))];
  const clock = overview.dvr;
  return (
    <Modal title="Details" className="det" onClose={onClose}>
      <Table title="What you see now" head={["", ...visible.map((n) => view.cameras[n].name)]} rows={[["Picture", ...seen], ["Photos ready", ...ready]]} />
      {device ? (
        <>
          <Table title="Cameras" head={["", ...view.cameras.map((c) => c.name)]} rows={[
            row("Input on the DVR", (c) => `${c.input}, ${c.name}`),
            row("Size", (c) => `${c.main.width} x ${c.main.height} (${Math.round((c.main.width * c.main.height) / 1e6)} MP)`),
            row("Pictures per second", (c) => c.main.fps),
            row("Video", (c) => `${codec(c.main.codec)}, up to ${Math.round(c.main.kbits / 1024)} Mbit/s`),
            row("Substream", (c) => `${c.sub.width} x ${c.sub.height}, ${codec(c.sub.codec)}`),
            ["Model", ...view.cameras.map((c) => <Model key={`${c.id}${device.cameras[c.id]?.model}`} camera={c.id} model={device.cameras[c.id]?.model ?? ""} />)],
          ]} />
          <Table title="DVR" rows={[
            ["Model", `Hikvision ${device.model}`],
            ["Camera inputs", `${device.inputs}, ${device.inputs_used} used`],
            ["Firmware", device.firmware],
            ...device.disks.map((d) => ["Disk", `${(d.megabytes / 953_674).toFixed(1).replace(".0", "")} TB, ${d.status === "ok" ? "healthy" : d.status}. The oldest day is replaced when it is full.`]),
            ["Recorded", longest.length ? `${longest.length} days, since ${dayText(wallMs(`${longest[0].date}T00:00:00`))} ${longest[0].date.slice(0, 4)}` : "?"],
            ["Clock", clock.in_step === false ? `${clock.clock}, Morocco is ${clock.home}. This page corrects it${clock.syncing ? ", and camclips tries to set the DVR right" : ""}.` : "The same as Morocco"],
          ]} />
        </>
      ) : <p className="sub" role="status">{error ? errorText(error, "The DVR doesn't answer.") : "Asking the DVR"}</p>}
      <Table title="Photos for the timeline" rows={[
        ["Ready", `${Math.floor(readyShare(timeline?.cameras ?? []) * 100)}% of all days${device ? `, ${formatBytes(device.photos_bytes)}` : ""}`],
        ["Now", making?.waiting ? WAITING[making.waiting] : making?.camera ? `Making ${view.cameras.find((c) => c.id === making.camera)?.name}, ${making.since ? `${dayText(wallMs(making.since))} ${making.since.slice(11, 16)}` : ""}`
          : "Starting"],
        ["Green line", "Photos ready: dragging is instant"],
        ["Grey line", "Recorded. A photo takes about 2 seconds."],
      ]} />
      <Table title="This page" rows={[
        ["Version", `camclips ${overview.version}`],
        ["Signed in as", <span key="me" className="me">{me.name}<button type="button" onClick={() => void signOut()}><Icon of={LogOut} />Sign out</button></span>],
      ]} />
    </Modal>
  );
}

const KEYS: [string, string][] = [
  ["Space or click picture", "Play or pause"], ["Wheel, double click", "Zoom into the picture"], ["Z", "Whole picture again"], ["← →", "1 second"],
  ["Shift + ← →", "1 minute"], ["1 2 3 4", "Speed 1x, 8x, 30x, 60x"], ["S / H / U", "SD, HD or full size"], ["L", "Live"], ["+ −", "Zoom the timeline"],
  ["C", "Add a video part here"], ["I / O", "Part starts or ends at the red line"], ["P", "Save photo"], ["B / F", "Both cameras, full screen"],
  ["R", "Recordings"],
];

export function Keyboard({ onClose }: { onClose: () => void }) {
  return (
    <Modal title="Keyboard and mouse" onClose={onClose}>
      <dl>{KEYS.map(([key, what]) => <div key={key}><dt>{key}</dt><dd>{what}</dd></div>)}</dl>
    </Modal>
  );
}
