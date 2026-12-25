/**
 * The timeline of a camera: photos, what is ready and what was recorded, the
 * parts being saved, and the red line. Drag it, tap it, wheel or pinch it.
 */
import { Cctv } from "lucide-react";
import { type RefObject, useEffect, useRef } from "react";

import type { Tile } from "@/lib/photos";
import { DAY, type Edge, type Part, useView, type View } from "@/lib/view";
import { calm } from "@/lib/zoom";

import { dayText, Icon, timeText } from "./parts";

const COLOURS = ["#5bb8ea", "#f2b84b", "#ea86cf", "#a79bff", "#58d3bf"];
export const colourOf = (part: Part) => COLOURS[part.id % COLOURS.length];
/** How far apart photos and hours may be, ms. */
const STEPS = [1, 2, 5, 10, 20, 30, 60, 120, 300, 600, 1200, 1800, 3600, 7200, 14400, 21600, 43200, 86400, 172800, 604800, 1209600].map((n) => n * 1000);
const stepFor = (least: number) => STEPS.find((s) => s >= least) ?? STEPS[STEPS.length - 1];
const laneHeight = () => (window.innerWidth < 900 ? 34 : 26);

class Track {
  private readonly fingers = new Map<number, number>();
  private readonly off: () => void;
  private queued = 0;
  private moving: { x: number; t: number; moved: number; spread: number; span: number } | null = null;
  private part: { index: number; edge: Edge; from: number } | null = null;

  constructor(private view: View, private cam: number, private canvas: HTMLCanvasElement) {
    canvas.addEventListener("pointerdown", this.down);
    canvas.addEventListener("pointermove", this.move);
    canvas.addEventListener("pointerup", this.up);
    canvas.addEventListener("pointercancel", this.up);
    canvas.addEventListener("wheel", this.wheel, { passive: false });
    const off = view.subscribe(() => this.paint());
    const size = new ResizeObserver(() => this.paint());
    size.observe(canvas);
    this.off = () => {
      off();
      size.disconnect();
      cancelAnimationFrame(this.queued);
      canvas.removeEventListener("pointerdown", this.down);
      canvas.removeEventListener("pointermove", this.move);
      canvas.removeEventListener("pointerup", this.up);
      canvas.removeEventListener("pointercancel", this.up);
      canvas.removeEventListener("wheel", this.wheel);
    };
    this.paint();
  }

  close(): void {
    this.off();
  }

  private paint(): void {
    this.queued ||= requestAnimationFrame(() => {
      this.queued = 0;
      this.draw();
    });
  }

  /** 0 while the red line is in the middle and time moves; 1 when everything is in sight and the line moves. */
  private get wide(): number {
    const total = this.view.now() - this.view.first;
    return Math.max(0, Math.min(1, (this.view.state.span - total / 2) / (total / 2)));
  }

  private get left(): number {
    const { t, span } = this.view.state;
    const total = this.view.now() - this.view.first;
    return (t - span / 2) * (1 - this.wide) + (this.view.first - (span - total) / 2) * this.wide;
  }

  private at(event: PointerEvent): number {
    return this.left + ((event.clientX - this.canvas.getBoundingClientRect().x) / this.canvas.clientWidth) * this.view.state.span;
  }

  /** Two tracks share the hours, written on the first. */
  private get top(): number {
    return this.view.state.two && this.cam > 0 ? 0 : 20;
  }

  private get height(): number {
    return this.view.state.two ? 50 : 63;
  }

  /** Parts at the same time go on separate lines. */
  private lanes(): { rows: { part: Part; index: number; lane: number }[]; many: number } {
    const { saving, parts, span } = this.view.state;
    const ends: number[] = [];
    const rows = !saving ? [] : parts.map((part, index) => ({ part, index }))
      .filter(({ part }) => part.cam === 2 || part.cam === this.cam)
      .sort((a, b) => a.part.a - b.part.a)
      .map((row) => {
        let lane = ends.findIndex((end) => end <= row.part.a);
        if (lane < 0) lane = ends.length;
        ends[lane] = row.part.b + span / 60;
        return { ...row, lane };
      });
    return { rows, many: ends.length };
  }

