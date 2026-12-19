import { useEffect, useRef, useState } from "react";
import {
  BarChart3,
  BellRing,
  LayoutDashboard,
  ScanBarcode,
  ShoppingBag,
} from "lucide-react";

const PORTAL_CARDS = [
  {
    title: "MANAGER / PORTAL",
    description: "Products, stock, suppliers, staff and sales reports in one dashboard.",
    Icon: LayoutDashboard,
  },
  {
    title: "EMPLOYEE / BILLING",
    description: "Scan barcodes, take payments, print invoices and handle returns fast.",
    Icon: ScanBarcode,
  },
  {
    title: "CUSTOMER / SHOP",
    description: "Browse the store online, order for delivery or pickup, and track every order.",
    Icon: ShoppingBag,
  },
  {
    title: "AI / INSIGHTS",
    description: "Weekly reports and demand forecasts that explain what is selling and why.",
    Icon: BarChart3,
  },
  {
    title: "SMART / RESTOCKING",
    description: "Low-stock alerts and purchase order drafts for the manager to approve.",
    Icon: BellRing,
  },
];

export function PortalsSection() {
  const sectionRef = useRef<HTMLElement | null>(null);
  const [progress, setProgress] = useState(0);

  useEffect(() => {
    const prefersReduced = window.matchMedia(
      "(prefers-reduced-motion: reduce)"
    ).matches;
    if (prefersReduced) {
      setProgress(0.6);
      return;
    }

    const handleScroll = () => {
      const el = sectionRef.current;
      if (!el) return;
      const rect = el.getBoundingClientRect();
      const total = Math.max(1, el.offsetHeight - window.innerHeight);
      const raw = -rect.top / total;
      setProgress(Math.max(0, Math.min(1, raw)));
    };

    handleScroll();
    window.addEventListener("scroll", handleScroll, { passive: true });
    window.addEventListener("resize", handleScroll);
    return () => {
      window.removeEventListener("scroll", handleScroll);
      window.removeEventListener("resize", handleScroll);
    };
  }, []);

  // Derived plain CSS transform values from scroll progress [0..1]
  const giantTextX = 12 - progress * 48; // vw
  const darkBandRise = Math.max(0, 100 - progress * 150); // % translateY
  const stripX = Math.max(0, 38 - progress * 62); // %
  const pct = Math.round(progress * 100);

  return (
    <section
      id="portals"
      ref={sectionRef}
      className="relative bg-white lg:h-[260vh]"
    >
      {/* Desktop sticky scroll-driven scene */}
      <div className="hidden lg:flex lg:sticky lg:top-0 lg:h-screen lg:flex-col lg:justify-between overflow-hidden bg-white">
        {/* Giant light-grey watermark text sliding across */}
        <div
          aria-hidden="true"
          className="pointer-events-none select-none whitespace-nowrap pt-10"
          style={{
            transform: `translate3d(${giantTextX}vw, 0, 0)`,
            transition: "transform 0.08s linear",
          }}
        >
          <span className="kv-display text-[17vw] leading-none text-[#f1f2f5]">
            OUR PORTALS
          </span>
        </div>

        {/* Flat inline SVG shop counter/trolley illustration */}
        <div className="pointer-events-none absolute right-14 top-20 opacity-20">
          <svg
            width="240"
            height="140"
            viewBox="0 0 240 140"
            fill="none"
            xmlns="http://www.w3.org/2000/svg"
            aria-hidden="true"
          >
            <path d="M18 28H48L68 96H188L208 44H56" stroke="#111111" strokeWidth="3" />
            <circle cx="84" cy="116" r="10" stroke="#2f63ff" strokeWidth="3" />
            <circle cx="174" cy="116" r="10" stroke="#2f63ff" strokeWidth="3" />
            <line x1="92" y1="62" x2="180" y2="62" stroke="#111111" strokeWidth="2" />
            <line x1="98" y1="78" x2="174" y2="78" stroke="#111111" strokeWidth="2" />
          </svg>
        </div>

        {/* Scroll progress readout */}
        <div className="absolute right-8 top-6 z-20 kv-mono text-[10px] text-[var(--kv-muted-2)] kv-money">
          SCROLL {String(pct).padStart(3, "0")}%
        </div>

        {/* Rising dark band #111 with horizontal strip */}
        <div
          className="relative z-10 mt-auto bg-[#111111] text-white px-10 py-14 border-t border-[#2a2a2e]"
          style={{
            transform: `translate3d(0, ${Math.min(100, darkBandRise) * 0.25}%, 0)`,
          }}
        >
          <div className="mx-auto max-w-[1380px] space-y-10">
            <h2 className="kv-display text-5xl xl:text-6xl leading-[0.94]">
              EVERYTHING YOUR
              <br />
              STORE NEEDS.
              <br />
              <span className="text-[var(--kv-cobalt)]">ONE PLATFORM.</span>
            </h2>

            <div
              className="grid grid-cols-5 gap-4"
              style={{
                transform: `translate3d(${stripX}px, 0, 0)`,
                transition: "transform 0.1s linear",
              }}
            >
              {PORTAL_CARDS.map(({ title, description, Icon }) => (
                <article
                  key={title}
                  className="group border border-white/15 p-5 space-y-5 transition-colors duration-300 hover:border-[#2f63ff]"
                >
                  <Icon
                    size={38}
                    strokeWidth={1.3}
                    className="text-[#2f63ff] transition-colors duration-300 group-hover:text-white"
                  />
                  <div className="space-y-2">
                    <h3 className="kv-display text-2xl leading-tight text-[#2f63ff] transition-colors duration-300 group-hover:text-white">
                      {title}
                    </h3>
                    <p className="text-xs leading-relaxed text-white/75">
                      {description}
                    </p>
                  </div>
                </article>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Mobile / tablet stacked clean layout */}
      <div className="lg:hidden bg-[#111111] text-white px-5 py-16 space-y-8">
        <div className="space-y-2">
          <p className="kv-mono text-[10px] text-[#2f63ff]">OUR PORTALS</p>
          <h2 className="kv-display text-4xl leading-[0.94]">
            EVERYTHING YOUR
            <br />
            STORE NEEDS.
            <br />
            <span className="text-[#2f63ff]">ONE PLATFORM.</span>
          </h2>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          {PORTAL_CARDS.map(({ title, description, Icon }) => (
            <article key={title} className="border border-white/15 p-5 space-y-4">
              <Icon size={38} strokeWidth={1.3} className="text-[#2f63ff]" />
              <div className="space-y-1.5">
                <h3 className="kv-display text-2xl text-white">{title}</h3>
                <p className="text-sm text-white/75 leading-relaxed">{description}</p>
              </div>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}
