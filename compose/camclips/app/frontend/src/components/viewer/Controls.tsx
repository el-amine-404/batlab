/** Everything that acts on the picture, under it. */
import {
  CalendarDays, Camera, Check, ChevronDown, ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight, Clapperboard, ClockAlert, Link, Maximize,
  Minimize, MoveHorizontal, X, Zap, ZoomIn,
} from "lucide-react";
import { useState } from "react";

import type { Off } from "@/lib/api";
import type { CameraFormat } from "@/lib/formats";
import { toClipboard } from "@/lib/clipboard";
import { fromMs } from "@/lib/time";
import { useUsage } from "@/lib/usage";
import { DAY, SPEEDS, useView, type View } from "@/lib/view";
import { calm, MAX_ZOOM } from "@/lib/zoom";

import { Btn, dayText, Icon, Menu, timeText } from "./parts";

const SPEED_TEXT: Record<number, string> = { 1: "normal", 8: "1 hour in 7.5 min", 30: "1 hour in 2 min", 60: "1 hour in 1 min" };

/** The time printed on this picture isn't Morocco's: by how much. */
function Printed({ second, off }: { second: number; off: Off[] }) {
  const by = off.find(([from, to]) => from <= second && (to === null || second < to))?.[2];
  if (!by) return null;
  const minutes = Math.round(Math.abs(by) / 60);
  const size = [minutes >= 60 && `${Math.floor(minutes / 60)} h`, minutes % 60 && `${minutes % 60} min`].filter(Boolean).join(" ");
  return (
    <Menu className="offc" tip={`The time printed on the picture is ${size} ${by > 0 ? "ahead" : "behind"}`} button={<Icon of={ClockAlert} />}>
      {() => (
        <dl>
          <dt>Morocco time</dt><dd>{timeText(second * 1000)}</dd>
          <dt>Printed on the picture</dt><dd>{timeText((second + by) * 1000)}</dd>
          <dd className="why">The DVR's clock was {size} {by > 0 ? "ahead" : "behind"} then. The time on this page is right.</dd>
        </dl>
      )}
    </Menu>
  );
}

function When({ view, off, onDay }: { view: View; off: Off[]; onDay: () => void }) {
  const second = useView(view, (s) => Math.floor(s.t / 1000));
  const live = useView(view, (s) => s.live);
  const loading = useView(view, (s) => s.loading);
  const fetching = useView(view, (s) => s.fetching);
  const error = useView(view, (s) => s.error);
  return (
    <div className="when">
      <span className="now"><b>{timeText(second * 1000)}</b><Printed second={second} off={off} /></span>
      <span className={error ? "ld bad" : "ld"} role="status">{error || (loading ? `${live ? "Connecting" : "Loading"}, about 3 s` : fetching ? "Loading the photo" : "")}</span>
      <button type="button" className="dayb" data-tip="Choose a day" onClick={onDay}>
        <Icon of={CalendarDays} />{live && "Live, "}{dayText(second * 1000)} {fromMs(second * 1000).slice(0, 4)}
      </button>
    </div>
  );
}

function Play({ view }: { view: View }) {
  const playing = useView(view, (s) => s.playing);
  return (
    <button type="button" className={`play${playing ? " on" : ""}`} aria-label={playing ? "Pause" : "Play"} data-tip="Play or pause" onClick={view.toggle}>
      <svg className="pl" viewBox="0 0 24 24" aria-hidden><path d="M8 5.2v13.6a.8.8 0 0 0 1.2.7l11-6.8a.8.8 0 0 0 0-1.4l-11-6.8a.8.8 0 0 0-1.2.7z" /></svg>
      <svg className="pa" viewBox="0 0 24 24" aria-hidden><rect x="6" y="5" width="4.2" height="14" rx="1.2" /><rect x="13.8" y="5" width="4.2" height="14" rx="1.2" /></svg>
    </button>
  );
}

