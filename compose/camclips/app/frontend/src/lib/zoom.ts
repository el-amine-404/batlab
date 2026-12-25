/** Zooming into a picture: only a transform changes, so the graphics chip does the work. */
export const MAX_ZOOM = 30;
export const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export class Zoom {
  k = 1;
  x = 0;
  y = 0;
  private aim: { k: number; x: number; y: number } | null = null;

  constructor(private pane: HTMLElement, private lens: HTMLElement, private changed: () => void) {}

  /** The pane, and the 16:9 picture inside it. */
  box() {
    const W = this.pane.clientWidth;
    const H = this.pane.clientHeight;
    const w = Math.min(W, (H * 16) / 9);
    const h = (w * 9) / 16;
    return { W, H, w, h, ox: (W - w) / 2, oy: (H - h) / 2 };
  }

  /** Applies k, x, y, keeping the picture in the pane. */
  place(): void {
    const b = this.box();
    const fit = (at: number, off: number, size: number, room: number) =>
      size * this.k <= room ? (room - size * this.k) / 2 - off * this.k : Math.min(-off * this.k, Math.max(room - (off + size) * this.k, at));
    if (this.k <= 1.0005) {
      this.k = 1;
      this.x = this.y = 0;
    } else {
      this.x = fit(this.x, b.ox, b.w, b.W);
      this.y = fit(this.y, b.oy, b.h, b.H);
    }
    this.lens.style.transform = this.k === 1 ? "" : `translate(${this.x}px,${this.y}px) scale(${this.k})`;
    this.changed();
  }

  at(k: number, x: number, y: number): void {
    const to = Math.min(MAX_ZOOM, Math.max(1, k));
    this.x = x - ((x - this.x) * to) / this.k;
    this.y = y - ((y - this.y) * to) / this.k;
    this.k = to;
    this.place();
  }

  /** Where it is going, when it glides. */
  get target(): number {
    return this.aim?.k ?? this.k;
  }

  halt(): void {
    this.aim = null;
  }

  /** Glides to a zoom, holding the point (x, y) of the pane still; the middle by default. */
  glide(k: number, x?: number, y?: number): void {
    const b = this.box();
    const aim = { k: Math.min(MAX_ZOOM, Math.max(1, k)), x: x ?? b.W / 2, y: y ?? b.H / 2 };
    if (calm) return this.at(aim.k, aim.x, aim.y);
    const running = this.aim !== null;
    this.aim = aim;
    if (running) return;
    const frame = () => {
      const g = this.aim;
      if (!g) return;
      const d = Math.log(g.k / this.k);
      if (Math.abs(d) < 0.002) {
        this.aim = null;
        this.at(g.k, g.x, g.y);
        return;
      }
      this.at(this.k * Math.exp(d * 0.2), g.x, g.y);
      requestAnimationFrame(frame);
    };
    requestAnimationFrame(frame);
  }

  /** What part of the picture is in the pane, 0 to 1, for the small map. */
  seen() {
    const b = this.box();
    const w = b.w * this.k;
    const h = b.h * this.k;
    return {
      left: Math.max(0, -(this.x + b.ox * this.k) / w), top: Math.max(0, -(this.y + b.oy * this.k) / h),
      width: Math.min(1, b.W / w), height: Math.min(1, b.H / h),
    };
  }

  /** Centres the pane on a point of the picture, 0 to 1. */
  centre(px: number, py: number): void {
    const b = this.box();
    this.x = b.W / 2 - (b.ox + px * b.w) * this.k;
    this.y = b.H / 2 - (b.oy + py * b.h) * this.k;
    this.place();
  }

  /** Wheel, pinch, drag and taps on the pane. */
  gestures(calls: { focus: () => boolean; tap: () => void }): () => void {
    const { pane } = this;
    const fingers = new Map<number, [number, number]>();
    let had = false;
    let from: { x: number; y: number; k: number; mid: [number, number]; spread: number } | null = null;
    let tap = 0;
    let moved = 0;
    let queued = 0;
    const at = (e: MouseEvent): [number, number] => {
      const r = pane.getBoundingClientRect();
      return [e.clientX - r.x, e.clientY - r.y];
    };
    const measure = () => {
      const [a, b] = [...fingers.values()];
      return b ? { mid: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2] as [number, number], spread: Math.hypot(a[0] - b[0], a[1] - b[1]) }
               : { mid: a, spread: 0 };
    };
    const start = () => {
      from = fingers.size ? { x: this.x, y: this.y, k: this.k, ...measure() } : null;
    };
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      calls.focus();
      const [x, y] = at(e);
      this.glide(this.target * Math.exp(-e.deltaY * (e.deltaMode ? 0.05 : 0.0022)), x, y);
    };
    const down = (e: PointerEvent) => {
      if (e.button) return;
      this.halt();
      had = calls.focus();
      try {
        pane.setPointerCapture(e.pointerId);
      } catch {
        // the finger is gone already
      }
      if (!fingers.size) moved = 0;
      fingers.set(e.pointerId, at(e));
      start();
    };
    const move = (e: PointerEvent) => {
      if (!fingers.has(e.pointerId)) return;
      fingers.set(e.pointerId, at(e));
      if (queued) return;
      queued = requestAnimationFrame(() => {
        queued = 0;
        if (!from || !fingers.size) return;
        const { mid, spread } = measure();
        const dx = mid[0] - from.mid[0];
        const dy = mid[1] - from.mid[1];
        if (from.spread && spread) {
          moved = 99;
          this.k = Math.min(MAX_ZOOM, Math.max(1, (from.k * spread) / from.spread));
          this.x = mid[0] - ((from.mid[0] - from.x) * this.k) / from.k;
          this.y = mid[1] - ((from.mid[1] - from.y) * this.k) / from.k;
          this.place();
        } else {
          moved = Math.max(moved, Math.hypot(dx, dy));
          if (this.k > 1) {
            this.x = from.x + dx;
            this.y = from.y + dy;
            this.place();
          }
        }
      });
    };
    const up = (e: PointerEvent) => {
      if (!fingers.delete(e.pointerId)) return;
      const pinched = from?.spread;
      start();
      if (e.type !== "pointerup" || fingers.size || moved > 6 || pinched) return;
      const [x, y] = at(e);
      if (tap) {
        window.clearTimeout(tap);
        tap = 0;
        this.glide(this.k > 1 ? 1 : 3, x, y);
      } else {
        const other = had; // the first tap on the other camera only chooses it
        tap = window.setTimeout(() => {
          tap = 0;
          if (!other) calls.tap();
        }, 240);
      }
    };
    pane.addEventListener("wheel", wheel, { passive: false });
    pane.addEventListener("pointerdown", down);
    pane.addEventListener("pointermove", move);
    pane.addEventListener("pointerup", up);
    pane.addEventListener("pointercancel", up);
    return () => {
      window.clearTimeout(tap);
      cancelAnimationFrame(queued);
      pane.removeEventListener("wheel", wheel);
      pane.removeEventListener("pointerdown", down);
      pane.removeEventListener("pointermove", move);
      pane.removeEventListener("pointerup", up);
      pane.removeEventListener("pointercancel", up);
    };
  }
}
