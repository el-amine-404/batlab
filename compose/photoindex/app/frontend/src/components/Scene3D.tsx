import { Pause, Play, RotateCcw } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

/** A face placed in front of the camera, from /files/{id}/scene: metres ahead, to the left and up from it. */
export type SceneFace = { id: number; name: string; box: number[]; distance: number; z: number; how: "eyes" | "face"; ahead: number; left: number; up: number };
/** The iPhone's depth image, small: centimetres along the camera's axis (0: none, the sky or too far). */
export type SceneDepth = { w: number; h: number; cm: number[]; scaled: "faces" | "phone"; scale: number; faces: number };
export type Posture = "standing" | "sitting";
/** Where the eyes are, above the ground: an adult standing, or sitting on a chair. */
export const EYES: Record<Posture, number> = { standing: 1.6, sitting: 1.2 };

type V = [number, number, number];
const rad = (d: number) => (d * Math.PI) / 180;
const near = (n: number) => (n < 10 ? n.toFixed(1).replace(/\.0$/, "") : String(Math.round(n)));
const add = (a: V, b: V): V => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
const sub = (a: V, b: V): V => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const mul = (a: V, k: number): V => [a[0] * k, a[1] * k, a[2] * k];
const dot = (a: V, b: V) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a: V, b: V): V => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const norm = (a: V): V => mul(a, 1 / (Math.hypot(...a) || 1));

/** A point the camera saw (x right, y down, z along its axis) in the room, from the camera: ahead (the way it
 * faced), left, up. As scene.place on lab2: the horizon's tilt turned back, then the camera's tilt. */
export function place(x: number, y: number, z: number, pitch: number, tilt: number): V {
  const t = rad(tilt);
  const xu = x * Math.cos(t) + y * Math.sin(t), yu = -x * Math.sin(t) + y * Math.cos(t);
  const p = rad(pitch);
  return [z * Math.cos(p) + yu * Math.sin(p), -xu, z * Math.sin(p) - yu * Math.cos(p)];
}

type View = { yaw: number; el: number; r: number; t: V };
type Person = { face: SceneFace; posture: Posture; label: string };

export type Scene3DProps = {
  fileId: number; height: number; pitch: number; tilt: number; tilted: boolean; front: boolean; direction: number | null;
  /** Of the picture as shown: its size and the focal length in pixels (null: guessed from a usual phone). */
  width: number; heightPx: number; focal: number; known: boolean;
  people: Person[]; depth: SceneDepth | null;
};

/** The scene in 3D, to turn round with a finger (or the mouse), pinch or scroll to come nearer: the ground in
 * squares of 1 m, the one holding the camera, the camera's view as a pyramid and the ground it saw, the people
 * where their faces say, each with how far, and the photo: flat at their distance, or for an iPhone photo with
 * a depth image, as points each at its own distance. It turns by itself until touched. */
