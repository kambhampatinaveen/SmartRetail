import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Bell, CheckCheck } from "lucide-react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useLiveEventListener } from "@/hooks/useLiveEvents";
import {
  fetchNotifications,
  markAllNotificationsRead,
  markNotificationRead,
} from "@/lib/managerApi";
import type { NotificationItem } from "@/types/manager";

const POLL_INTERVAL_MS = 120_000;

function formatRelativeTime(iso: string): string {
  const date = new Date(iso);
  return date.toLocaleString("en-IN", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function NotificationBell() {
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const seenIdsRef = useRef<Set<number> | null>(null);

  const poll = useCallback(async () => {
    try {
      const data = await fetchNotifications({ filter: "all", page: 1, page_size: 10 });
      setItems(data.items);
      setUnreadCount(data.unread_count);

      if (seenIdsRef.current === null) {
        seenIdsRef.current = new Set(data.items.map((n) => n.id));
      } else {
        for (const n of data.items) {
          if (!seenIdsRef.current.has(n.id) && !n.is_read) {
            if (n.severity === "critical") {
              toast.error(n.title, { description: n.message });
            } else {
              toast.warning(n.title, { description: n.message });
            }
          }
          seenIdsRef.current.add(n.id);
        }
      }
    } catch {
      // Ignore transient polling failures
    }
  }, []);

  useEffect(() => {
    void poll();
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void poll();
    }, POLL_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [poll]);

  useLiveEventListener(
    useCallback(
      (ev) => {
        if (
          ev.type === "inventory_changed" ||
          ev.type === "product_status_changed" ||
          ev.type === "poll_refresh"
        ) {
          void poll();
        }
      },
      [poll]
    )
  );

  useEffect(() => {
    if (!open) return;
    const handleOutside = (event: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(event.target as Node)
      ) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", handleOutside);
    return () => document.removeEventListener("mousedown", handleOutside);
  }, [open]);

  const handleMarkRead = async (id: number) => {
    try {
      await markNotificationRead(id);
      await poll();
    } catch {
      toast.error("Failed to mark notification read.");
    }
  };

  const handleMarkAllRead = async () => {
    try {
      await markAllNotificationsRead();
      await poll();
      toast.success("All notifications marked as read.");
    } catch {
      toast.error("Failed to mark notifications read.");
    }
  };

  return (
    <div className="relative" ref={containerRef}>
      <Button
        variant="ghost"
        size="icon"
        onClick={() => {
          setOpen((prev) => !prev);
          if (!open) void poll();
        }}
        aria-label="Notifications"
        className="relative"
      >
        <Bell className="h-5 w-5" />
        {unreadCount > 0 && (
          <span className="absolute -right-0.5 -top-0.5 flex h-5 min-w-5 items-center justify-center rounded-full bg-destructive px-1 text-[10px] font-bold text-white">
            {unreadCount > 99 ? "99+" : unreadCount}
          </span>
        )}
      </Button>

      {open && (
        <div className="absolute right-0 z-50 mt-2 w-80 sm:w-96 rounded-xl border bg-card shadow-lg">
          <div className="flex items-center justify-between border-b px-4 py-3">
            <div className="flex items-center gap-2">
              <span className="text-sm font-semibold">Notifications</span>
              {unreadCount > 0 && (
                <Badge variant="destructive">{unreadCount} unread</Badge>
              )}
            </div>
            {unreadCount > 0 && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => void handleMarkAllRead()}
                className="h-7 px-2 text-xs"
              >
                <CheckCheck className="h-3.5 w-3.5" />
                Mark all read
              </Button>
            )}
          </div>

          <div className="max-h-80 overflow-y-auto divide-y">
            {items.length === 0 ? (
              <p className="px-4 py-8 text-center text-sm text-muted-foreground">
                No notifications yet.
              </p>
            ) : (
              items.map((n) => (
                <div
                  key={n.id}
                  className={`px-4 py-3 space-y-1.5 transition-colors ${
                    n.is_read ? "bg-card" : "bg-amber-50/40"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <p className="text-sm font-medium leading-snug">{n.title}</p>
                    {!n.is_read && (
                      <button
                        type="button"
                        onClick={() => void handleMarkRead(n.id)}
                        className="shrink-0 text-[11px] font-medium text-primary hover:underline cursor-pointer"
                      >
                        Mark read
                      </button>
                    )}
                  </div>
                  <p className="text-xs text-muted-foreground">{n.message}</p>
                  <div className="flex items-center justify-between gap-2 pt-0.5 text-[11px] text-muted-foreground">
                    <span>
                      {n.product_name ? `${n.product_name} · ` : ""}
                      {formatRelativeTime(n.created_at)}
                    </span>
                    <Link
                      to={
                        n.alert_type === "past_product"
                          ? "/manager/products?tab=past"
                          : n.alert_type === "weekly_report" ||
                              n.alert_type === "festival_alert" ||
                              n.alert_type === "stock_plan_due"
                            ? "/manager/notifications"
                            : "/manager/inventory"
                      }
                      onClick={() => setOpen(false)}
                      className="font-medium text-primary hover:underline"
                    >
                      {n.alert_type === "past_product"
                        ? "Past Products"
                        : n.alert_type === "weekly_report" ||
                            n.alert_type === "festival_alert" ||
                            n.alert_type === "stock_plan_due"
                          ? "Details"
                          : "Inventory"}
                    </Link>
                  </div>
                </div>
              ))
            )}
          </div>

          <div className="border-t px-4 py-2.5 text-center">
            <Link
              to="/manager/notifications"
              onClick={() => setOpen(false)}
              className="text-xs font-medium text-primary hover:underline"
            >
              View all notifications
            </Link>
          </div>
        </div>
      )}
    </div>
  );
}
