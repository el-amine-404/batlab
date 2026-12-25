/**
 * What broke in the page, told to clipseerr (POST /reports), which tells it
 * on Discord once a day at most (backend/app/troubles.py). Only bugs: a
 * request that failed, a connection that dropped or a page left half way
 * through are part of life, and say so on the screen.
 */
import { ApiError, PAGE_HEADERS } from "./api";
import { isStaleCode } from "./reload";

/** One page load says this much at most, each thing once. */
const MOST = 5;
const said = new Set<string>();

type Kind = "page" | "script" | "player";

export function report(kind: Kind, message: string, more: { video?: string; title?: string } = {}) {
  const key = `${kind}:${more.video ?? message}`;
  if (said.has(key) || said.size >= MOST) return;
  said.add(key);
  void fetch("/api/v1/reports", {
    method: "POST",
    credentials: "same-origin",
    keepalive: true,
    headers: { "Content-Type": "application/json", ...PAGE_HEADERS },
    body: JSON.stringify({
      kind, message: message.slice(0, 900), where: window.location.pathname.slice(0, 300),
      video: more.video?.slice(0, 80) ?? "", title: more.title?.slice(0, 300) ?? "",
    }),
  }).catch(() => undefined); // told or not, nobody waits for it
}

const LIFE = /abort|cancell?ed|NetworkError|Failed to fetch|Load failed|ResizeObserver loop|^Script error|NotAllowedError|(moz|chrome|safari-web)-extension/i;

/** Whether an error is a bug of the page, and not the connection, the browser or one of its extensions. */
export function isBug(error: unknown): boolean {
  if (!(error instanceof Error) || error instanceof ApiError || isStaleCode(error)) return false;
  return !LIFE.test(`${error.name} ${error.message} ${error.stack ?? ""}`);
}

window.addEventListener("error", (event) => {
  if (isBug(event.error)) report("script", String(event.error));
});
window.addEventListener("unhandledrejection", (event) => {
  if (isBug(event.reason)) report("script", String(event.reason));
});
