import { QueryClient } from "@tanstack/react-query";

import { ApiError } from "./api";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 20_000,
      retry: (count, error) => count < 2 && !(error instanceof ApiError && [401, 403, 404, 422].includes(error.status)),
      refetchOnWindowFocus: true,
    },
  },
});

export const keys = {
  auth: ["auth"] as const,
  overview: ["overview"] as const,
  timeline: ["timeline"] as const,
  device: ["device"] as const,
  jobs: ["jobs"] as const,
  clips: ["clips"] as const,
};
