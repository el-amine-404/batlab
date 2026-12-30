/** Picking many photos at once in a grid or a list, the ways a file manager does:
 *  - Ctrl/⌘+click adds or takes away one; Shift+click picks every one between the last picked and this one;
 *  - dragging with the mouse draws a box, and every photo it touches is picked (Alt+drag takes them away);
 *    the page scrolls when the pointer nears its top or bottom, so a box can span many screens;
 *  - the keyboard: the arrows go from photo to photo (up and down by rows), Space picks, Shift+arrow picks
 *    on the way, Ctrl+A picks every one shown;
 *  - on a phone: hold a photo to pick it, then slide the finger to pick every one between.
 * Each item of the box is an element with data-pick-id; its first button is what gets the keyboard's focus. */
import { useEffect, useRef } from "react";

export type Mods = { shift?: boolean; add?: boolean };
type Opts = {
  box: HTMLElement | null; // the grid or the list (a callback ref's element, so the gestures follow it)
  ids: number[];
  picked: Set<number>;
  setPicked: (next: Set<number>) => void;
  anchor: { current: number | null };
};

const EDGE = 64; // px from the screen's top or bottom where a box being drawn scrolls the page
const MOVED = 7; // px the mouse moves before a press becomes a box (else it is a click)
const HOLD_MS = 450;

function items(box: HTMLElement) {
  return [...box.querySelectorAll<HTMLElement>("[data-pick-id]")];
}
const idOf = (el: Element | null) => {
  const item = el?.closest<HTMLElement>("[data-pick-id]");
  return item ? Number(item.dataset.pickId) : null;
};

/** The ones between a and b in the order shown (both in). */
export function between(ids: number[], a: number, b: number) {
  const i = ids.indexOf(a), j = ids.indexOf(b);
  if (i < 0 || j < 0) return [b];
  return ids.slice(Math.min(i, j), Math.max(i, j) + 1);
}

/** The next item from `from` going that way: left and right in the order shown, up and down to the nearest one in
 * the row above or below (by where they are drawn, so it works for any number of columns, and for a list). */
function step(box: HTMLElement, from: HTMLElement, key: string) {
  const all = items(box);
  const i = all.indexOf(from);
  if (key === "ArrowRight") return all[i + 1] ?? null;
  if (key === "ArrowLeft") return all[i - 1] ?? null;
  if (key === "Home") return all[0] ?? null;
  if (key === "End") return all[all.length - 1] ?? null;
  const r = from.getBoundingClientRect();
  const down = key === "ArrowDown";
  const rows = all.map((el) => ({ el, r: el.getBoundingClientRect() })).filter((x) => (down ? x.r.top > r.top + 4 : x.r.top < r.top - 4));
  if (!rows.length) return null;
  const rowTop = down ? Math.min(...rows.map((x) => x.r.top)) : Math.max(...rows.map((x) => x.r.top));
  const centre = r.left + r.width / 2;
  return rows.filter((x) => Math.abs(x.r.top - rowTop) < 4)
    .sort((a, b) => Math.abs(a.r.left + a.r.width / 2 - centre) - Math.abs(b.r.left + b.r.width / 2 - centre))[0]?.el ?? null;
}

function focusItem(el: HTMLElement) {
  (el.matches("[tabindex]") ? el : el.querySelector<HTMLElement>(".photo-cell, button") ?? el).focus({ preventScroll: true });
  el.scrollIntoView({ block: "nearest" });
}

/** One click after a box was drawn is not a click (it would open the photo the mouse was let go on). */
function swallowNextClick() {
  const stop = (e: MouseEvent) => { e.stopPropagation(); e.preventDefault(); };
  window.addEventListener("click", stop, { capture: true, once: true });
  window.setTimeout(() => window.removeEventListener("click", stop, { capture: true }), 400);
}

