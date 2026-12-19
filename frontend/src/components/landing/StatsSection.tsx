import { Link } from "react-router-dom";

import { CountUpNumber } from "@/components/pos/CountUpNumber";
import { RevealCard } from "@/components/shop/RevealCard";

const STATS = [
  { numeric: 3, suffix: "+", label: "Portals on one database" },
  { numeric: 5, suffix: " min", label: "Inventory check interval" },
  { numeric: 7, suffix: " days", label: "Demand forecast ahead" },
  { numeric: 100, suffix: "%", label: "Stock shared by shop and web" },
  { text: "24/7", label: "Automatic stock monitoring" },
];

interface StatsSectionProps {
  shopNowPath: string;
}

export function StatsSection({ shopNowPath }: StatsSectionProps) {
  return (
    <section
      id="about"
      className="bg-white border-b border-[var(--kv-hairline)] py-20 sm:py-28 px-5 sm:px-8"
    >
      <div className="mx-auto max-w-[1320px] grid grid-cols-1 gap-12 lg:grid-cols-12 items-start">
        {/* Pinned left column */}
        <div className="lg:col-span-5 lg:sticky lg:top-20 space-y-6">
          {/* Teal #1d3b44 shop shelf grid SVG illustration */}
          <div className="overflow-hidden border border-[#d9dbe0] bg-[#1d3b44] aspect-[16/10] p-5 flex flex-col justify-between">
            <div className="flex items-center justify-between">
              <span className="kv-mono text-[10px] text-[#eef2ff]/80">
                TOP-DOWN FLOOR GRID
              </span>
              <span className="h-2 w-2 rounded-full bg-[#2f63ff]" />
            </div>
            <svg
              viewBox="0 0 320 130"
              className="w-full h-auto"
              fill="none"
              xmlns="http://www.w3.org/2000/svg"
              aria-hidden="true"
            >
              {/* Aisle 1 */}
              <rect x="6" y="8" width="60" height="114" stroke="#eef2ff" strokeOpacity="0.45" strokeWidth="1.5" />
              <rect x="14" y="18" width="44" height="18" fill="#2f63ff" fillOpacity="0.8" />
              <rect x="14" y="44" width="44" height="18" fill="#eef2ff" fillOpacity="0.22" />
              <rect x="14" y="70" width="44" height="18" fill="#eef2ff" fillOpacity="0.22" />
              <rect x="14" y="96" width="44" height="18" fill="#eef2ff" fillOpacity="0.4" />
              {/* Aisle 2 */}
              <rect x="92" y="8" width="60" height="114" stroke="#eef2ff" strokeOpacity="0.45" strokeWidth="1.5" />
              <rect x="100" y="18" width="44" height="18" fill="#eef2ff" fillOpacity="0.22" />
              <rect x="100" y="44" width="44" height="18" fill="#eef2ff" fillOpacity="0.45" />
              <rect x="100" y="70" width="44" height="18" fill="#2f63ff" fillOpacity="0.7" />
              <rect x="100" y="96" width="44" height="18" fill="#eef2ff" fillOpacity="0.22" />
              {/* Aisle 3 */}
              <rect x="178" y="8" width="60" height="114" stroke="#eef2ff" strokeOpacity="0.45" strokeWidth="1.5" />
              <rect x="186" y="18" width="44" height="18" fill="#eef2ff" fillOpacity="0.35" />
              <rect x="186" y="44" width="44" height="18" fill="#eef2ff" fillOpacity="0.22" />
              <rect x="186" y="70" width="44" height="18" fill="#eef2ff" fillOpacity="0.22" />
              <rect x="186" y="96" width="44" height="18" fill="#2f63ff" fillOpacity="0.85" />
              {/* Checkout counters */}
              <rect x="260" y="20" width="52" height="24" fill="#eef2ff" fillOpacity="0.9" />
              <rect x="260" y="56" width="52" height="24" fill="#eef2ff" fillOpacity="0.5" />
              <rect x="260" y="92" width="52" height="24" fill="#2f63ff" />
            </svg>
            <span className="kv-mono text-[9px] text-[#eef2ff]/60">
              LIVE SYNC · COUNTER + WEB
            </span>
          </div>

          <h2 className="kv-display text-4xl sm:text-5xl text-[var(--kv-ink)] leading-[0.94]">
            ONE COUNT.
            <br />
            EVERY CHANNEL.
            <br />
            ZERO
            <br />
            <span className="text-[var(--kv-cobalt)]">GUESSWORK.</span>
          </h2>

          <p className="text-sm sm:text-base text-[var(--kv-muted-1)] leading-relaxed max-w-md">
            Whether a customer pays at the counter or orders on their phone, the same
            stock number updates. Managers see everything, employees bill faster,
            customers shop online.
          </p>

          <div className="flex flex-wrap gap-5 pt-1">
            <Link
              to={shopNowPath}
              className="kv-mono text-[11px] font-semibold text-[var(--kv-cobalt)] underline underline-offset-4 hover:text-[var(--kv-cobalt-hover)]"
            >
              Shop now
            </Link>
            <Link
              to="/login"
              className="kv-mono text-[11px] font-semibold text-[var(--kv-ink)] underline underline-offset-4 hover:text-[var(--kv-cobalt)]"
            >
              Login
            </Link>
          </div>
        </div>

        {/* Right column: 5 hairline stat blocks */}
        <div className="lg:col-span-7 divide-y divide-[var(--kv-hairline)] border-t border-b border-[var(--kv-hairline)]">
          {STATS.map((stat, idx) => (
            <RevealCard key={stat.label} delayMs={idx * 70}>
              <div className="py-8 sm:py-10 flex flex-col sm:flex-row sm:items-baseline sm:justify-between gap-2">
                <p className="kv-display text-6xl sm:text-7xl text-[var(--kv-cobalt)] kv-money">
                  {stat.numeric !== undefined ? (
                    <>
                      <CountUpNumber value={stat.numeric} decimals={0} durationMs={1600} />
                      <span>{stat.suffix}</span>
                    </>
                  ) : (
                    stat.text
                  )}
                </p>
                <p className="kv-mono text-xs text-[var(--kv-muted-1)] max-w-[220px] sm:text-right">
                  {stat.label}
                </p>
              </div>
            </RevealCard>
          ))}
        </div>
      </div>
    </section>
  );
}
