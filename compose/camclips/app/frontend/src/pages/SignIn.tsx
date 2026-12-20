import { Eye, EyeOff, Loader2, LogIn, TriangleAlert } from "lucide-react";
import { type FormEvent, type KeyboardEvent, useState } from "react";

import { Logo } from "@/components/Logo";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api, errorText } from "@/lib/api";
import { restart } from "@/lib/auth";
import { cn } from "@/lib/utils";

export function SignInScreen() {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [shown, setShown] = useState(false);
  const [caps, setCaps] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [shake, setShake] = useState(0);

  const watch = (event: KeyboardEvent<HTMLInputElement>) => setCaps(event.getModifierState("CapsLock"));

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setProblem(null);
    try {
      await api.login(username.trim(), password);
      restart();
    } catch (caught) {
      setProblem(errorText(caught, "Couldn't sign in."));
      setPassword("");
      setShake((n) => n + 1);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex min-h-dvh items-center justify-center px-4 py-10">
      <div className="backdrop" aria-hidden />
      <div className="w-full max-w-sm">
        <div className="mb-7 flex flex-col items-center gap-3 text-center">
          <Logo className="size-14" />
          <h1 className="text-2xl font-semibold tracking-tight">camclips</h1>
          <p className="text-sm text-muted-foreground">The cameras' recordings, as videos any phone plays.</p>
        </div>
        <form key={shake} onSubmit={submit}
              className={cn("flex flex-col gap-4 rounded-2xl border border-white/10 bg-card p-5 shadow-2xl shadow-black/40 backdrop-blur-xl", shake && "shake")}>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="user">User name</Label>
            <Input id="user" className="h-12 text-base" autoComplete="username" autoCapitalize="none" spellCheck={false}
                   required autoFocus value={username} onChange={(e) => setUsername(e.target.value)} />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="password">Password</Label>
            <div className="relative">
              <Input id="password" className="h-12 pr-12 text-base" type={shown ? "text" : "password"} autoComplete="current-password"
                     required value={password} onChange={(e) => setPassword(e.target.value)} onKeyUp={watch} onKeyDown={watch} />
              <button type="button" onClick={() => setShown(!shown)} aria-label={shown ? "Hide the password" : "Show the password"}
                      className="absolute top-1/2 right-1.5 flex size-9 -translate-y-1/2 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground">
                {shown ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
              </button>
            </div>
            {caps && <p className="flex items-center gap-1.5 text-xs text-warning"><TriangleAlert className="size-3.5" /> Caps Lock is on.</p>}
          </div>
          {problem && <p role="alert" className="rounded-lg bg-destructive/10 px-3 py-2 text-sm text-destructive">{problem}</p>}
          <Button type="submit" size="lg" disabled={busy || !username || !password}>
            {busy ? <><Loader2 className="animate-spin" /> Signing in…</> : <><LogIn /> Sign in</>}
          </Button>
        </form>
      </div>
    </div>
  );
}
