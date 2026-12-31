import { Component, Suspense, type ErrorInfo, type ReactNode } from "react";

// ---- when the page itself breaks ------------------------------------------------------------------------
// A part that throws shows this page in its place (the header and the rest stay), says what to do, and tells
// lab2 (POST /client-errors: its log, nothing kept). A part missing after an update (the browser had the old
// page: "Failed to fetch dynamically imported module") is fetched by reloading once, by itself.

const SENT_MAX = 5;
let sent = 0;

/** What broke, to lab2's log: at most a few per visit, never twice the same. */
export function report(message: string, stack = "", where = location.hash) {
  if (sent >= SENT_MAX) return;
  sent += 1;
  try {
    fetch("/api/v1/client-errors", {
      method: "POST", credentials: "same-origin", keepalive: true,
      headers: { "Content-Type": "application/json", "X-Photoindex-Page": "1" },
      body: JSON.stringify({ message: message.slice(0, 500), stack: stack.slice(0, 3000), where: where.slice(0, 300) }),
    }).catch(() => undefined);
  } catch {
    // reporting must never break more
  }
}

const OLD_PAGE = /dynamically imported module|Importing a module script failed|error loading dynamically|Loading chunk/i;
const RELOADED = "photoindex:reloaded-for-update";

export function installErrorReports() {
  window.addEventListener("error", (e) => { if (e.error) report(String(e.error?.message ?? e.message), String(e.error?.stack ?? "")); });
  window.addEventListener("unhandledrejection", (e) => {
    const r = e.reason;
    if (r?.name === "AbortError" || r?.status !== undefined) return; // stopped on purpose, or the server's own answer
    report(String(r?.message ?? r), String(r?.stack ?? ""));
  });
  // A picture lab2 was too busy for comes again by itself, a few times, further apart each time.
  document.addEventListener("error", (e) => {
    const img = e.target;
    if (!(img instanceof HTMLImageElement) || !img.src.includes("/api/v1/")) return;
    const n = Number(img.dataset.retried || 0);
    if (n >= 3) return;
    img.dataset.retried = String(n + 1);
    window.setTimeout(() => {
      if (!img.isConnected) return;
      const u = new URL(img.src);
      u.searchParams.set("again", String(n + 1));
      img.src = u.toString();
    }, Math.round(1500 * (n + 1) * (0.6 + Math.random() * 0.8)));
  }, true);
}

type Props = { children: ReactNode; whole?: boolean };
type State = { error: Error | null };

export class Crash extends Component<Props, State> {
  state: State = { error: null };
  private reset = () => this.state.error && this.setState({ error: null });

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    if (OLD_PAGE.test(error.message) && !sessionStorage.getItem(RELOADED)) {
      sessionStorage.setItem(RELOADED, "1");
      location.reload();
      return;
    }
    report(error.message, `${error.stack ?? ""}\n${info.componentStack ?? ""}`);
  }

  componentDidMount() {
    window.addEventListener("hashchange", this.reset);
    window.setTimeout(() => sessionStorage.removeItem(RELOADED), 10_000);
  }

  componentWillUnmount() {
    window.removeEventListener("hashchange", this.reset);
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    const update = OLD_PAGE.test(error.message);
    return (
      <main className={`wrap crash${this.props.whole ? " whole" : ""}`} role="alert">
        <h1>{update ? "photoindex was just updated" : "This page stopped working"}</h1>
        <p>{update
          ? "This page was opened before the update: reload it to get the new one."
          : "Something in this page broke. Your photos and what you saved are safe: nothing was changed. lab2 was told what broke."}</p>
        <div className="crash-actions">
          <button type="button" className="btn primary" onClick={() => location.reload()}>Reload the page</button>
          {!this.props.whole && <a className="btn ghost" href="#/">Go to Home</a>}
        </div>
        <details>
          <summary>What broke</summary>
          <pre>{error.message}</pre>
        </details>
      </main>
    );
  }
}

/** A page of the dashboard: its own crash page, its own wait while its code comes. */
export function Page({ fallback, children }: { fallback: ReactNode; children: ReactNode }) {
  return <Crash><Suspense fallback={fallback}>{children}</Suspense></Crash>;
}
