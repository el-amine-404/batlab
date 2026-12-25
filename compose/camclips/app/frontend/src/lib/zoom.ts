/**
 * Zooming into a picture. The gestures and the movement are react-zoom-pan-pinch's
 * (Stage.tsx); this says where it is, for the slider, the keyboard and the small map.
 */
import type { ReactZoomPanPinchRef } from "react-zoom-pan-pinch";

export const MAX_ZOOM = 30;
export const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const GLIDE = calm ? 0 : 220;

export class Zoom {
  /** Where it is going, when it glides. */
  private aim: number | null = null;

  constructor(private pane: HTMLElement, private lib: ReactZoomPanPinchRef) {}

  get k(): number {
    return this.lib.instance.state.scale;
  }

  get target(): number {
    return this.aim ?? this.k;
  }

  /** Glides to a zoom, holding a point of the window still; the middle of the picture by default. */
  glide(k: number, clientX?: number, clientY?: number): void {
    const to = Math.min(MAX_ZOOM, Math.max(1, k));
    const r = this.pane.getBoundingClientRect();
    this.aim = to;
    const there = to === 1 ? this.lib.centerView(1, GLIDE, "easeOut")
                           : this.lib.zoomToPoint(to, clientX ?? r.x + r.width / 2, clientY ?? r.y + r.height / 2, GLIDE, "easeOut");
    void there.then(() => {
      if (this.aim === to) this.aim = null;
    });
  }

  /** The whole picture, at once. */
  reset(): void {
    this.aim = null;
    void this.lib.centerView(1, 0);
  }

  /** What part of the picture is in the pane, 0 to 1, for the small map. */
  seen() {
    const { scale, positionX, positionY } = this.lib.instance.state;
    const picture = this.lib.instance.contentComponent;
    const w = (picture?.offsetWidth || 1) * scale;
    const h = (picture?.offsetHeight || 1) * scale;
    return {
      left: Math.max(0, -positionX / w), top: Math.max(0, -positionY / h),
      width: Math.min(1, this.pane.clientWidth / w), height: Math.min(1, this.pane.clientHeight / h),
    };
  }

  /** Centres the pane on a point of the picture, 0 to 1. */
  centre(px: number, py: number): void {
    const { scale } = this.lib.instance.state;
    const picture = this.lib.instance.contentComponent;
    if (!picture) return;
    const place = (at: number, size: number, room: number) =>
      size <= room ? (room - size) / 2 : Math.min(0, Math.max(room - size, room / 2 - at * size));
    void this.lib.setTransform(place(px, picture.offsetWidth * scale, this.pane.clientWidth),
                               place(py, picture.offsetHeight * scale, this.pane.clientHeight), scale, 0);
  }
}