export function Scene3D(props: Scene3DProps) {
  const { fileId, height: h, pitch, tilt, tilted, front, direction, width: W, heightPx: H, focal: F, known, people, depth } = props;
  const canvas = useRef<HTMLCanvasElement>(null);
  const reduced = typeof matchMedia !== "undefined" && matchMedia("(prefers-reduced-motion: reduce)").matches;
  const [spin, setSpin] = useState(!reduced);
  const [showPoints, setShowPoints] = useState(true);
  const [image, setImage] = useState<HTMLImageElement | null>(null);
  // A point tapped: how far it is from the camera.
  const picked = useRef<V | null>(null);
  const [pickedAt, setPickedAt] = useState<number | null>(null);
  const cam: V = [0, 0, h];

  // The picture, for the photo drawn in the scene and the colours of the depth points.
  useEffect(() => {
    const img = new Image();
    img.onload = () => setImage(img);
    img.src = `/api/v1/files/${fileId}/thumb.jpg?big=true`;
    return () => { img.onload = null; };
  }, [fileId]);

  // The depth points, in the room (from the camera), with their colour and size (metres across).
  const cloud = useMemo(() => {
    if (!depth) return null;
    const pts: V[] = [], size: number[] = [], colour: string[] = [];
    let pixels: Uint8ClampedArray | null = null;
    if (image) {
      const c = document.createElement("canvas");
      c.width = depth.w; c.height = depth.h;
      const x = c.getContext("2d", { willReadFrequently: true });
      if (x) { x.drawImage(image, 0, 0, depth.w, depth.h); pixels = x.getImageData(0, 0, depth.w, depth.h).data; }
    }
    const cell = W / depth.w / F;
    for (let i = 0; i < depth.h; i++) for (let j = 0; j < depth.w; j++) {
      const k = i * depth.w + j, cm = depth.cm[k];
      if (!cm) continue;
      const z = cm / 100;
      const x = (((j + 0.5) / depth.w) * W - W / 2) / F, y = (((i + 0.5) / depth.h) * H - H / 2) / F;
      pts.push(add(cam, place(x * z, y * z, z, pitch, tilt)));
      size.push(z * cell);
      colour.push(pixels ? `rgb(${pixels[k * 4]},${pixels[k * 4 + 1]},${pixels[k * 4 + 2]})` : "#8a93a8");
    }
    return { pts, size, colour };
  }, [depth, image, W, H, F, pitch, tilt, h]); // eslint-disable-line react-hooks/exhaustive-deps

  // The photo, flat: at the people's distance (their faces then on it), or where the view meets the ground.
  const hit = tilted && pitch < -0.5 ? h / Math.tan(rad(-pitch)) : null;
  const faceZ = people.length ? people.map((p) => p.face.z).sort((a, b) => a - b)[Math.floor(people.length / 2)] : null;
  const D = front ? 1.4 : faceZ ?? Math.min(4, Math.max(1.8, hit != null ? hit * 0.7 : 3.2));
  const halfX = W / 2 / F, halfY = H / 2 / F;
  const onPlane = (a: number, b: number): V => add(cam, place(a * halfX * D, b * halfY * D, D, pitch, tilt));

  // Where the view meets the ground, around the picture's edge (capped at `reach` ahead).
  const ahead = [D + 1, ...(cloud ? cloud.pts.filter((_, i) => i % 7 === 0).map((p) => p[0]) : []), ...people.map((p) => p.face.ahead + 1), hit != null ? Math.min(hit, 12) + 1 : 0];
  const reach = Math.max(4, Math.min(14, Math.max(...ahead)));
  const side = Math.max(3, Math.min(8, Math.ceil(Math.max(halfX * D, ...people.map((p) => Math.abs(p.face.left))) + 1.5)));
  const footprint = useMemo(() => {
    const out: V[] = [];
    const edge: [number, number][] = [];
    for (let i = 0; i <= 8; i++) edge.push([-1 + i / 4, -1]);
    for (let i = 1; i <= 8; i++) edge.push([1, -1 + i / 4]);
    for (let i = 1; i <= 8; i++) edge.push([1 - i / 4, 1]);
    for (let i = 1; i < 8; i++) edge.push([-1, 1 - i / 4]);
    for (const [a, b] of edge) {
      const d = place(a * halfX, b * halfY, 1, pitch, tilt);
      const flat = Math.hypot(d[0], d[1]) || 1;
      let t = d[2] < -1e-3 ? h / -d[2] : Infinity;
      if (t * flat > reach * 1.2) t = (reach * 1.2) / flat;
      out.push([d[0] * t, d[1] * t, 0]);
    }
    return out;
  }, [halfX, halfY, pitch, tilt, h, reach]);

  // The view: turned round its target (yaw from ahead, elevation), from r metres; eased toward `goal`.
  const fit = (): View => {
    const keys: V[] = [cam, [0, 0, 0], [-0.4, 0, 1.7], onPlane(-1, -1), onPlane(1, 1), onPlane(1, -1), onPlane(-1, 1),
      ...people.map((p) => add(cam, [p.face.ahead, p.face.left, p.face.up]))];
    if (hit != null && hit < reach) keys.push([hit, 0, 0]);
    const lo = [0, 1, 2].map((i) => Math.min(...keys.map((k) => k[i]))), hi = [0, 1, 2].map((i) => Math.max(...keys.map((k) => k[i])));
    const t: V = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2];
    const radius = Math.max(1.5, ...keys.map((k) => Math.hypot(...sub(k, t))));
    return { yaw: -2.2, el: 0.38, r: radius / Math.sin(rad(24)) * 0.92, t };
  };
  const view = useRef<View | null>(null), goal = useRef<View | null>(null);
  const presets: Record<string, () => View> = {
    side: () => ({ ...fit(), yaw: -Math.PI / 2, el: 0.08 }),
    above: () => ({ ...fit(), yaw: Math.PI, el: 1.5 }),
    behind: () => { const f = fit(); return { yaw: Math.PI, el: 0.1, r: Math.max(2.2, f.r * 0.55), t: [Math.min(D, 3) * 0.8, 0, h - 0.05] }; },
    ground: () => {
      const gx = Math.min(hit ?? 3, Math.max(2.5, D)), at: V = [gx, -0.6, 0.12];
      const r = Math.hypot(...sub(at, cam));
      return { yaw: Math.atan2(at[1], at[0]), el: Math.asin((at[2] - h) / r), r, t: cam };
    },
  };
  const [shown, setShown] = useState("turn");
  const go = (name: string) => { setSpin(false); setShown(name); goal.current = presets[name](); kick.current(); };

  // Drawing, on every change and while moving.
  const kick = useRef<() => void>(() => {});
  const shot = useRef<{ P: (p: V) => [number, number] | null; screen: Float32Array | null; depthOf: (p: V) => number } | null>(null);
  const visible = useRef(true);
  const spinRef = useRef(spin);
  spinRef.current = spin;
  useEffect(() => {
    const el = canvas.current;
    if (!el) return;
    const ctx = el.getContext("2d");
    if (!ctx) return;
    if (!view.current) { view.current = fit(); goal.current = null; }
    const css = getComputedStyle(el);
    const colour = (name: string, fallback: string) => css.getPropertyValue(name).trim() || fallback;
    const ink = colour("--ink", "#e8e8ea"), muted = colour("--muted", "#9a9aa2"), acc = colour("--acc", "#8b9cff"),
      acc2 = colour("--acc2", "#f2b04c"), card = colour("--card", "#1d1d22"), bad = colour("--bad", "#ff6b6b");
    let frame = 0, last = performance.now();

    const draw = () => {
      frame = 0;
      const now = performance.now(), dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      const v = view.current!;
      let moving = false;
      if (goal.current) {
        const g = goal.current, k = 1 - Math.pow(0.0005, dt);
        let dy = g.yaw - v.yaw;
        dy = Math.atan2(Math.sin(dy), Math.cos(dy));
        v.yaw += dy * k; v.el += (g.el - v.el) * k; v.r += (g.r - v.r) * k;
        v.t = add(v.t, mul(sub(g.t, v.t), k));
        if (Math.abs(dy) + Math.abs(g.el - v.el) + Math.abs(g.r - v.r) / v.r + Math.hypot(...sub(g.t, v.t)) < 0.002) goal.current = null;
        moving = true;
      } else if (spinRef.current && visible.current) {
        v.yaw += dt * 0.25;
        moving = true;
      }
      const elMin = Math.asin(Math.max(-1, Math.min(1, (0.05 - v.t[2]) / v.r)));
      v.el = Math.max(elMin, Math.min(1.53, v.el));

      const dpr = Math.min(2, window.devicePixelRatio || 1);
      const cw = el.clientWidth, ch = el.clientHeight;
      if (el.width !== Math.round(cw * dpr) || el.height !== Math.round(ch * dpr)) { el.width = Math.round(cw * dpr); el.height = Math.round(ch * dpr); }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      const eye = add(v.t, mul([Math.cos(v.el) * Math.cos(v.yaw), Math.cos(v.el) * Math.sin(v.yaw), Math.sin(v.el)], v.r));
      const w = norm(sub(v.t, eye));
      const right = norm(cross(w, [0, 0, 1])), up = cross(right, w);
      const focus = (ch / 2) / Math.tan(rad(25)), cx = cw / 2, cy = ch / 2;
      const depthOf = (p: V) => dot(sub(p, eye), w);
      const P = (p: V): [number, number] | null => {
        const d = sub(p, eye), z = dot(d, w);
        if (z < 0.05) return null;
        return [cx + (focus * dot(d, right)) / z, cy - (focus * dot(d, up)) / z];
      };
      const line = (a: V, b: V) => {
        let za = depthOf(a), zb = depthOf(b);
        if (za < 0.08 && zb < 0.08) return false;
        if (za < 0.08) { a = add(a, mul(sub(b, a), (0.08 - za) / (zb - za))); za = 0.08; }
        if (zb < 0.08) { b = add(b, mul(sub(a, b), (0.08 - zb) / (za - zb))); }
        const pa = P(a), pb = P(b);
        if (!pa || !pb) return false;
        ctx.moveTo(pa[0], pa[1]); ctx.lineTo(pb[0], pb[1]);
        return true;
      };
      const stroke = (style: string, width: number, dash: number[] = [], alpha = 1) => {
        ctx.strokeStyle = style; ctx.lineWidth = width; ctx.setLineDash(dash); ctx.globalAlpha = alpha; ctx.stroke(); ctx.globalAlpha = 1; ctx.setLineDash([]);
      };
      const polygon = (pts: V[], fill: string, alpha: number) => {
        const s = pts.map(P);
        if (s.some((p) => !p)) return;
        ctx.beginPath();
        s.forEach((p, i) => (i ? ctx.lineTo(p![0], p![1]) : ctx.moveTo(p![0], p![1])));
        ctx.closePath(); ctx.fillStyle = fill; ctx.globalAlpha = alpha; ctx.fill(); ctx.globalAlpha = 1;
      };

      // The sky and the ground.
      ctx.fillStyle = card; ctx.fillRect(0, 0, cw, ch);
      const sky = ctx.createLinearGradient(0, 0, 0, ch);
      sky.addColorStop(0, "rgba(111,168,255,0.30)"); sky.addColorStop(1, "rgba(111,168,255,0.04)");
      ctx.fillStyle = sky; ctx.fillRect(0, 0, cw, ch);
      polygon([[-2, -side, 0], [reach, -side, 0], [reach, side, 0], [-2, side, 0]], "#5d7a45", 0.35);
      ctx.beginPath();
      for (let x = -2; x <= reach; x++) line([x, -side, 0], [x, side, 0]);
      for (let y = -side; y <= side; y++) line([-2, y, 0], [reach, y, 0]);
      stroke(ink, 0.7, [], 0.16);
      // The ground it saw.
      polygon(footprint, acc2, 0.16);
      ctx.beginPath(); footprint.forEach((p, i) => line(p, footprint[(i + 1) % footprint.length])); stroke(acc2, 1.2, [4, 3], 0.7);
      // North, on the ground.
      if (direction != null) {
        const d = rad(direction), base: V = [-1, -side + 1, 0], tip = add(base, [Math.cos(d) * 1.1, Math.sin(d) * 1.1, 0]);
        ctx.beginPath(); line(base, tip);
        const back = mul(norm(sub(base, tip)), 0.25), wing: V = [-back[1], back[0], 0];
        line(tip, add(add(tip, back), mul(wing, 0.6))); line(tip, add(add(tip, back), mul(wing, -0.6)));
        stroke(bad, 2.2);
        const s = P(add(tip, mul(norm(sub(tip, base)), 0.35)));
        if (s) { ctx.fillStyle = bad; ctx.font = "700 12px system-ui"; ctx.textAlign = "center"; ctx.fillText("N", s[0], s[1] + 4); }
      }

      // Everything standing on it, the farthest first.
      type Item = { z: number; draw: () => void };
      const items: Item[] = [];
      const lineItem = (a: V, b: V, style: string, width: number, dash: number[] = [], alpha = 1) =>
        items.push({ z: depthOf(mul(add(a, b), 0.5)), draw: () => { ctx.beginPath(); if (line(a, b)) stroke(style, width, dash, alpha); } });
      const triItem = (a: V, b: V, c: V, fill: string, alpha: number) =>
        items.push({ z: (depthOf(a) + depthOf(b) + depthOf(c)) / 3, draw: () => polygon([a, b, c], fill, alpha) });
      const figure = (head: V, toward: V, posture: Posture, scale: number, hand: V | null, style: string) => {
        const side3 = norm(cross([0, 0, 1], toward));
        const neck = add(head, [0, 0, -0.2 * scale]);
        const hip = add(head, [0, 0, (posture === "sitting" ? -0.64 : -0.74) * scale]);
        items.push({ z: depthOf(head) + 0.05, draw: () => {
          ctx.beginPath();
          line(hip, neck);
          if (posture === "sitting") {
            for (const s of [1, -1]) {
              const knee = add(add(hip, mul(toward, 0.42 * scale)), mul(side3, 0.12 * s * scale));
              line(add(hip, mul(side3, 0.1 * s * scale)), knee); line(knee, [knee[0], knee[1], 0]);
            }
          } else {
            for (const s of [1, -1]) line(hip, add([hip[0], hip[1], 0], mul(side3, 0.15 * s * scale)));
          }
          const shoulder = add(neck, [0, 0, -0.08 * scale]);
          if (hand) line(shoulder, hand);
          else for (const s of [1, -1]) line(shoulder, add(add(shoulder, [0, 0, -0.5 * scale]), mul(side3, 0.16 * s * scale)));
          stroke(style, 3);
          const c = P(head), z = depthOf(head);
          if (c && z > 0) { ctx.beginPath(); ctx.arc(c[0], c[1], Math.max(2.5, (focus * 0.11 * scale) / z), 0, Math.PI * 2); ctx.fillStyle = style; ctx.fill(); }
        } });
      };

      // The one holding the camera: standing or sitting as the height says; a pole when higher or lower.
      if (!front) {
        if (h >= 0.8 && h <= 2.0) {
          const sitting = h < 1.3, s = sitting ? Math.min(1.15, h / EYES.sitting) : Math.min(1.2, h / EYES.standing);
          figure([-0.32, 0, h + 0.03], [1, 0, 0], sitting ? "sitting" : "standing", s, add(cam, [-0.03, 0, -0.02]), ink);
        } else {
          lineItem([0, 0, 0], add(cam, [0, 0, -0.06]), muted, 2.5);
        }
      }
      // How high: a ruler beside it.
      const ruler: V = [0, side > 3 ? 0.9 : 0.6, 0];
      lineItem(ruler, add(ruler, [0, 0, h]), ink, 1.2, [2, 3], 0.8);
      // The view: the pyramid, the level line and the tilt, the middle ray to the ground.
      const corners = [onPlane(-1, -1), onPlane(1, -1), onPlane(1, 1), onPlane(-1, 1)];
      for (let i = 0; i < 4; i++) {
        triItem(cam, corners[i], corners[(i + 1) % 4], acc, i === 2 ? 0.1 : 0.18);
        lineItem(cam, corners[i], acc, 1.3, known ? [] : [4, 3]);
      }
      if (tilted) {
        lineItem(cam, add(cam, [Math.max(1.5, D * 0.8), 0, 0]), muted, 1, [5, 4]);
        const arc: V[] = [];
        for (let i = 0; i <= 12; i++) { const a = rad((pitch * i) / 12); arc.push(add(cam, [Math.cos(a) * 0.7, 0, Math.sin(a) * 0.7])); }
        for (let i = 0; i < 12; i++) lineItem(arc[i], arc[i + 1], acc2, 1.6);
      }
      if (hit != null && hit < reach) lineItem(cam, [hit, 0, 0], acc2, 1.6, [], 0.9);
      // The photo: as points at their depth, or flat on the pyramid's end.
      const points = cloud && showPoints ? cloud : null;
      if (!points && image) {
        const n = 10;
        for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) {
          const a = -1 + (2 * j) / n, b = -1 + (2 * i) / n, s = 2 / n;
          const q = [onPlane(a, b), onPlane(a + s, b), onPlane(a + s, b + s), onPlane(a, b + s)];
          const uv = [[j / n, i / n], [(j + 1) / n, i / n], [(j + 1) / n, (i + 1) / n], [j / n, (i + 1) / n]];
          items.push({ z: (depthOf(q[0]) + depthOf(q[2])) / 2, draw: () => {
            const sp = q.map(P);
            if (sp.some((p) => !p)) return;
            for (const [x, y, zz] of [[0, 1, 2], [0, 2, 3]]) textured(ctx, image, sp[x]!, sp[y]!, sp[zz]!, uv[x], uv[y], uv[zz]);
          } });
        }
        items.push({ z: depthOf(onPlane(0, 0)) - 0.01, draw: () => { ctx.beginPath(); corners.forEach((c, i) => line(c, corners[(i + 1) % 4])); stroke(acc, 1.6); } });
      }
      // The people, where their faces are, turned to the camera.
      const labels: { at: V; text: string; strong?: boolean }[] = [];
      people.forEach((p) => {
        const head = add(cam, [p.face.ahead, p.face.left, p.face.up]);
        const toward = norm([-head[0], -head[1], 0]);
        const s = Math.max(0.6, Math.min(1.3, head[2] / EYES[p.posture]));
        figure(add(head, [0, 0, 0.03]), toward, p.posture, s, null, acc2);
        lineItem(cam, head, acc2, 1, [3, 3], 0.6);
        labels.push({ at: add(head, [0, 0, 0.3]), text: `${p.label} · ${near(p.face.distance)} m`, strong: true });
      });
      items.push({ z: depthOf(cam) - 0.02, draw: () => { const c = P(cam); if (c) { ctx.beginPath(); ctx.arc(c[0], c[1], 4.5, 0, Math.PI * 2); ctx.fillStyle = ink; ctx.fill(); } } });
      items.sort((a, b) => b.z - a.z);
      // The points go between the rest by their depth.
      let order: Uint32Array | null = null, pz: Float32Array | null = null;
      if (points) {
        pz = new Float32Array(points.pts.length);
        for (let i = 0; i < pz.length; i++) pz[i] = depthOf(points.pts[i]);
        order = new Uint32Array(pz.length).map((_, i) => i);
        order.sort((a, b) => pz![b] - pz![a]);
      }
      let k = 0;
      const screen = points ? new Float32Array(points.pts.length * 2).fill(-1e4) : null;
      const drawPoint = (i: number) => {
        const s = P(points!.pts[i]);
        if (!s) return;
        screen![i * 2] = s[0]; screen![i * 2 + 1] = s[1];
        const r = Math.max(1.2, (focus * points!.size[i] * 1.25) / pz![i]);
        ctx.fillStyle = points!.colour[i];
        ctx.fillRect(s[0] - r / 2, s[1] - r / 2, r, r);
      };
      for (const item of items) {
        while (order && k < order.length && pz![order[k]] > item.z) drawPoint(order[k++]);
        item.draw();
      }
      while (order && k < order.length) drawPoint(order[k++]);

      shot.current = { P, screen, depthOf };
      // The point tapped, and the line to it.
      if (picked.current) {
        const at = picked.current, a = P(cam), b = P(at);
        if (a && b) {
          ctx.beginPath(); line(cam, at); stroke("#ffffff", 2, [5, 3]);
          ctx.beginPath(); ctx.arc(b[0], b[1], 5, 0, Math.PI * 2); ctx.fillStyle = "#ffffff"; ctx.fill();
          ctx.lineWidth = 2; ctx.strokeStyle = acc2; ctx.stroke();
          labels.unshift({ at, text: `${near(Math.hypot(...sub(at, cam)))} m from the camera`, strong: true });
        }
      }
      // The words, on top.
      labels.push({ at: add(ruler, [0, 0, h + 0.15]), text: `${near(h)} m` });
      if (tilted && Math.abs(pitch) >= 1) labels.push({ at: add(cam, [0.95, 0, Math.sin(rad(pitch / 2)) * 0.95]), text: `${Math.round(Math.abs(pitch))}° ${pitch < 0 ? "down" : "up"}` });
      if (hit != null && hit < reach) labels.push({ at: [hit, 0, 0], text: `${near(hit)} m` });
      ctx.font = "600 11.5px system-ui"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
      const taken: [number, number, number, number][] = [];
      for (const l of labels) {
        const s = P(l.at);
        if (!s) continue;
        const tw = ctx.measureText(l.text).width + 10;
        // Not over another: moved up until free (at most a few times).
        for (let n = 0; n < 6 && taken.some(([x, y, w2]) => Math.abs(x - s[0]) < (w2 + tw) / 2 && Math.abs(y - s[1]) < 19); n++) s[1] -= 20;
        taken.push([s[0], s[1], tw, 18]);
        ctx.globalAlpha = 0.82; ctx.fillStyle = card;
        ctx.beginPath(); ctx.roundRect(s[0] - tw / 2, s[1] - 9, tw, 18, 9); ctx.fill(); ctx.globalAlpha = 1;
        ctx.fillStyle = l.strong ? acc2 : ink; ctx.fillText(l.text, s[0], s[1] + 0.5);
      }
      ctx.textBaseline = "alphabetic";
      if (moving) frame = requestAnimationFrame(draw);
    };
    kick.current = () => { if (!frame) { last = performance.now(); frame = requestAnimationFrame(draw); } };
    kick.current();

    // Turning, coming nearer.
    const pointers = new Map<number, [number, number]>();
    let pinch = 0, start: [number, number] | null = null, travelled = 0;
    const down = (e: PointerEvent) => {
      el.setPointerCapture(e.pointerId); pointers.set(e.pointerId, [e.clientX, e.clientY]);
      if (pointers.size === 1) { start = [e.clientX, e.clientY]; travelled = 0; } else start = null;
      setSpin(false); goal.current = null; setShown("");
    };
    const move = (e: PointerEvent) => {
      const was = pointers.get(e.pointerId);
      if (!was) return;
      pointers.set(e.pointerId, [e.clientX, e.clientY]);
      travelled += Math.hypot(e.clientX - was[0], e.clientY - was[1]);
      const v = view.current!;
      if (pointers.size === 1) {
        v.yaw -= (e.clientX - was[0]) * 0.008;
        v.el += (e.clientY - was[1]) * 0.008;
      } else if (pointers.size === 2) {
        const [a, b] = [...pointers.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]);
        if (pinch) v.r = Math.max(0.6, Math.min(80, v.r * (pinch / d)));
        pinch = d;
      }
      kick.current();
    };
    const up = (e: PointerEvent) => {
      pointers.delete(e.pointerId); pinch = 0;
      if (!start || travelled > 6 || e.type === "pointercancel") return;
      // A tap: the nearest point of the photo there (a depth point, or on the flat photo), else nothing.
      const box = el.getBoundingClientRect(), x = e.clientX - box.left, y = e.clientY - box.top;
      const s = shot.current;
      let best: V | null = null;
      if (s?.screen && cloud) {
        let front = Infinity;
        for (let i = 0; i < cloud.pts.length; i++) {
          const dx = s.screen[i * 2] - x, dy = s.screen[i * 2 + 1] - y;
          if (dx * dx + dy * dy > 144) continue;
          const z = s.depthOf(cloud.pts[i]);
          if (z < front) { front = z; best = cloud.pts[i]; }
        }
      }
      picked.current = best;
      setPickedAt(best ? Math.hypot(...sub(best, cam)) : null);
      kick.current();
    };
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      const v = view.current!;
      v.r = Math.max(0.6, Math.min(80, v.r * Math.exp(e.deltaY * 0.0015)));
      goal.current = null; kick.current();
    };
    const again = () => { goal.current = fit(); setShown("turn"); kick.current(); };
    el.addEventListener("pointerdown", down); el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", up); el.addEventListener("pointercancel", up);
    el.addEventListener("wheel", wheel, { passive: false }); el.addEventListener("dblclick", again);
    const sized = new ResizeObserver(() => kick.current());
    sized.observe(el);
    const seen = new IntersectionObserver(([entry]) => { visible.current = entry.isIntersecting; if (entry.isIntersecting) kick.current(); });
    seen.observe(el);
    return () => {
      if (frame) cancelAnimationFrame(frame);
      el.removeEventListener("pointerdown", down); el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", up); el.removeEventListener("pointercancel", up);
      el.removeEventListener("wheel", wheel); el.removeEventListener("dblclick", again);
      sized.disconnect(); seen.disconnect();
      kick.current = () => {};
    };
  }, [h, pitch, tilt, cloud, showPoints, image, people, footprint, reach, side, D]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { kick.current(); }, [spin]);

  return (
    <figure className="sketch-view scene3d">
      <canvas ref={canvas} role="img" aria-label={`In 3D: the camera ${near(h)} m above the ground, ${tilted ? `pointing ${Math.abs(Math.round(pitch))}° ${pitch < 0 ? "down" : "up"}` : "its tilt not recorded"}${people.length ? `, ${people.length} ${people.length === 1 ? "person" : "people"} in front of it` : ""}`} />
      <div className="scene3d-bar" role="group" aria-label="Look from">
        <button type="button" className={shown === "turn" ? "on" : ""} onClick={() => { setSpin((s) => !s); setShown("turn"); }} aria-pressed={spin}>
          {spin ? <Pause size={13} aria-hidden /> : <Play size={13} aria-hidden />} Turn</button>
        {([["side", "Side"], ["above", "Above"], ["behind", "Behind"], ["ground", "From the ground"]] as const).map(([k, label]) => (
          <button key={k} type="button" className={shown === k ? "on" : ""} onClick={() => go(k)}>{label}</button>))}
        <button type="button" onClick={() => { setSpin(false); goal.current = fit(); setShown(""); kick.current(); }} aria-label="As at first" title="As at first"><RotateCcw size={13} aria-hidden /></button>
        {cloud && <label className="pick-row"><input type="checkbox" checked={showPoints} onChange={(e) => { setShowPoints(e.target.checked); picked.current = null; setPickedAt(null); }} /> Depth</label>}
      </div>
      {pickedAt != null && <p className="scene3d-picked" aria-live="polite">The point tapped was <b>{near(pickedAt)} m</b> from the camera.</p>}
      <figcaption>Drag to turn it round, pinch or scroll to come nearer, double-tap to start again. Squares of 1 m
        {front ? "; the front camera: the one holding it is in the photo" : "; the one holding it is drawn at the camera's height"}
        {people.length ? "; each person stands or sits where their face says" : ""}
        {cloud && showPoints ? `; the photo as ${cloud.pts.length.toLocaleString()} points, each at its depth: tap one to see how far it was` : ""}
        {tilted ? "" : " (the tilt isn't recorded: drawn level)"}.</figcaption>
    </figure>
  );
}

