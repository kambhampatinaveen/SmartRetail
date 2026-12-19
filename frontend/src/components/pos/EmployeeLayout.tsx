import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { LogOut } from "lucide-react";

import { LiveIndicator } from "@/components/LiveIndicator";
import { useAuth } from "@/context/AuthContext";
import { useLiveEvents } from "@/hooks/useLiveEvents";
import { cn } from "@/lib/utils";

const EMPLOYEE_NAV = [
  { to: "/employee", label: "Overview", end: true },
  { to: "/employee/billing", label: "Billing", end: false },
  { to: "/employee/products", label: "Products", end: false },
  { to: "/employee/inventory", label: "Inventory", end: false },
  { to: "/employee/orders", label: "Orders", end: false },
  { to: "/employee/daily-history", label: "Daily History", end: false },
  { to: "/employee/returns", label: "Returns", end: false },
];

export function EmployeeLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const { isLive } = useLiveEvents("staff");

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
                      "kv-mono px-2.5 py-1.5 text-[10px] font-medium rounded-full transition-colors whitespace-nowrap",
                      isActive
                        ? "bg-[var(--kv-wash)] text-[var(--kv-cobalt)]"
                        : "text-[var(--kv-muted-1)] hover:text-[var(--kv-ink)]"
                    )
                  }
                >
                  {item.label}
                </NavLink>
              ))}
            </nav>
          </div>

          <div className="flex items-center gap-2.5 shrink-0">
            <LiveIndicator isLive={isLive} />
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
                  "kv-mono shrink-0 px-2.5 py-1.5 text-[10px] font-medium rounded-full transition-colors whitespace-nowrap",
                  isActive
                    ? "bg-[var(--kv-wash)] text-[var(--kv-cobalt)]"
                    : "text-[var(--kv-muted-1)]"
                )
              }
            >
              {item.label}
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
