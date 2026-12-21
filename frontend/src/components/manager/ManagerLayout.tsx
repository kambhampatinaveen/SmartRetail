import { useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import {
  Bell,
  Boxes,
  FolderKanban,
  LayoutDashboard,
  LogOut,
  Menu,
  Package,
  ReceiptText,
  Settings,
  ShoppingBag,
  Sparkles,
  Store,
  Truck,
  Users,
  X,
} from "lucide-react";

import { LiveIndicator } from "@/components/LiveIndicator";
import { NotificationBell } from "@/components/manager/NotificationBell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/context/AuthContext";
import { useLiveEvents } from "@/hooks/useLiveEvents";
import { cn } from "@/lib/utils";
import { formatRoleLabel } from "@/types/auth";

const NAV_ITEMS = [
  { to: "/manager", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/manager/orders", label: "Online Orders", icon: ShoppingBag, end: false },
  { to: "/manager/products", label: "Products", icon: Package, end: false },
  { to: "/manager/inventory", label: "Inventory", icon: Boxes, end: false },
  { to: "/manager/categories", label: "Categories", icon: FolderKanban, end: false },
  { to: "/manager/sales-history", label: "Sales History", icon: ReceiptText, end: false },
  { to: "/manager/ai-insights", label: "AI Intelligence", icon: Sparkles, end: false },
  { to: "/manager/notifications", label: "Notifications", icon: Bell, end: false },
  { to: "/manager/employees", label: "Employees", icon: Users, end: false },
  { to: "/manager/suppliers", label: "Suppliers", icon: Truck, end: false },
  { to: "/manager/settings", label: "Shop Settings", icon: Settings, end: false },
];

export function ManagerLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [mobileOpen, setMobileOpen] = useState(false);
  const { isLive } = useLiveEvents("staff");

  const handleLogout = () => {
    logout();
    navigate("/", { replace: true });
  };

  const sidebarContent = (
    <div className="flex h-full flex-col">
      <div className="flex h-16 items-center justify-between border-b px-5">
        <div className="flex items-center gap-2 font-semibold tracking-tight">
          <Store className="h-5 w-5" />
          <span>Sai SmartRetail</span>
        </div>
        <button
          type="button"
          className="rounded-md p-1 text-muted-foreground hover:bg-accent lg:hidden"
          onClick={() => setMobileOpen(false)}
          aria-label="Close navigation menu"
        >
          <X className="h-5 w-5" />
        </button>
      </div>

      <nav className="flex-1 space-y-1 overflow-y-auto p-3">
        {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            onClick={() => setMobileOpen(false)}
            className={({ isActive }) =>
              cn(
                "flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors",
                isActive
                  ? "bg-primary text-primary-foreground shadow-xs"
                  : "text-muted-foreground hover:bg-accent hover:text-accent-foreground"
              )
            }
          >
            <Icon className="h-4 w-4 shrink-0" />
            <span>{label}</span>
          </NavLink>
        ))}
      </nav>

      <div className="border-t p-4 space-y-3">
        {user && (
          <div className="space-y-1">
            <div className="flex items-center justify-between gap-2">
              <p className="truncate text-sm font-medium">{user.name}</p>
              <Badge variant="secondary" className="shrink-0">
                {formatRoleLabel(user.role)}
              </Badge>
            </div>
            <p className="truncate text-xs text-muted-foreground">{user.email}</p>
            {user.shop_name && (
              <p className="truncate text-[11px] font-medium text-primary">
                {user.shop_name}
              </p>
            )}
          </div>
        )}
        <Button
          variant="outline"
          size="sm"
          className="w-full justify-start"
          onClick={handleLogout}
        >
          <LogOut className="h-4 w-4" />
          Log out
        </Button>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen bg-background flex">
      {/* Desktop sidebar */}
      <aside className="hidden lg:fixed lg:inset-y-0 lg:left-0 lg:flex lg:w-64 lg:flex-col lg:border-r lg:bg-card">
        {sidebarContent}
      </aside>

      {/* Mobile sidebar drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-40 flex lg:hidden">
          <div
            className="fixed inset-0 bg-black/40"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative z-50 flex w-64 max-w-[80vw] flex-col border-r bg-card shadow-xl">
            {sidebarContent}
          </aside>
        </div>
      )}

      {/* Main area */}
      <div className="flex flex-1 flex-col lg:pl-64 min-w-0">
        <header className="sticky top-0 z-30 flex h-16 items-center justify-between gap-3 border-b bg-card/90 px-4 sm:px-6 backdrop-blur-sm">
          <div className="flex items-center gap-3">
            <Button
              variant="ghost"
              size="icon"
              className="lg:hidden"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation menu"
            >
              <Menu className="h-5 w-5" />
            </Button>
            <span className="font-semibold tracking-tight lg:text-sm lg:text-muted-foreground">
              Manager Portal
            </span>
          </div>
          <div className="flex items-center gap-2">
            <LiveIndicator isLive={isLive} />
            <NotificationBell />
          </div>
        </header>

        <main className="flex-1 p-4 sm:p-6 lg:p-8 max-w-7xl w-full mx-auto">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