/** One triangle of the picture, drawn where it lands: the affine transform that takes its three corners in
 * the image (0–1) to the screen. Many small triangles make the perspective right. */
function textured(ctx: CanvasRenderingContext2D, img: HTMLImageElement, a: [number, number], b: [number, number], c: [number, number],
  ta: number[], tb: number[], tc: number[]) {
  const iw = img.naturalWidth, ih = img.naturalHeight;
  const x0 = ta[0] * iw, y0 = ta[1] * ih, x1 = tb[0] * iw, y1 = tb[1] * ih, x2 = tc[0] * iw, y2 = tc[1] * ih;
  const den = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0);
  if (!den) return;
  const m11 = ((b[0] - a[0]) * (y2 - y0) - (c[0] - a[0]) * (y1 - y0)) / den;
  const m12 = ((b[1] - a[1]) * (y2 - y0) - (c[1] - a[1]) * (y1 - y0)) / den;
  const m21 = ((c[0] - a[0]) * (x1 - x0) - (b[0] - a[0]) * (x2 - x0)) / den;
  const m22 = ((c[1] - a[1]) * (x1 - x0) - (b[1] - a[1]) * (x2 - x0)) / den;
  const dx = a[0] - m11 * x0 - m21 * y0, dy = a[1] - m12 * x0 - m22 * y0;
  ctx.save();
  // A little larger than the triangle: no seams between them.
  const mx = (a[0] + b[0] + c[0]) / 3, my = (a[1] + b[1] + c[1]) / 3, grow = (p: [number, number]) => [p[0] + (p[0] - mx) * 0.04, p[1] + (p[1] - my) * 0.04];
  const [ga, gb, gc] = [grow(a), grow(b), grow(c)];
  ctx.beginPath(); ctx.moveTo(ga[0], ga[1]); ctx.lineTo(gb[0], gb[1]); ctx.lineTo(gc[0], gc[1]); ctx.closePath(); ctx.clip();
  ctx.transform(m11, m12, m21, m22, dx, dy);
  ctx.drawImage(img, 0, 0);
  ctx.restore();
}
