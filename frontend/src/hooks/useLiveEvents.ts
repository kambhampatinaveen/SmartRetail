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

// Only poll when SSE stream is disconnected; keep interval gentle (60s).
const FALLBACK_POLL_MS = 60_000;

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

function invalidateForEvent(
  qc: ReturnType<typeof useQueryClient>,
  mode: "staff" | "public" | "customer",
  eventType: string
): void {
  if (mode === "staff") {
    switch (eventType) {
      case "sale_created":
        void qc.invalidateQueries({ queryKey: ["dashboard", "summary"] });
        void qc.invalidateQueries({ queryKey: ["dashboard", "charts"] });
        void qc.invalidateQueries({ queryKey: ["sales-history"] });
        void qc.invalidateQueries({ queryKey: ["pos-daily"] });
        void qc.invalidateQueries({ queryKey: ["inventory"] });
        break;
      case "order_created":
      case "order_status_changed":
        void qc.invalidateQueries({ queryKey: ["orders"] });
        void qc.invalidateQueries({ queryKey: ["dashboard", "summary"] });
        void qc.invalidateQueries({ queryKey: ["dashboard", "charts"] });
        void qc.invalidateQueries({ queryKey: ["sales-history"] });
        break;
      case "return_requested":
      case "return_status_changed":
        void qc.invalidateQueries({ queryKey: ["returns"] });
        void qc.invalidateQueries({ queryKey: ["orders"] });
        break;
      case "inventory_changed":
        void qc.invalidateQueries({ queryKey: ["inventory"] });
        void qc.invalidateQueries({ queryKey: ["dashboard", "summary"] });
        void qc.invalidateQueries({ queryKey: ["notifications"] });
        break;
      case "product_created":
      case "product_updated":
      case "product_status_changed":
        void qc.invalidateQueries({ queryKey: ["products"] });
        void qc.invalidateQueries({ queryKey: ["inventory"] });
        void qc.invalidateQueries({ queryKey: ["dashboard", "summary"] });
        break;
      default:
        // Gentle fallback poll only refreshes notifications & dashboard summary
        void qc.invalidateQueries({ queryKey: ["dashboard", "summary"] });
        void qc.invalidateQueries({ queryKey: ["notifications"] });
        break;
    }
  } else {
    void qc.invalidateQueries({ queryKey: ["store-products"] });
    if (eventType === "catalog_changed" || eventType === "product_created" || eventType === "product_status_changed") {
      void qc.invalidateQueries({ queryKey: ["store-categories"] });
    }
    if (mode === "customer" && (eventType === "order_status_changed" || eventType === "return_status_changed")) {
      void qc.invalidateQueries({ queryKey: ["customer-orders"] });
      void qc.invalidateQueries({ queryKey: ["customer-returns"] });
    }
  }
}

/**
 * Subscribe to backend SSE stream (`staff` authenticated or `public` storefront).
 * - Selectively invalidates only affected TanStack Query caches (debounced).
 * - Falls back to gentle 60s polling only while disconnected.
 */
export function useLiveEvents(mode: "staff" | "public" | "customer"): { isLive: boolean } {
  const qc = useQueryClient();
  const [isLive, setIsLive] = useState(false);

  useEffect(() => {
    let active = true;
    let pollTimer: number | null = null;
    let debounceTimer: number | null = null;
    const controller = new AbortController();

    const triggerRefetch = (payload: LiveEventPayload) => {
      if (debounceTimer !== null) window.clearTimeout(debounceTimer);
      debounceTimer = window.setTimeout(() => {
        if (!active) return;
        invalidateForEvent(qc, mode, payload.type);
        dispatchLiveEvent(payload);
      }, 400);
    };

    const startFallbackPoll = () => {
      if (pollTimer !== null) return;
      pollTimer = window.setInterval(() => {
        if (active && document.visibilityState === "visible") {
          triggerRefetch({ type: "poll_refresh" });
        }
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
          return 10_000;
        },
      }).catch(() => {
        if (active) {
          setIsLive(false);
          startFallbackPoll();
        }
      });
    };

    connect();

    return () => {
      active = false;
      stopFallbackPoll();
      if (debounceTimer !== null) window.clearTimeout(debounceTimer);
      controller.abort();
    };
  }, [mode, qc]);

  return { isLive };
}
