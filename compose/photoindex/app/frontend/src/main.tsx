import { StrictMode, useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";

import "./index.css";
import { Dashboard } from "./Dashboard";
import { Crash, installErrorReports } from "./components/Crash";
import { LinkStatus } from "./components/LinkStatus";
import "./styles/resilience.css";
import { request, SIGNED_OUT, type AuthState, type Me } from "./lib/api";
import { SignIn, Setup } from "./SignIn";

function App() {
  const [state, setState] = useState<AuthState | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const load = useCallback(() => {
    request<AuthState>("/auth/state").then(setState, (e: Error) => setProblem(e.message));
  }, []);
  useEffect(() => {
    load();
    window.addEventListener(SIGNED_OUT, load);
    return () => window.removeEventListener(SIGNED_OUT, load);
  }, [load]);
  const signedIn = (me: Me) => setState({ setup: false, me });

  if (problem) return <main className="auth"><p className="problem" role="alert">{problem}</p></main>;
  if (!state) return null;
  if (state.setup) return <Setup onDone={signedIn} />;
  if (!state.me) return <SignIn onDone={signedIn} />;
  return <Dashboard me={state.me} onSignedOut={load} />;
}

installErrorReports();
createRoot(document.getElementById("root")!).render(<StrictMode><Crash whole><App /></Crash><LinkStatus /></StrictMode>);
