import { useEffect, useState, type FormEvent } from "react";
import { Link, NavLink, Outlet, useNavigate } from "react-router-dom";
import { LogOut, Search, ShoppingBag, User as UserIcon } from "lucide-react";

import { LiveIndicator } from "@/components/LiveIndicator";
import { CartDrawer } from "@/components/shop/CartDrawer";
import { useAuth } from "@/context/AuthContext";
import { useCart } from "@/context/CartContext";
import { useLiveEvents } from "@/hooks/useLiveEvents";
import { fetchStoreInfo } from "@/lib/shopApi";
import { cn } from "@/lib/utils";
import { getPortalHomePath } from "@/types/auth";
import type { PublicShopDetail } from "@/types/shop";

export function ShopLayout() {
  const { user, isAuthenticated, logout } = useAuth();
  const { itemCount, openDrawer } = useCart();
  const navigate = useNavigate();

  const isStaff = isAuthenticated && user && (user.role === "manager" || user.role === "employee");
  const isCustomer = isAuthenticated && user?.role === "customer";
  const [store, setStore] = useState<PublicShopDetail | null>(null);
  const [search, setSearch] = useState("");
  const { isLive } = useLiveEvents(isCustomer ? "customer" : "public");

  useEffect(() => {
    fetchStoreInfo()
      .then(setStore)
      .catch(() => setStore(null));
  }, []);

  const storeName = store?.name || "Sai SmartRetail";

  const handleSearch = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const q = search.trim();
    navigate(q ? `/shop/products?search=${encodeURIComponent(q)}` : "/shop/products");
  };

  return (
    <div className="kv-surface min-h-screen flex flex-col overflow-x-hidden">
      <header className="sticky top-0 z-30 border-b border-[var(--kv-hairline)] bg-white/95 backdrop-blur-sm">
        <div className="mx-auto flex h-16 max-w-[1440px] items-center justify-between gap-3 px-4 sm:px-6">
          <div className="flex items-center gap-4 min-w-0 shrink-0">
            <Link
              to="/shop"
              className="kv-display text-lg sm:text-xl tracking-wide text-[var(--kv-ink)] truncate max-w-[180px] sm:max-w-[260px]"
            >
              {storeName}
            </Link>

            <nav className="hidden md:flex items-center gap-1">
              <NavLink
                to="/shop/products"
                className={({ isActive }) =>
                  cn(
                    "kv-mono px-3 py-1.5 text-[11px] rounded-full transition-colors",
                    isActive
                      ? "bg-[var(--kv-wash)] text-[var(--kv-cobalt)]"
                      : "text-[var(--kv-muted-1)] hover:text-[var(--kv-ink)]"
                  )
                }
              >
                Shop
              </NavLink>
              {isCustomer && (
                <>
                  <NavLink
                    to="/shop/orders"
                    className={({ isActive }) =>
                      cn(
                        "kv-mono px-3 py-1.5 text-[11px] rounded-full transition-colors",
                        isActive
                          ? "bg-[var(--kv-wash)] text-[var(--kv-cobalt)]"
                          : "text-[var(--kv-muted-1)] hover:text-[var(--kv-ink)]"
                      )
                    }
                  >
                    Orders
                  </NavLink>
                  <NavLink
                    to="/shop/insights"
                    className={({ isActive }) =>
                      cn(
                        "kv-mono px-3 py-1.5 text-[11px] rounded-full transition-colors",
                        isActive
                          ? "bg-[var(--kv-wash)] text-[var(--kv-cobalt)]"
                          : "text-[var(--kv-muted-1)] hover:text-[var(--kv-ink)]"
                      )
                    }
                  >
                    My Insights
                  </NavLink>
                  <NavLink
                    to="/shop/account"
                    className={({ isActive }) =>
                      cn(
                        "kv-mono px-3 py-1.5 text-[11px] rounded-full transition-colors whitespace-nowrap",
                        isActive
                          ? "bg-[var(--kv-wash)] text-[var(--kv-cobalt)]"
                          : "text-[var(--kv-muted-1)] hover:text-[var(--kv-ink)]"
                      )
                    }
                  >
                    My Account
                  </NavLink>
                </>
              )}
            </nav>
          </div>

          <form
            onSubmit={handleSearch}
            className="hidden sm:flex flex-1 max-w-xs relative mx-2"
          >
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--kv-muted-2)]" />
            <input
              type="text"
              placeholder="Search products..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full rounded-full border border-[var(--kv-hairline)] bg-[var(--kv-wash)]/40 pl-9 pr-4 py-1.5 text-sm focus:border-[var(--kv-cobalt)] focus:bg-white focus:outline-none"
            />
          </form>

          <div className="flex items-center gap-2 shrink-0">
            <span className="hidden sm:inline-flex">
              <LiveIndicator isLive={isLive} />
            </span>
            {!isStaff && (
              <button
                type="button"
                onClick={openDrawer}
                className="relative inline-flex h-9 items-center gap-1.5 rounded-full border border-[var(--kv-cobalt)] px-3.5 text-[var(--kv-cobalt)] hover:bg-[var(--kv-cobalt)] hover:text-white transition-colors cursor-pointer"
                aria-label="Open cart"
              >
                <ShoppingBag className="h-4 w-4" />
                <span className="kv-mono text-[11px] kv-money">{itemCount}</span>
              </button>
            )}

            {isStaff && user && (
              <Link
                to={getPortalHomePath(user.role)}
                className="kv-btn-primary !px-3.5 !py-1.5 !text-[10px]"
              >
                My Portal
              </Link>
            )}

            {isAuthenticated ? (
              <button
                type="button"
                onClick={() => {
                  logout();
                  navigate("/", { replace: true });
                }}
                className="kv-btn-secondary !px-3 !py-1.5 !text-[10px]"
              >
                <LogOut className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">Logout</span>
              </button>
            ) : (
              <Link
                to="/register/customer"
                className="kv-btn-primary !px-3.5 !py-1.5 !text-[10px]"
              >
                <UserIcon className="h-3.5 w-3.5" />
                Sign Up
              </Link>
            )}
          </div>
        </div>

        {/* Mobile navigation strip */}
        <nav
          className="flex md:hidden items-center gap-1 overflow-x-auto border-t border-[var(--kv-hairline)] px-3 py-2"
          aria-label="Mobile customer navigation"
        >
          <NavLink
            to="/shop/products"
            className={({ isActive }) =>
              cn(
                "kv-mono shrink-0 px-2.5 py-1.5 text-[10px] rounded-full transition-colors whitespace-nowrap",
                isActive
                  ? "bg-[var(--kv-wash)] text-[var(--kv-cobalt)]"
                  : "text-[var(--kv-muted-1)]"
              )
            }
          >
            Shop
          </NavLink>
          {isCustomer && (
            <>
              <NavLink
                to="/shop/orders"
                className={({ isActive }) =>
                  cn(
                    "kv-mono shrink-0 px-2.5 py-1.5 text-[10px] rounded-full transition-colors whitespace-nowrap",
                    isActive
                      ? "bg-[var(--kv-wash)] text-[var(--kv-cobalt)]"
                      : "text-[var(--kv-muted-1)]"
                  )
                }
              >
                Orders
              </NavLink>
              <NavLink
                to="/shop/insights"
                className={({ isActive }) =>
                  cn(
                    "kv-mono shrink-0 px-2.5 py-1.5 text-[10px] rounded-full transition-colors whitespace-nowrap",
                    isActive
                      ? "bg-[var(--kv-wash)] text-[var(--kv-cobalt)]"
                      : "text-[var(--kv-muted-1)]"
                  )
                }
              >
                My Insights
              </NavLink>
              <NavLink
                to="/shop/account"
                className={({ isActive }) =>
                  cn(
                    "kv-mono shrink-0 px-2.5 py-1.5 text-[10px] rounded-full transition-colors whitespace-nowrap",
                    isActive
                      ? "bg-[var(--kv-wash)] text-[var(--kv-cobalt)]"
                      : "text-[var(--kv-muted-1)]"
                  )
                }
              >
                My Account
              </NavLink>
            </>
          )}
        </nav>
      </header>

      <main className="flex-1 mx-auto w-full max-w-[1440px] px-4 py-6 sm:px-6 sm:py-8">
        <Outlet context={{ shop: store }} />
      </main>

      <footer className="border-t border-[var(--kv-hairline)] bg-white py-6 mt-12">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-2 px-4 sm:px-6 text-xs text-[var(--kv-muted-2)]">
          <span className="kv-mono text-[10px]">
            {store ? `${store.name} · ${store.city}, ${store.state}` : "Sai SmartRetail"}
          </span>
          {store?.opening_hours && <span>Open: {store.opening_hours}</span>}
        </div>
      </footer>

      {!isStaff && <CartDrawer />}
    </div>
  );
}
