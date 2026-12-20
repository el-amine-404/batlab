/** The sign-in screen until someone is signed in, then the page. */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, RotateCw, WifiOff } from "lucide-react";
import { createContext, type ReactNode, useContext, useEffect } from "react";

import { Button } from "@/components/ui/button";
import { SignInScreen } from "@/pages/SignIn";

import { api, errorText, type Me, SIGNED_OUT } from "./api";
import { keys, queryClient } from "./queries";

const MeContext = createContext<Me | null>(null);

export function useMe(): Me {
  const me = useContext(MeContext);
  if (!me) throw new Error("useMe outside the AuthGate");
  return me;
}

export function restart(): void {
  queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== keys.auth[0] });
  void queryClient.invalidateQueries({ queryKey: keys.auth });
}

export async function signOut(): Promise<void> {
  try {
    await api.logout();
  } finally {
    restart();
  }
}

export function AuthGate({ children }: { children: ReactNode }) {
  const client = useQueryClient();
  const state = useQuery({ queryKey: keys.auth, queryFn: api.authState, staleTime: Infinity, retry: 1 });

  useEffect(() => {
    const ended = () => void client.invalidateQueries({ queryKey: keys.auth });
    window.addEventListener(SIGNED_OUT, ended);
    return () => window.removeEventListener(SIGNED_OUT, ended);
  }, [client]);

  if (state.isPending) {
    return (
      <div className="flex min-h-dvh items-center justify-center text-sm text-muted-foreground" role="status">
        <Loader2 className="mr-2 size-4 animate-spin" /> Opening camclips…
      </div>
    );
  }
  if (state.error) {
    return (
      <div className="flex min-h-dvh flex-col items-center justify-center gap-4 p-6 text-center" role="alert">
        <span className="flex size-12 items-center justify-center rounded-full bg-destructive/10 text-destructive">
          <WifiOff className="size-5" />
        </span>
        <p className="max-w-xs text-sm text-muted-foreground">{errorText(state.error, "Couldn't open camclips.")}</p>
        <Button variant="secondary" onClick={() => void state.refetch()}>
          <RotateCw /> Try again
        </Button>
      </div>
    );
  }
  if (!state.data.me) return <SignInScreen />;
  return <MeContext.Provider value={state.data.me}>{children}</MeContext.Provider>;
}