  private draw(): void {
    const { view, canvas, cam } = this;
    const c = canvas.getContext("2d");
    const w = canvas.clientWidth;
    if (!c || !w) return;
    const { t, span, part: chosen } = view.state;
    const top = this.top;
    const th = this.height;
    const lh = laneHeight();
    const lanes = this.lanes();
    const barY = top + th + 5;
    const laneY = barY + 10;
    const h = laneY + lanes.many * lh + (lanes.many ? 2 : 0);
    const ratio = window.devicePixelRatio || 1;
    const W = Math.round(w * ratio);
    const H = Math.round(h * ratio);
    if (canvas.width !== W || canvas.height !== H) {
      canvas.width = W;
      canvas.height = H;
      canvas.style.height = `${h}px`;
    }
    c.setTransform(ratio, 0, 0, ratio, 0, 0);
    c.clearRect(0, 0, w, h);
    const per = span / w;
    const from = this.left;
    const X = (ms: number) => (ms - from) / per;
    const recorded = view.recorded(cam);
    const newest = view.last;
    const tw = (th * 16) / 9;

    // The photos: each stands for the time under it.
    const step = stepFor(tw * 0.75 * per);
    for (let m = Math.floor(from / step) * step; m < from + span; m += step) {
      // The first moment of it that was recorded.
      const span_ = recorded.find(([, end]) => end * 1000 > m);
      if (!span_ || span_[0] * 1000 >= m + step || m > newest) continue;
      const second = Math.max(Math.floor(m / 1000), span_[0]);
      const x = X(m);
      const width = step / per;
      const tile: Tile | null = view.photos[cam].tile(second, step);
      c.save();
      c.beginPath();
      c.rect(x, top, width - 1.5, th);
      c.clip();
      if (tile) {
        const size = Math.max(width, tw);
        c.drawImage(tile.img, tile.x, tile.y, tile.w, tile.h, x + (width - size) / 2, top + (th - size * 0.5625) / 2, size, size * 0.5625);
      } else {
        c.fillStyle = "#1b1b1a";
        c.fillRect(x, top, width, th);
      }
      c.restore();
    }

    if (top) {
      c.fillStyle = "#a9a7a1";
      c.font = "12px 'Inter Variable', system-ui";
      c.textAlign = "center";
      const every = stepFor(72 * per);
      for (let m = Math.ceil(from / every) * every; m < from + span; m += every) {
        c.fillText(m % DAY ? timeText(m, every < 60_000) : dayText(m).slice(4), X(m), 13);
      }
    }
    const bar = (spans: [number, number][], colour: string) => {
      c.fillStyle = colour;
      for (const [start, end] of spans) {
        const l = Math.max(0, X(start * 1000));
        const r = Math.min(w, X(end * 1000));
        if (r > l) c.fillRect(l, barY, Math.max(1, r - l), 5);
      }
    };
    bar(recorded, "#6f6d68");
    bar(view.timeline(cam)?.ready ?? [], "#5fc48f");

    for (const { part, index, lane } of lanes.rows) {
      const l = X(part.a);
      const r = X(part.b);
      if (r < -40 || l > w + 40) continue;
      const y = laneY + lane * lh;
      const height = lh - 4;
      const width = Math.max(6, r - l);
      const colour = colourOf(part);
      if (index === chosen) {
        c.fillStyle = `${colour}55`;
        c.fillRect(l, top, width, th);
        c.fillStyle = colour;
        c.fillRect(l - 1, top, 2, th + 15);
        c.fillRect(r - 1, top, 2, th + 15);
      }
      c.fillStyle = colour;
      c.globalAlpha = index === chosen ? 1 : 0.6;
      c.beginPath();
      c.roundRect(l, y, width, height, 5);
      c.fill();
      c.globalAlpha = 1;
      c.fillStyle = "#121212";
      if (width > 26) {
        c.fillRect(l + 4, y + height / 2 - 5, 2, 10);
        c.fillRect(r - 6, y + height / 2 - 5, 2, 10);
      }
      c.font = "700 13px 'Inter Variable', system-ui";
      c.textAlign = "center";
      if (width > 44) {
        c.fillText(String(index + 1), (Math.max(l, 0) + Math.min(r, w)) / 2, y + height / 2 + 5);
      } else {
        c.fillStyle = colour;
        c.fillText(String(index + 1), r + 12, y + height / 2 + 5);
      }
    }

    const needle = X(t);
    c.fillStyle = "#ff6250";
    c.fillRect(needle - 1, top ? 14 : 0, 2, h);
    if (top) {
      c.beginPath();
      c.moveTo(needle - 7, 14);
      c.lineTo(needle + 7, 14);
      c.lineTo(needle, 22);
      c.fill();
    }
  }