export function usePickGestures({ box, ids, picked, setPicked, anchor }: Opts) {
  const now = useRef({ ids, picked, setPicked });
  now.current = { ids, picked, setPicked };

  // A click with Ctrl/⌘ or Shift (the cards call this).
  const pick = (id: number, mods: Mods = {}) => {
    const { ids: all, picked: had, setPicked: put } = now.current;
    const next = new Set(had);
    if (mods.shift && anchor.current !== null) {
      const on = !had.has(id) || !had.has(anchor.current);
      for (const x of between(all, anchor.current, id)) { if (on) next.add(x); else next.delete(x); }
    } else if (next.has(id)) next.delete(id);
    else next.add(id);
    anchor.current = id;
    put(next);
  };

  useEffect(() => {
    const el = box;
    if (!el) return;

    // ---- the keyboard
    let range: { from: number; base: Set<number> } | null = null; // a Shift+arrows range being made
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Shift" && !(e.shiftKey && e.key.startsWith("Arrow"))) range = null;
      const target = e.target as HTMLElement;
      if (target.closest("input, textarea, select")) return;
      const item = target.closest<HTMLElement>("[data-pick-id]");
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") {
        e.preventDefault();
        const { ids: all, picked: had, setPicked: put } = now.current;
        put(new Set([...had, ...all]));
        return;
      }
      if (!item) return;
      const id = Number(item.dataset.pickId);
      if (e.key === " ") {
        e.preventDefault();
        pick(id, { shift: e.shiftKey });
        return;
      }
      if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End"].includes(e.key)) return;
      const next = step(el, item, e.key);
      if (!next) return;
      e.preventDefault();
      focusItem(next);
      if (e.shiftKey) {
        // As in a file manager: the range runs from where Shift+arrows began to where the keyboard is now, so
        // going back takes off what going forward added (what was picked before the range stays).
        const to = Number(next.dataset.pickId);
        const { ids: all, picked: had, setPicked: put } = now.current;
        if (!range || range.from !== (anchor.current ?? id)) {
          const from = anchor.current ?? id;
          anchor.current = from;
          range = { from, base: new Set(had) };
        }
        put(new Set([...range.base, ...between(all, range.from, to)]));
      } else range = null;
    };

    // ---- a box drawn with the mouse
    let band: { x: number; y: number; base: Set<number>; off: boolean; shown: HTMLDivElement | null; lastY: number; lastX: number; raf: number } | null = null;
    const draw = () => {
      if (!band) return;
      const top = Math.min(band.y, band.lastY + window.scrollY), bottom = Math.max(band.y, band.lastY + window.scrollY);
      const left = Math.min(band.x, band.lastX), right = Math.max(band.x, band.lastX);
      if (!band.shown) {
        band.shown = document.createElement("div");
        band.shown.className = "pick-band";
        document.body.append(band.shown);
      }
      Object.assign(band.shown.style, { left: `${left}px`, top: `${top - window.scrollY}px`, width: `${right - left}px`, height: `${bottom - top}px` });
      const hit: number[] = [];
      for (const it of items(el)) {
        const r = it.getBoundingClientRect();
        const t = r.top + window.scrollY, b = r.bottom + window.scrollY;
        if (r.right >= left && r.left <= right && b >= top && t <= bottom) hit.push(Number(it.dataset.pickId));
      }
      const next = new Set(band.base);
      for (const x of hit) { if (band.off) next.delete(x); else next.add(x); }
      const had = now.current.picked;
      if (next.size !== had.size || [...next].some((x) => !had.has(x))) now.current.setPicked(next);
    };
    const scroll = () => {
      if (!band) return;
      const y = band.lastY;
      const by = y < EDGE ? -Math.ceil((EDGE - y) / 4) : y > window.innerHeight - EDGE ? Math.ceil((y - window.innerHeight + EDGE) / 4) : 0;
      if (by) { window.scrollBy(0, by); draw(); }
      band.raf = requestAnimationFrame(scroll);
    };
    const down = (e: PointerEvent) => {
      if (e.pointerType !== "mouse" || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey) return;
      if ((e.target as HTMLElement).closest(".pick-box, .open-box, .turn-box, input, select, a")) return;
      const start = { x: e.clientX, y: e.clientY + window.scrollY };
      const off = e.altKey;
      const move = (m: PointerEvent) => {
        if (!band) {
          if (Math.hypot(m.clientX - start.x, m.clientY + window.scrollY - start.y) < MOVED) return;
          band = { ...start, base: new Set(now.current.picked), off, shown: null, lastX: m.clientX, lastY: m.clientY, raf: 0 };
          document.body.classList.add("picking-band");
          band.raf = requestAnimationFrame(scroll);
        }
        band.lastX = m.clientX; band.lastY = m.clientY;
        draw();
      };
      const up = () => {
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", up);
        if (band) {
          cancelAnimationFrame(band.raf);
          band.shown?.remove();
          band = null;
          document.body.classList.remove("picking-band");
          swallowNextClick();
        }
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
    };

    // ---- a phone: hold one, then slide
    let hold: { timer: number; id: number; x: number; y: number; on: boolean; base: Set<number>; raf: number } | null = null;
    // The finger at the screen's top or bottom: the page scrolls, and what passes under it is picked.
    const slide = () => {
      if (!hold?.on) return;
      const y = hold.y;
      const by = y < EDGE ? -Math.ceil((EDGE - y) / 3) : y > window.innerHeight - EDGE ? Math.ceil((y - window.innerHeight + EDGE) / 3) : 0;
      if (by) { window.scrollBy(0, by); under(hold.x, hold.y); }
      hold.raf = requestAnimationFrame(slide);
    };
    const under = (x: number, y: number) => {
      if (!hold) return;
      const id = idOf(document.elementFromPoint(x, y));
      if (id === null) return;
      now.current.setPicked(new Set([...hold.base, ...between(now.current.ids, hold.id, id)]));
    };
    const touchStart = (e: TouchEvent) => {
      if (e.touches.length !== 1) { hold = null; return; }
      const id = idOf(e.target as Element);
      if (id === null || (e.target as HTMLElement).closest(".pick-box, .open-box, .turn-box")) return;
      const t = e.touches[0];
      const me = { timer: 0, id, x: t.clientX, y: t.clientY, on: false, base: new Set(now.current.picked), raf: 0 };
      me.timer = window.setTimeout(() => {
        me.on = true;
        me.base.add(id);
        anchor.current = id;
        now.current.setPicked(new Set(me.base));
        navigator.vibrate?.(12);
        me.raf = requestAnimationFrame(slide);
      }, HOLD_MS);
      hold = me;
    };
    const touchMove = (e: TouchEvent) => {
      if (!hold) return;
      const t = e.touches[0];
      if (!hold.on) {
        if (Math.hypot(t.clientX - hold.x, t.clientY - hold.y) > 10) { clearTimeout(hold.timer); hold = null; }
        return;
      }
      e.preventDefault(); // the finger picks; the page scrolls only at the screen's edge (slide)
      hold.x = t.clientX; hold.y = t.clientY;
      under(t.clientX, t.clientY);
    };
    const touchEnd = (e: TouchEvent) => {
      if (!hold) return;
      clearTimeout(hold.timer);
      cancelAnimationFrame(hold.raf);
      if (hold.on) { e.preventDefault(); swallowNextClick(); }
      hold = null;
    };
    const noDrag = (e: DragEvent) => e.preventDefault();
    // Space picks: a button would also be pressed (opened) when the key comes up.
    const keyUp = (e: KeyboardEvent) => { if (e.key === " " && (e.target as HTMLElement).closest("[data-pick-id]") && !(e.target as HTMLElement).closest("input")) e.preventDefault(); };

    el.addEventListener("keydown", key);
    el.addEventListener("keyup", keyUp);
    el.addEventListener("pointerdown", down);
    el.addEventListener("touchstart", touchStart, { passive: true });
    el.addEventListener("touchmove", touchMove, { passive: false });
    el.addEventListener("touchend", touchEnd);
    el.addEventListener("touchcancel", touchEnd);
    el.addEventListener("dragstart", noDrag);
    return () => {
      el.removeEventListener("keydown", key);
      el.removeEventListener("keyup", keyUp);
      el.removeEventListener("pointerdown", down);
      el.removeEventListener("touchstart", touchStart);
      el.removeEventListener("touchmove", touchMove);
      el.removeEventListener("touchend", touchEnd);
      el.removeEventListener("touchcancel", touchEnd);
      el.removeEventListener("dragstart", noDrag);
    };
  }, [box]); // eslint-disable-line react-hooks/exhaustive-deps

  return pick;
}
