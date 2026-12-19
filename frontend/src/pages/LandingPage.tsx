import { useEffect } from "react";
import { Link, useNavigate } from "react-router-dom";
import { LogOut } from "lucide-react";

import { Globe } from "@/components/landing/Globe";
import { GlowTransition } from "@/components/landing/GlowTransition";
import { PortalsSection } from "@/components/landing/PortalsSection";
import { SRLogo } from "@/components/landing/SRLogo";
import { StatsSection } from "@/components/landing/StatsSection";
import { useAuth } from "@/context/AuthContext";
import { getPortalHomePath } from "@/types/auth";

export function LandingPage() {
  const { user, isAuthenticated, logout } = useAuth();
  const navigate = useNavigate();

  useEffect(() => {
    document.title = "Sai SmartRetail — Every Shelf. Every Sale. One System.";
    let meta = document.querySelector('meta[name="description"]');
    if (!meta) {
      meta = document.createElement("meta");
      meta.setAttribute("name", "description");
      document.head.appendChild(meta);
    }
    meta.setAttribute(
      "content",
      "Shop fresh groceries and daily essentials from Sai SmartRetail, with in-store billing, online ordering and live stock in one system."
    );
  }, []);

  const isStaff = isAuthenticated && user && (user.role === "manager" || user.role === "employee");
  const isCustomer = isAuthenticated && user?.role === "customer";

  const shopNowPath =
    isAuthenticated && user
      ? user.role === "customer"
        ? "/shop"
        : getPortalHomePath(user.role)
      : "/register/customer";

  return (
    <div className="kv-surface min-h-screen overflow-x-hidden bg-white text-[var(--kv-ink)]">
      {/* Vertical mono nav on desktop */}
      <nav
        aria-label="Section navigation"
        className="hidden xl:flex fixed left-5 top-1/2 -translate-y-1/2 z-40 flex-col gap-6"
      >
        <a
          href="#about"
          className="kv-mono text-[10px] text-[var(--kv-muted-2)] hover:text-[var(--kv-cobalt)] transition-colors"
          style={{ writingMode: "vertical-rl", transform: "rotate(180deg)" }}
        >
          About
        </a>
        <a
          href="#portals"
          className="kv-mono text-[10px] text-[var(--kv-muted-2)] hover:text-[var(--kv-cobalt)] transition-colors"
          style={{ writingMode: "vertical-rl", transform: "rotate(180deg)" }}
        >
          Portals
        </a>
      </nav>

      {/* Hero */}
      <section className="relative mx-auto max-w-[1380px] px-5 sm:px-8 pt-6 pb-8 lg:min-h-[88vh] flex flex-col">
        <header className="flex items-center justify-between gap-4 pb-8">
          <Link to="/" className="shrink-0">
            <SRLogo className="h-8 w-auto" />
          </Link>

          <div className="flex items-center gap-3 sm:gap-5">
            {!isAuthenticated && (
              <>
                <Link
                  to="/login"
                  className="kv-mono text-[11px] font-semibold text-[var(--kv-ink)] hover:text-[var(--kv-cobalt)] transition-colors"
                >
                  Login
                </Link>
                <Link
                  to="/register/customer"
                  className="kv-mono text-[11px] font-semibold text-[var(--kv-cobalt)] hover:underline transition-colors"
                >
                  Sign Up
                </Link>
              </>
            )}

            {isCustomer && (
              <>
                <Link
                  to="/shop"
                  className="kv-mono text-[11px] text-[var(--kv-muted-1)] hover:text-[var(--kv-cobalt)]"
                >
                  Shop
                </Link>
                <Link
                  to="/shop/orders"
                  className="kv-mono text-[11px] text-[var(--kv-muted-1)] hover:text-[var(--kv-cobalt)]"
                >
                  Orders
                </Link>
                <button
                  type="button"
                  onClick={() => {
                    logout();
                    navigate("/");
                  }}
                  className="kv-mono inline-flex items-center gap-1 text-[11px] text-[var(--kv-ink)] hover:text-[var(--kv-cobalt)] cursor-pointer"
                >
                  <LogOut className="h-3.5 w-3.5" />
                  Logout
                </button>
              </>
            )}

            {isStaff && user && (
              <>
                <Link
                  to={getPortalHomePath(user.role)}
                  className="kv-mono text-[11px] font-semibold text-[var(--kv-cobalt)] hover:underline"
                >
                  {user.role === "manager" ? "Manager Portal" : "Employee Portal"}
                </Link>
                <button
                  type="button"
                  onClick={() => {
                    logout();
                    navigate("/");
                  }}
                  className="kv-mono inline-flex items-center gap-1 text-[11px] text-[var(--kv-ink)] hover:text-[var(--kv-cobalt)] cursor-pointer"
                >
                  <LogOut className="h-3.5 w-3.5" />
                  Logout
                </button>
              </>
            )}
          </div>
        </header>

        <div className="flex-1 grid grid-cols-1 gap-10 lg:grid-cols-12 items-center">
          <div className="lg:col-span-7 space-y-6">
            <p className="kv-mono text-[11px] text-[var(--kv-cobalt)]">
              Sai SmartRetail · Live Store &amp; Online
            </p>
            <h1 className="kv-display kv-glitch text-6xl sm:text-7xl xl:text-[96px] leading-[0.9] text-[var(--kv-ink)]">
              EVERY SHELF
              <br />
              EVERY SALE
              <br />
              <span className="text-[var(--kv-cobalt)]">ONE SYSTEM</span>
            </h1>
            <p className="max-w-lg text-base sm:text-lg text-[var(--kv-muted-1)] leading-relaxed">
              Shop fresh groceries and daily essentials from Sai SmartRetail, with
              in-store billing, online ordering and live stock in one system.
            </p>
            <div className="flex flex-wrap items-center gap-3 pt-2">
              <Link to={shopNowPath} className="kv-btn-primary !px-7 !py-3">
                Shop Now
              </Link>
              <Link to="/login" className="kv-btn-secondary !px-7 !py-3">
                Staff Login
              </Link>
            </div>
          </div>

          <div className="lg:col-span-5">
            <Globe />
          </div>
        </div>
      </section>

      <GlowTransition />
      <StatsSection shopNowPath={shopNowPath} />
      <PortalsSection />

      {/* Final white CTA */}
      <section className="bg-white border-t border-[var(--kv-hairline)] px-5 py-24 sm:py-32 text-center">
        <div className="mx-auto max-w-2xl space-y-6">
          <h2 className="kv-display kv-glitch text-5xl sm:text-7xl text-[var(--kv-ink)]">
            READY WHEN YOU ARE.
          </h2>
          <div className="flex flex-wrap justify-center gap-3 pt-2">
            <Link to={shopNowPath} className="kv-btn-primary !px-8 !py-3">
              Shop Now
            </Link>
            <Link to="/login" className="kv-btn-secondary !px-8 !py-3">
              Login
            </Link>
          </div>
        </div>
      </section>

      <footer className="border-t border-[var(--kv-hairline)] bg-white py-6 px-5 text-center">
        <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">SAI SMARTRETAIL</p>
      </footer>
    </div>
  );
}
