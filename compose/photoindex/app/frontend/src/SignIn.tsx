import { Eye, EyeOff, Image as ImageIcon } from "lucide-react";
import { useState, type FormEvent, type ReactNode } from "react";

import { ApiError, post, type Me } from "@/lib/api";

function Frame({ title, text, children }: { title: string; text: string; children: ReactNode }) {
  return (
    <main className="auth">
      <div className="card" style={{ width: "min(100%, 440px)" }}>
        <div className="logo" style={{ marginBottom: 18 }}>
          <i><ImageIcon size={18} aria-hidden /></i>Photos
        </div>
        <h1 style={{ margin: "0 0 6px", fontSize: 24 }}>{title}</h1>
        <p className="sub" style={{ margin: "0 0 20px" }}>{text}</p>
        {children}
      </div>
    </main>
  );
}

function Password({ value, onChange, label, autoComplete }: { value: string; onChange: (v: string) => void; label: string; autoComplete: string }) {
  const [shown, setShown] = useState(false);
  const [caps, setCaps] = useState(false);
  return (
    <label>
      {label}
      <span style={{ position: "relative", display: "flex" }}>
        <input type={shown ? "text" : "password"} value={value} onChange={(e) => onChange(e.target.value)} required
          autoComplete={autoComplete} style={{ flex: 1, paddingRight: 52 }}
          onKeyUp={(e) => setCaps(e.getModifierState("CapsLock"))} />
        <button type="button" onClick={() => setShown(!shown)} aria-label={shown ? "Hide the password" : "Show the password"}
          style={{ position: "absolute", right: 0, border: 0, background: "none" }}>
          {shown ? <EyeOff size={18} aria-hidden /> : <Eye size={18} aria-hidden />}
        </button>
      </span>
      {caps && <span className="note">Caps Lock is on.</span>}
    </label>
  );
}

function useSubmit(onDone: (me: Me) => void) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const submit = async (event: FormEvent, path: string, body: unknown) => {
    event.preventDefault();
    setBusy(true);
    setProblem(null);
    try {
      onDone(await post<Me>(path, body));
    } catch (caught) {
      setProblem(caught instanceof ApiError ? caught.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  };
  return { busy, problem, submit };
}

export function SignIn({ onDone }: { onDone: (me: Me) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const { busy, problem, submit } = useSubmit(onDone);
  return (
    <Frame title="Sign in" text="Your photo library's numbers, map and people.">
      <form onSubmit={(e) => submit(e, "/auth/login", { username, password })}>
        <label>User name<input value={username} onChange={(e) => setUsername(e.target.value)} required autoComplete="username" autoCapitalize="none" /></label>
        <Password label="Password" value={password} onChange={setPassword} autoComplete="current-password" />
        {problem && <p className="problem" role="alert">{problem}</p>}
        <button className="primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
    </Frame>
  );
}

const formatCode = (raw: string) => {
  const clean = raw.toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 12);
  return clean.match(/.{1,4}/g)?.join("-") ?? "";
};

export function Setup({ onDone }: { onDone: (me: Me) => void }) {
  const [code, setCode] = useState("");
  const [username, setUsername] = useState("");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const { busy, problem, submit } = useSubmit(onDone);
  return (
    <Frame title="Make the first account" text="It will be an admin. The setup code is in the photoindex log, or: docker exec photoindex admin setup-code">
      <form onSubmit={(e) => submit(e, "/auth/setup", { code, username, name: name || username, password })}>
        <label>Setup code<input className="mono" value={code} onChange={(e) => setCode(formatCode(e.target.value))} required
          placeholder="ABCD-EFGH-JKLM" autoComplete="one-time-code" autoCapitalize="characters" /></label>
        <label>User name<input value={username} onChange={(e) => setUsername(e.target.value)} required autoComplete="username" autoCapitalize="none" /></label>
        <label>Your name<input value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" /></label>
        <Password label="Password" value={password} onChange={setPassword} autoComplete="new-password" />
        {problem && <p className="problem" role="alert">{problem}</p>}
        <button className="primary" disabled={busy}>{busy ? "Making it…" : "Make the account"}</button>
      </form>
    </Frame>
  );
}
