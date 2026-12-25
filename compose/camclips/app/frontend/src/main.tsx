import { QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Toaster } from "sonner";

import { App } from "./App";
import { AuthGate } from "./lib/auth";
import { queryClient } from "./lib/queries";
import "./lib/reload";
import "./index.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <AuthGate>
        <App />
      </AuthGate>
      {/* A popover: Modal puts it back above the window it opens. */}
      <div id="messages" popover="manual"><Toaster theme="dark" position="top-center" richColors closeButton /></div>
    </QueryClientProvider>
  </StrictMode>,
);