  /** The part under a finger, and which end of it. */
  private hit(event: PointerEvent): { index: number; edge: Edge | "m"; from: number } | null {
    const y = event.clientY - this.canvas.getBoundingClientRect().y - (this.top + this.height + 15);
    if (y < 0) return null;
    const per = this.view.state.span / this.canvas.clientWidth;
    const reach = event.pointerType === "touch" ? 20 : 8;
    const lane = Math.floor(y / laneHeight());
    const at = this.at(event);
    let best: { index: number; edge: Edge | "m"; from: number; far: number } | null = null;
    for (const { part, index, lane: its } of this.lanes().rows) {
      if (its !== lane) continue;
      const toA = Math.abs(at - part.a) / per;
      const toB = Math.abs(at - part.b) / per;
      // On a short part both ends are near: outside it, the nearer; inside, the end.
      const short = (part.b - part.a) / per < reach * 3;
      const a = at <= part.a || !short ? toA : toA + 1;
      const near = a < toB ? { edge: "a" as const, far: a } : { edge: "b" as const, far: toB };
      if (near.far < reach && (!best || near.far < best.far)) best = { index, from: 0, ...near };
      else if (at > part.a && at < part.b && !best) best = { index, edge: "m", from: at - part.a, far: 99 };
    }
    return best;
  }

  private down = (event: PointerEvent): void => {
    if (event.button) return;
    try {
      this.canvas.setPointerCapture(event.pointerId);
    } catch {
      // the finger is gone already
    }
    this.view.focus(this.cam);
    this.fingers.set(event.pointerId, event.clientX);
    const hit = this.fingers.size === 1 ? this.hit(event) : null;
    if (hit) {
      this.part = { index: hit.index, edge: hit.edge === "m" ? "n" : hit.edge, from: hit.edge === "m" ? hit.from : -1 };
      this.view.set({ part: hit.index });
      return;
    }
    if (!this.moving) this.view.hold();
    const [a, b] = [...this.fingers.values()];
    this.moving = {
      x: event.clientX, t: this.view.state.t, moved: this.moving?.moved ?? 0, spread: b === undefined ? 0 : Math.abs(a - b), span: this.view.state.span,
    };
  };

  private move = (event: PointerEvent): void => {
    const { view, canvas } = this;
    if (!this.fingers.has(event.pointerId)) {
      const over = this.hit(event);
      canvas.style.cursor = over ? (over.edge === "m" ? "move" : "ew-resize") : "grab";
      return;
    }
    this.fingers.set(event.pointerId, event.clientX);
    if (this.part) {
      const { index, edge, from } = this.part;
      const to = Math.round((this.at(event) - Math.max(0, from)) / 1000) * 1000;
      if (from >= 0) view.movePart(index, to);
      else view.setEdge(index, edge, to);
      const part = view.state.parts[index];
      view.peek(edge === "b" ? part.b : part.a);
      return;
    }
    if (!this.moving) return;
    if (this.fingers.size > 1) {
      const [a, b] = [...this.fingers.values()];
      this.moving.moved = 99;
      if (this.moving.spread) view.setSpan((this.moving.span * this.moving.spread) / Math.max(20, Math.abs(a - b)));
      return;
    }
    this.moving.moved = Math.max(this.moving.moved, Math.abs(event.clientX - this.moving.x));
    if (this.moving.spread || this.moving.moved < 3) return;
    view.drag(this.wide > 0.5 ? this.at(event) : this.moving.t - ((event.clientX - this.moving.x) * view.state.span) / canvas.clientWidth);
  };

  private up = (event: PointerEvent): void => {
    if (!this.fingers.delete(event.pointerId)) return;
    if (this.part) {
      this.part = null;
      this.view.peek(null);
      return;
    }
    if (this.fingers.size || !this.moving) return;
    if (this.moving.moved < 4 && event.type === "pointerup") this.view.drag(this.at(event));
    this.moving = null;
    this.view.release();
  };

  private wheel = (event: WheelEvent): void => {
    event.preventDefault();
    this.view.scaleSpan(event.deltaY > 0 ? 1.25 : 0.8, calm);
  };
}

function TrackRow({ view, index }: { view: View; index: number }) {
  const canvas: RefObject<HTMLCanvasElement | null> = useRef(null);
  const two = useView(view, (s) => s.two);
  const focused = useView(view, (s) => s.cam === index);
  const hidden = !two && !focused;
  useEffect(() => {
    if (hidden) return;
    const track = new Track(view, index, canvas.current!);
    return () => track.close();
  }, [view, index, hidden]);
  return (
    <div className={`track${focused ? " f" : ""}`} hidden={hidden}>
      {two && <button type="button" onClick={() => view.focus(index)}><Icon of={Cctv} />{view.cameras[index].name}</button>}
      <canvas ref={canvas} aria-label={`${view.cameras[index].name} timeline`} />
    </div>
  );
}

export function Timeline({ view }: { view: View }) {
  return <>{view.cameras.map((c, n) => <TrackRow key={c.id} view={view} index={n} />)}</>;
}
