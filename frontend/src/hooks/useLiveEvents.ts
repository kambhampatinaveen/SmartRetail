import { useEffect, useState } from "react";
import { fetchEventSource } from "@microsoft/fetch-event-source";
import { useQueryClient } from "@tanstack/react-query";

import { API_URL, TOKEN_STORAGE_KEY } from "@/lib/api";

export const LIVE_EVENT_NAME = "smartretail:live-event";

export interface LiveEventPayload {
  type: string;
  id?: number;
  reason?: string;
  order_number?: string;
  status?: string;
  ts?: number;
}

const FALLBACK_POLL_MS = 15_000;

export function dispatchLiveEvent(detail: LiveEventPayload): void {
  window.dispatchEvent(new CustomEvent<LiveEventPayload>(LIVE_EVENT_NAME, { detail }));
}

export function useLiveEventListener(onEvent: (ev: LiveEventPayload) => void): void {
  useEffect(() => {
    const handler = (event: Event) => {
      const custom = event as CustomEvent<LiveEventPayload>;
      onEvent(custom.detail ?? { type: "refresh" });
    };
    window.addEventListener(LIVE_EVENT_NAME, handler);
    return () => window.removeEventListener(LIVE_EVENT_NAME, handler);
  }, [onEvent]);
}

/**
 * Subscribe to backend SSE stream (`staff` authenticated or `public` storefront).
 * - Invalidates React Query caches & broadcasts `smartretail:live-event`.
 * - Falls back to polling every 15s while disconnected.
 * - Refetches on window focus / tab visibility restore.
 */
export function useLiveEvents(mode: "staff" | "public" | "customer"): { isLive: boolean } {
  const qc = useQueryClient();
  const [isLive, setIsLive] = useState(false);

  useEffect(() => {
    let active = true;
    let pollTimer: number | null = null;
    const controller = new AbortController();

    const triggerRefetch = (payload: LiveEventPayload) => {
      if (mode === "staff") {
        void qc.invalidateQueries({ queryKey: ["products"] });
        void qc.invalidateQueries({ queryKey: ["product-catalog"] });
        void qc.invalidateQueries({ queryKey: ["inventory"] });
        void qc.invalidateQueries({ queryKey: ["dashboard"] });
        void qc.invalidateQueries({ queryKey: ["notifications"] });
        void qc.invalidateQueries({ queryKey: ["pos-daily"] });
        void qc.invalidateQueries({ queryKey: ["sales-history"] });
        void qc.invalidateQueries({ queryKey: ["orders"] });
        void qc.invalidateQueries({ queryKey: ["returns"] });
        void qc.invalidateQueries({ queryKey: ["analytics"] });
        void qc.invalidateQueries({ queryKey: ["ai-insights"] });
      } else {
        void qc.invalidateQueries({ queryKey: ["store-products"] });
        void qc.invalidateQueries({ queryKey: ["store-categories"] });
        void qc.invalidateQueries({ queryKey: ["cart"] });
        if (mode === "customer") {
          void qc.invalidateQueries({ queryKey: ["customer-orders"] });
          void qc.invalidateQueries({ queryKey: ["customer-returns"] });
        }
      }
      dispatchLiveEvent(payload);
    };

    const startFallbackPoll = () => {
      if (pollTimer !== null) return;
      pollTimer = window.setInterval(() => {
        if (active) triggerRefetch({ type: "poll_refresh" });
      }, FALLBACK_POLL_MS);
    };

    const stopFallbackPoll = () => {
      if (pollTimer !== null) {
        window.clearInterval(pollTimer);
        pollTimer = null;
      }
    };

    const url =
      mode === "staff"
        ? `${API_URL}/api/events/stream`
        : mode === "customer"
          ? `${API_URL}/api/events/customer-stream`
          : `${API_URL}/api/events/public-stream`;
    const token =
      mode === "staff" || mode === "customer" ? localStorage.getItem(TOKEN_STORAGE_KEY) : null;

    if ((mode === "staff" || mode === "customer") && !token) {
      setIsLive(false);
      return;
    }

    const connect = () => {
      void fetchEventSource(url, {
        signal: controller.signal,
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        openWhenHidden: false,
        async onopen(response) {
          if (response.ok && active) {
            setIsLive(true);
            stopFallbackPoll();
            return;
          }
          if (active) {
            setIsLive(false);
            startFallbackPoll();
          }
          throw new Error(`SSE open failed (${response.status})`);
        },
        onmessage(ev) {
          if (!active) return;
          if (ev.event === "connected") {
            setIsLive(true);
            stopFallbackPoll();
            return;
          }
          if (!ev.data) return;
          try {
            const parsed = JSON.parse(ev.data) as LiveEventPayload;
            triggerRefetch(parsed);
          } catch {
            triggerRefetch({ type: ev.event || "refresh" });
          }
        },
        onclose() {
          if (!active) return;
          setIsLive(false);
          startFallbackPoll();
        },
        onerror() {
          if (!active) return;
          setIsLive(false);
          startFallbackPoll();
          // Return retry delay (ms) instead of throwing to auto-reconnect.
          return 4000;
        },
      }).catch(() => {
        if (active) {
          setIsLive(false);
          startFallbackPoll();
        }
      });
    };

    connect();

    const handleVisibilityOrFocus = () => {
      if (document.visibilityState === "visible") {
        triggerRefetch({ type: "window_focus" });
      }
    };
    window.addEventListener("focus", handleVisibilityOrFocus);
    document.addEventListener("visibilitychange", handleVisibilityOrFocus);

    return () => {
      active = false;
      stopFallbackPoll();
      controller.abort();
      window.removeEventListener("focus", handleVisibilityOrFocus);
      document.removeEventListener("visibilitychange", handleVisibilityOrFocus);
    };
  }, [mode, qc]);

  return { isLive };
}
