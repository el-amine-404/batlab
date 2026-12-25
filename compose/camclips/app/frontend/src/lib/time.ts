/**
 * Wall times, as the server gives them ("2026-12-18T14:30:00", Morocco's
 * clock). They are added and compared as if they were UTC, so the phone's own
 * time zone never enters into it.
 */

export function wallMs(wall: string): number {
  return Date.parse(`${wall}Z`);
}

export function fromMs(ms: number): string {
  return new Date(ms).toISOString().slice(0, 19);
}

const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function dayParts(date: string): { weekday: string; day: number; month: string } {
  const d = new Date(`${date}T00:00:00Z`);
  return { weekday: DAYS[d.getUTCDay()], day: d.getUTCDate(), month: MONTHS[d.getUTCMonth()] };
}