function QualityMenu({ view, formats }: { view: View; formats: CameraFormat[] }) {
  const quality = useView(view, (s) => s.quality);
  const two = useView(view, (s) => s.two);
  const cam = useView(view, (s) => s.cam);
  const live = useView(view, (s) => s.live);
  const full = two ? [...new Set(formats.map((f) => f.label))].join(" / ") : formats[cam].label;
  const names = ["SD", "HD", full];
  const about = [live ? "960 x 576, 50 MB/h" : "640 x 360, 140 MB/h", live ? "1920 x 1080, 0.3 GB/h" : "1920 x 1080, 1.2 GB/h",
                 two ? "full size of each camera" : `${formats[cam].size}, ${formats[cam].label === "4K" ? "0.7" : "1.6"} GB/h`];
  return (
    <Menu tip="Picture quality" button={<><span>{names[quality]}</span><Icon of={ChevronDown} /></>}>
      {(close) => names.map((name, n) => (
        <button key={n} type="button" aria-pressed={n === quality} onClick={() => { close(); view.setQuality(n); }}>{name}<small>{about[n]}</small></button>
      ))}
    </Menu>
  );
}

function SpeedMenu({ view }: { view: View }) {
  // The faster speeds are made of the photos: SD only.
  const only = useView(view, (s) => (s.live ? "not in live" : s.quality > 0 ? "SD only" : ""));
  const speed = useView(view, (s) => (s.live || s.quality > 0 ? 1 : s.speed));
  return (
    <Menu tip="Speed" button={<><Icon of={Zap} /><span className="val">{speed}x</span><Icon of={ChevronDown} /></>}>
      {(close) => SPEEDS.map((n) => (
        <button key={n} type="button" aria-pressed={n === speed} disabled={n > 1 && only !== ""} onClick={() => { close(); view.setSpeed(n); }}>
          {n}x<small>{(n > 1 && only) || SPEED_TEXT[n]}</small>
        </button>
      ))}
    </Menu>
  );
}

const zoomText = (k: number) => `${k < 9.95 ? k.toFixed(1).replace(".0", "") : Math.round(k)}x`;

function ZoomMenu({ view }: { view: View }) {
  const zoom = useView(view, (s) => s.zoom);
  // While the slider is held it is where the finger is, not where the glide has got to.
  const [held, setHeld] = useState<number | null>(null);
  return (
    <Menu className="mz" tip="Zoom. Or use the mouse wheel." button={<><Icon of={ZoomIn} /><span className="val">{zoomText(zoom)}</span><Icon of={ChevronDown} /></>}>
      {() => (
        <>
          <div><span>Zoom</span><b>{zoomText(zoom)}</b></div>
          <input type="range" min={0} max={100} step="any" aria-label="Zoom" value={held ?? (Math.log(zoom) / Math.log(MAX_ZOOM)) * 100}
                 onChange={(e) => { const at = Number(e.target.value); setHeld(at); view.zoomTo(MAX_ZOOM ** (at / 100)); }}
                 onPointerUp={() => setHeld(null)} onKeyUp={() => setHeld(null)} onBlur={() => setHeld(null)} />
          <button type="button" disabled={zoom === 1} onClick={() => view.zoomTo(1)}>Whole picture</button>
        </>
      )}
    </Menu>
  );
}

function CopyLink({ view }: { view: View }) {
  const [done, setDone] = useState<boolean | null>(null);
  const copy = async () => {
    const { cam, t } = view.state;
    const link = `${window.location.origin}/#cam=${view.cameras[cam].id}&t=${fromMs(Math.floor(t / 1000) * 1000)}`;
    setDone(await toClipboard(link).then(() => true, () => false));
    window.setTimeout(() => setDone(null), 1500);
  };
  return (
    <Btn className="ic" tip={done === null ? "Copy link to this second" : done ? "Link copied" : "Could not copy"} aria-label="Copy link" onClick={() => void copy()}>
      <Icon of={done === null ? Link : done ? Check : X} /><span>{done ? "Copied" : "Link"}</span>
    </Btn>
  );
}

