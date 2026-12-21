import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Bell, CheckCheck, ChevronLeft, ChevronRight } from "lucide-react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { useLiveEventListener } from "@/hooks/useLiveEvents";
import { extractApiError } from "@/lib/api";
import {
  fetchNotifications,
  markAllNotificationsRead,
  markNotificationRead,
} from "@/lib/managerApi";
import type { NotificationItem } from "@/types/manager";

type FilterType =
  | "all"
  | "unread"
  | "low_stock"
  | "out_of_stock"
  | "past_product"
  | "weekly_report"
  | "festival_alert"
  | "stock_plan_due";

const FILTERS: Array<[FilterType, string]> = [
  ["all", "All"],
  ["unread", "Unread"],
  ["low_stock", "Low Stock"],
  ["out_of_stock", "Out of Stock"],
  ["past_product", "Past Products"],
  ["weekly_report", "Weekly Reports"],
  ["festival_alert", "Festival Alerts"],
  ["stock_plan_due", "Stock Plan Due"],
];

export function NotificationsPage() {
  const [filter, setFilter] = useState<FilterType>("all");
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await fetchNotifications({ filter, page, page_size: 20 });
      setItems(data.items);
      setUnreadCount(data.unread_count);
      setTotal(data.total);
      setTotalPages(data.total_pages);
    } catch (err) {
      toast.error(extractApiError(err, "Failed to load notifications."));
    } finally {
      setLoading(false);
    }
  }, [filter, page]);

  useEffect(() => {
    void load();
  }, [load]);

  useLiveEventListener(
    useCallback(() => {
      void load();
    }, [load])
  );

  const handleMarkRead = async (id: number) => {
    try {
      await markNotificationRead(id);
      await load();
    } catch (err) {
      toast.error(extractApiError(err, "Failed to mark read."));
    }
  };

  const handleMarkAll = async () => {
    try {
      await markAllNotificationsRead();
      toast.success("All notifications marked as read.");
      await load();
    } catch (err) {
      toast.error(extractApiError(err, "Failed to mark all read."));
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Notifications</h1>
          <p className="text-sm text-muted-foreground">
            Low stock, out of stock, and auto-removed past product alerts ({unreadCount} unread).
          </p>
        </div>
        {unreadCount > 0 && (
          <Button variant="outline" size="sm" onClick={() => void handleMarkAll()}>
            <CheckCheck className="h-4 w-4" />
            Mark all as read
          </Button>
        )}
      </div>

      <div className="flex flex-wrap gap-2">
        {FILTERS.map(([key, label]) => (
          <Button
            key={key}
            variant={filter === key ? "default" : "outline"}
            size="sm"
            onClick={() => {
              setFilter(key);
              setPage(1);
            }}
          >
            {label}
          </Button>
        ))}
      </div>

      <Card>
        <CardContent className="p-0">
          {loading ? (
            <p className="p-8 text-center text-sm text-muted-foreground">
              Loading notifications...
            </p>
          ) : items.length === 0 ? (
            <div className="flex flex-col items-center justify-center p-12 text-center">
              <Bell className="mb-3 h-10 w-10 text-muted-foreground/40" />
              <p className="font-medium">No notifications found</p>
              <p className="text-sm text-muted-foreground">
                The inventory monitoring agent will notify you here whenever stock drops.
              </p>
            </div>
          ) : (
            <div className="divide-y">
              {items.map((n) => (
                <div
                  key={n.id}
                  className={`flex flex-col gap-2 p-4 sm:flex-row sm:items-center sm:justify-between ${
                    n.is_read ? "bg-card" : "bg-amber-50/40"
                  }`}
                >
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium text-sm">{n.title}</span>
                      <Badge
                        variant={
                          n.alert_type === "past_product" ||
                          n.alert_type === "out_of_stock"
                            ? "destructive"
                            : "warning"
                        }
                      >
                        {n.alert_type.replace(/_/g, " ").toUpperCase()}
                      </Badge>
                      {n.is_resolved && (
                        <Badge variant="secondary">Resolved</Badge>
                      )}
                      {!n.is_read && <Badge variant="default">Unread</Badge>}
                    </div>
                    <p className="text-sm text-muted-foreground">{n.message}</p>
                    <p className="text-xs text-muted-foreground">
                      {n.product_name ? `${n.product_name} · ` : ""}
                      {new Date(n.created_at).toLocaleString("en-IN")}
                    </p>
                  </div>

                  <div className="flex items-center gap-2 shrink-0">
                    <Button asChild variant="outline" size="sm">
                      <Link
                        to={
                          n.alert_type === "past_product"
                            ? "/manager/products?tab=past"
                            : n.alert_type === "weekly_report"
                              ? "/manager/ai-insights?tab=weekly"
                              : n.alert_type === "festival_alert" ||
                                  n.alert_type === "stock_plan_due"
                                ? "/manager/ai-insights?tab=festivals"
                                : "/manager/inventory"
                        }
                      >
                        {n.alert_type === "past_product"
                          ? "Past Products"
                          : n.alert_type === "weekly_report" ||
                              n.alert_type === "festival_alert" ||
                              n.alert_type === "stock_plan_due"
                            ? "Open AI Insights"
                            : "Open Inventory"}
                      </Link>
                    </Button>
                    {!n.is_read && (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => void handleMarkRead(n.id)}
                      >
                        Mark read
                      </Button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      {totalPages > 1 && (
        <div className="flex items-center justify-between text-sm text-muted-foreground">
          <span>
            Page {page} of {totalPages} ({total} notifications)
          </span>
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={page <= 1}
              onClick={() => setPage((p) => p - 1)}
            >
              <ChevronLeft className="h-4 w-4" />
              Prev
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={page >= totalPages}
              onClick={() => setPage((p) => p + 1)}
            >
              Next
              <ChevronRight className="h-4 w-4" />
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
