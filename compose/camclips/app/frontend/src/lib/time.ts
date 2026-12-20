/**
 * Wall times, as the server gives them ("2026-12-18T14:30:00", Morocco's
 * clock). They are added and compared as if they were UTC, so the phone's own
 * time zone never enters into it.
 */

export const pad = (n: number) => String(n).padStart(2, "0");

export function wallMs(wall: string): number {
  return Date.parse(`${wall}Z`);
}

export function fromMs(ms: number): string {
  return new Date(ms).toISOString().slice(0, 19);
}

export function addSeconds(wall: string, seconds: number): string {
  return fromMs(wallMs(wall) + seconds * 1000);
}

export function secondsBetween(a: string, b: string): number {
  return Math.round((wallMs(b) - wallMs(a)) / 1000);
}

export const datePart = (wall: string) => wall.slice(0, 10);
export const timePart = (wall: string) => wall.slice(11, 19);

/** "14:30:05" → seconds from midnight. */
export function clockSeconds(text: string): number {
  const [h = "0", m = "0", s = "0"] = text.split(":");
  return Number(h) * 3600 + Number(m) * 60 + Number(s);
}

export function clockText(seconds: number, withSeconds = true): string {
  const s = Math.max(0, Math.round(seconds));
  const text = `${pad(Math.floor(s / 3600) % 24)}:${pad(Math.floor(s / 60) % 60)}`;
  return withSeconds ? `${text}:${pad(s % 60)}` : text;
}

export function at(date: string, seconds: number): string {
  return addSeconds(`${date}T00:00:00`, seconds);
}

export function length(seconds: number): string {
  const s = Math.round(seconds);
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  const rest = s % 60;
  if (m < 60) return rest ? `${m} min ${rest} s` : `${m} min`;
  return `${Math.floor(m / 60)} h ${pad(m % 60)} min`;
}

const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function dayParts(date: string): { weekday: string; day: number; month: string } {
  const d = new Date(`${date}T00:00:00Z`);
  return { weekday: DAYS[d.getUTCDay()], day: d.getUTCDate(), month: MONTHS[d.getUTCMonth()] };
}

export function dayName(date: string, today: string): string {
  if (date === today) return "Today";
  if (date === addSeconds(`${today}T00:00:00`, -86400).slice(0, 10)) return "Yesterday";
  const { weekday, day, month } = dayParts(date);
  return `${weekday} ${day} ${month}`;
}

/** The days from `first` to `last`, newest first. */
export function daysBetween(first: string, last: string): string[] {
  const out: string[] = [];
  for (let ms = wallMs(`${last}T00:00:00`); ms >= wallMs(`${first}T00:00:00`) && out.length < 400; ms -= 86400000) {
    out.push(fromMs(ms).slice(0, 10));
  }
  return out;
}