export function Controls({ view, formats, off, onDay, onPhoto, onVideo }: {
  view: View;
  formats: CameraFormat[];
  off: Off[];
  onDay: () => void;
  onPhoto: () => void;
  onVideo: () => void;
}) {
  const loading = useView(view, (s) => s.loading || s.fetching);
  const saving = useView(view, (s) => s.saving);
  const full = useView(view, (s) => s.full);
  const step = (seconds: number) => view.jump(Math.floor(view.state.t / 1000) * 1000 + seconds * 1000);
  return (
    <div className="b">
      <div className={`load${loading ? " on" : ""}`}><i /></div>
      <div className="ctl">
        <When view={view} off={off} onDay={onDay} />
        <div className="move">
          <Btn tip="Back 1 minute" onClick={() => step(-60)}><Icon of={ChevronsLeft} />1 min</Btn>
          <Btn tip="Back 1 second" onClick={() => step(-1)}><Icon of={ChevronLeft} />1 s</Btn>
          <Play view={view} />
          <Btn tip="Forward 1 second" onClick={() => step(1)}>1 s<Icon of={ChevronRight} /></Btn>
          <Btn tip="Forward 1 minute" onClick={() => step(60)}>1 min<Icon of={ChevronsRight} /></Btn>
        </div>
        <div className="opt">
          <QualityMenu view={view} formats={formats} />
          <SpeedMenu view={view} />
          <ZoomMenu view={view} />
          <i className="sepr" />
          <div className="act">
            <Btn className="ic" tip="Save photo" onClick={onPhoto}><Icon of={Camera} /><span>Photo</span></Btn>
            <Btn className="ic" tip="Save video" on={saving} onClick={onVideo}><Icon of={Clapperboard} /><span>Video</span></Btn>
            <CopyLink view={view} />
          </div>
          <i className="sepr" />
          <Btn className="ic" tip={full ? "Leave full screen" : "Full screen"} onClick={() => view.setFull(!full)}><Icon of={full ? Minimize : Maximize} /></Btn>
        </div>
      </div>
    </div>
  );
}

/** What the timeline shows, and how much data the page uses. */
export function TimelineHead({ view }: { view: View }) {
  const span = useView(view, (s) => s.span);
  const { rate, used } = useUsage();
  const ranges: [string, number][] = [["All days", view.all], ["7 days", 7 * DAY], ["24 hours", DAY], ["6 hours", DAY / 4], ["1 hour", DAY / 24],
                                      ["10 minutes", 600_000], ["1 minute", 60_000]];
  const near = (ms: number) => Math.abs(ms / span - 1) < 0.02;
  const minutes = span / 60_000;
  const name = ranges.find(([, ms]) => near(ms))?.[0]
    ?? (minutes < 1 ? `${Math.round(minutes * 60)} seconds` : minutes < 90 ? `${Math.round(minutes)} minutes`
        : minutes < 2880 ? `${Math.round(minutes / 60)} hours` : `${Math.round(minutes / 1440)} days`);
  return (
    <div className="th">
      <Menu className="mr" tip="Time shown on the timeline" button={<><Icon of={MoveHorizontal} /><span>{name}</span><Icon of={ChevronDown} /></>}>
        {(close) => ranges.map(([text, ms]) => (
          <button key={text} type="button" aria-pressed={near(ms)} onClick={() => { close(); view.glideSpan(ms, calm); }}>{text}</button>
        ))}
      </Menu>
      <span className="use" data-tip="Data speed now, and total since you opened the page">
        <b>{rate >= 1000 ? `${(rate / 1000).toFixed(1)} Mbit/s` : `${Math.round(rate)} kbit/s`}</b>, {(used / 1e6).toFixed(1)} MB used
      </span>
    </div>
  );
}
