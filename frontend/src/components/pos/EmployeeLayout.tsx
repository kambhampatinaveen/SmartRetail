import { useCallback, useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { Bell, CheckCheck, LogOut } from "lucide-react";
import { toast } from "sonner";

import { LiveIndicator } from "@/components/LiveIndicator";
import { useAuth } from "@/context/AuthContext";
import {
  useLiveEventListener,
  useLiveEvents,
  type LiveEventPayload,
} from "@/hooks/useLiveEvents";
import {
  fetchStaffNotifications,
  fetchUnpackedOrdersCount,
  markAllStaffNotificationsRead,
  markStaffNotificationRead,
  type StaffOrderNotification,
} from "@/lib/shopApi";
import { cn } from "@/lib/utils";

const EMPLOYEE_NAV = [
  { to: "/employee", label: "Overview", end: true },
  { to: "/employee/billing", label: "Billing", end: false },
  { to: "/employee/products", label: "Products", end: false },
  { to: "/employee/inventory", label: "Inventory", end: false },
  { to: "/employee/orders", label: "Orders", end: false, isOrders: true },
  { to: "/employee/daily-history", label: "Daily History", end: false },
  { to: "/employee/returns", label: "Returns", end: false },
];

export function EmployeeLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const { isLive } = useLiveEvents("staff");
  const [unpackedCount, setUnpackedCount] = useState(0);
  const [notifOpen, setNotifOpen] = useState(false);
  const [notifs, setNotifs] = useState<StaffOrderNotification[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const notifRef = useRef<HTMLDivElement | null>(null);

  const loadUnpackedCount = useCallback(async () => {
    try {
      setUnpackedCount(await fetchUnpackedOrdersCount());
    } catch {
      // ignore transient errors
    }
  }, []);

  const loadNotifications = useCallback(async () => {
    try {
      const data = await fetchStaffNotifications();
      setNotifs(data.items);
      setUnreadCount(data.unread_count);
    } catch {
      // ignore transient errors
    }
  }, []);

  useEffect(() => {
    void loadUnpackedCount();
    void loadNotifications();
  }, [loadUnpackedCount, loadNotifications]);

  useEffect(() => {
    if (!notifOpen) return;
    const handleOutside = (ev: MouseEvent) => {
      if (notifRef.current && !notifRef.current.contains(ev.target as Node)) {
        setNotifOpen(false);
      }
    };
    document.addEventListener("mousedown", handleOutside);
    return () => document.removeEventListener("mousedown", handleOutside);
  }, [notifOpen]);

  useLiveEventListener(
    useCallback(
      (ev: LiveEventPayload) => {
        if (ev.type === "order_created") {
          const num = ev.order_number ? `#${ev.order_number}` : "";
          toast.info(`New online order ${num}`.trim());
          void loadUnpackedCount();
          void loadNotifications();
        } else if (ev.type === "return_requested") {
          const num = ev.order_number ? `#${ev.order_number}` : "";
          toast.info(`New return request ${num}`.trim());
          void loadNotifications();
        } else if (
          ev.type === "order_status_changed" ||
          ev.type === "return_status_changed" ||
          ev.type === "poll_refresh" ||
          ev.type === "window_focus"
        ) {
          void loadUnpackedCount();
          void loadNotifications();
        }
      },
      [loadUnpackedCount, loadNotifications]
    )
  );

  const handleLogout = () => {
    logout();
    navigate("/", { replace: true });
  };

  return (
    <div className="kv-surface min-h-screen flex flex-col overflow-x-hidden">
      <header className="no-print sticky top-0 z-30 border-b border-[var(--kv-hairline)] bg-[var(--kv-bg)]/95 backdrop-blur-sm">
        <div className="mx-auto flex h-16 max-w-[1440px] items-center justify-between gap-3 px-4 sm:px-6">
          <div className="flex items-center gap-3 min-w-0">
            <NavLink
              to="/employee"
              className="kv-display text-lg sm:text-xl tracking-wide text-[var(--kv-ink)] shrink-0"
            >
              SAI <span className="text-[var(--kv-cobalt)]">SMARTRETAIL</span>
            </NavLink>

            <nav className="hidden lg:flex items-center gap-0.5" aria-label="Employee navigation">
              {EMPLOYEE_NAV.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  className={({ isActive }) =>
                    cn(
                      "kv-mono inline-flex items-center gap-1.5 px-2.5 py-1.5 text-[10px] font-medium rounded-full transition-colors whitespace-nowrap",
                      isActive
                        ? "bg-[var(--kv-wash)] text-[var(--kv-cobalt)]"
                        : "text-[var(--kv-muted-1)] hover:text-[var(--kv-ink)]"
                    )
                  }
                >
                  <span>{item.label}</span>
                  {item.isOrders && unpackedCount > 0 && (
                    <span className="inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-[var(--kv-cobalt)] px-1 text-[9px] font-bold text-white tabular-nums">
                      {unpackedCount}
                    </span>
                  )}
                </NavLink>
              ))}
            </nav>
          </div>

          <div className="flex items-center gap-2.5 shrink-0">
            <LiveIndicator isLive={isLive} />

            {/* Employee Order Notification Bell */}
            <div className="relative" ref={notifRef}>
              <button
                type="button"
                onClick={() => {
                  setNotifOpen((prev) => !prev);
                  if (!notifOpen) void loadNotifications();
                }}
                aria-label="Order notifications"
                className="relative inline-flex h-8 w-8 items-center justify-center rounded-full border border-[var(--kv-hairline)] bg-white text-[var(--kv-ink)] hover:border-[var(--kv-cobalt)] transition-colors cursor-pointer"
              >
                <Bell className="h-4 w-4" />
                {unreadCount > 0 && (
                  <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-[var(--kv-cobalt)] px-1 text-[9px] font-bold text-white tabular-nums">
                    {unreadCount > 99 ? "99+" : unreadCount}
                  </span>
                )}
              </button>

              {notifOpen && (
                <div className="absolute right-0 z-50 mt-2 w-80 border border-[var(--kv-hairline)] bg-white shadow-lg">
                  <div className="flex items-center justify-between border-b border-[var(--kv-hairline)] px-3.5 py-2.5">
                    <span className="kv-mono text-[10px] font-semibold">
                      Order Alerts ({unreadCount})
                    </span>
                    {unreadCount > 0 && (
                      <button
                        type="button"
                        onClick={async () => {
                          await markAllStaffNotificationsRead();
                          void loadNotifications();
                        }}
                        className="inline-flex items-center gap-1 kv-mono text-[10px] text-[var(--kv-cobalt)] hover:underline cursor-pointer"
                      >
                        <CheckCheck className="h-3 w-3" />
                        Mark all read
                      </button>
                    )}
                  </div>
                  <div className="max-h-72 overflow-y-auto divide-y divide-[var(--kv-hairline)]">
                    {notifs.length === 0 ? (
                      <p className="px-4 py-6 text-center text-xs text-[var(--kv-muted-2)]">
                        No order notifications yet.
                      </p>
                    ) : (
                      notifs.map((n) => (
                        <button
                          key={n.id}
                          type="button"
                          onClick={async () => {
                            if (!n.is_read) {
                              await markStaffNotificationRead(n.id).catch(() => {});
                              void loadNotifications();
                            }
                            setNotifOpen(false);
                            navigate(
                              n.order_id
                                ? `/employee/orders?order_id=${n.order_id}`
                                : "/employee/orders"
                            );
                          }}
                          className={`w-full text-left px-3.5 py-2.5 space-y-0.5 hover:bg-[var(--kv-wash)]/50 transition-colors cursor-pointer ${
                            n.is_read ? "bg-white" : "bg-[#eef2ff]/60"
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <p className="text-xs font-semibold text-[var(--kv-ink)]">{n.title}</p>
                            {!n.is_read && (
                              <span className="h-2 w-2 rounded-full bg-[var(--kv-cobalt)] shrink-0" />
                            )}
                          </div>
                          <p className="text-[11px] text-[var(--kv-muted-1)]">{n.message}</p>
                          <p className="kv-mono text-[9px] text-[var(--kv-muted-2)]">
                            {new Date(n.created_at).toLocaleString("en-IN")}
                          </p>
                        </button>
                      ))
                    )}
                  </div>
                </div>
              )}
            </div>

            {user && (
              <div className="hidden sm:block text-right leading-tight">
                <p className="text-xs font-semibold text-[var(--kv-ink)]">{user.name}</p>
                <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
                  {user.role}
                </p>
              </div>
            )}
            <button
              type="button"
              onClick={handleLogout}
              className="kv-btn-secondary !px-3 !py-1.5 !text-[10px]"
            >
              <LogOut className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Logout</span>
            </button>
          </div>
        </div>

        {/* Scrollable mobile/tablet sub-nav strip */}
        <nav
          className="flex lg:hidden items-center gap-1 overflow-x-auto border-t border-[var(--kv-hairline)] px-3 py-2"
          aria-label="Mobile employee navigation"
        >
          {EMPLOYEE_NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                cn(
                  "kv-mono inline-flex shrink-0 items-center gap-1.5 px-2.5 py-1.5 text-[10px] font-medium rounded-full transition-colors whitespace-nowrap",
                  isActive
                    ? "bg-[var(--kv-wash)] text-[var(--kv-cobalt)]"
                    : "text-[var(--kv-muted-1)]"
                )
              }
            >
              <span>{item.label}</span>
              {item.isOrders && unpackedCount > 0 && (
                <span className="inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-[var(--kv-cobalt)] px-1 text-[9px] font-bold text-white tabular-nums">
                  {unpackedCount}
                </span>
              )}
            </NavLink>
          ))}
        </nav>
      </header>

      <main className="flex-1 mx-auto w-full max-w-[1440px] px-4 py-6 sm:px-6">
        <Outlet />
      </main>
    </div>
  );
}
