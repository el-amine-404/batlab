/** What each quality is, in words and in size (measured on these cameras, 2026-12-25). */
import type { CameraTimeline, Device, PhotoQuality, SaveQuality } from "./api";

export type CameraFormat = { name: string; label: string; size: string };

/** "2K", "4K" and the exact size, from what the DVR says of a camera's main stream. */
export function formatOf(device: Device | undefined, id: string, name: string): CameraFormat {
  const main = device?.cameras[id]?.main;
  if (!main?.width) return { name, label: "Full", size: "full size" };
  return { name, label: main.width >= 3800 ? "4K" : main.width >= 2500 ? "2K" : `${main.height}p`, size: `${main.width} x ${main.height}` };
}

/** Mbit/s of a saved video, by day. */
const VIDEO: Record<SaveQuality, Record<string, number>> = {
  original: { rooftop: 0.8, street: 1.3 },
  full: { rooftop: 1.7, street: 1.8 },
  hd: { rooftop: 1.5, street: 1.6 },
  sd: { rooftop: 0.2, street: 0.2 },
};
const PHOTO: Record<PhotoQuality, Record<string, number>> = {
  full: { rooftop: 0.9, street: 1.2 },
  png: { rooftop: 3, street: 4.5 },
  hd: { rooftop: 0.39, street: 0.36 },
  sd: { rooftop: 0.063, street: 0.062 },
};
export const videoMb = (quality: SaveQuality, camera: string, ms: number) => ((VIDEO[quality][camera] ?? 3) * ms) / 8000;
export const photoMb = (quality: PhotoQuality, camera: string) => PHOTO[quality][camera] ?? 0.7;

export const SAVED_AS: Record<SaveQuality, string> = { original: "Full resolution, raw recording", full: "Full resolution, more compatible", hd: "HD", sd: "SD" };

/** How much of the archive has its photos, 0 to 1. */
export function readyShare(timelines: CameraTimeline[]): number {
  const days = timelines.flatMap((t) => t.days);
  const recorded = days.reduce((sum, d) => sum + d.recorded, 0);
  return recorded ? days.reduce((sum, d) => sum + d.ready, 0) / recorded : 0;
}
