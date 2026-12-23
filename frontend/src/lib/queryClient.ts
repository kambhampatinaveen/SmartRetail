import { QueryClient } from "@tanstack/react-query";

/**
 * Shared TanStack Query cache configuration:
 * - Returning to a visited page renders cached data instantly (staleTime: 60s).
 * - Disables aggressive refetchOnWindowFocus so alt-tabbing doesn't spam Aiven.
 * - Live SSE events selectively invalidate only the affected query keys.
 */
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 60_000,
      gcTime: 10 * 60_000,
      refetchOnWindowFocus: false,
      retry: 1,
    },
  },
});
