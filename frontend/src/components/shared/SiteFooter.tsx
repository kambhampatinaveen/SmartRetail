import { Link } from "react-router-dom";
import { Clock, Mail, MapPin, Phone } from "lucide-react";

import { SRLogo } from "@/components/landing/SRLogo";
import { STORE_CONFIG } from "@/config/storeConfig";

export function SiteFooter({ shopPath = "/shop" }: { shopPath?: string }) {
  return (
    <footer className="border-t border-[var(--kv-hairline)] bg-white text-[var(--kv-ink)]">
      <div className="mx-auto max-w-[1380px] px-5 sm:px-8 py-12 sm:py-16">
        <div className="grid grid-cols-1 gap-10 sm:grid-cols-2 lg:grid-cols-4">
          {/* Brand */}
          <div className="space-y-4">
            <Link to="/" className="inline-block">
              <SRLogo className="h-7 w-auto" />
            </Link>
            <p className="text-sm text-[var(--kv-muted-1)] leading-relaxed max-w-xs">
              {STORE_CONFIG.tagline}
            </p>
          </div>

          {/* Quick Links */}
          <div className="space-y-3">
            <h3 className="kv-mono text-[11px] font-semibold text-[var(--kv-ink)]">
              Quick Links
            </h3>
            <ul className="space-y-2 text-sm text-[var(--kv-muted-1)]">
              <li>
                <Link to="/" className="hover:text-[var(--kv-cobalt)] transition-colors">
                  Home
                </Link>
              </li>
              <li>
                <Link
                  to={shopPath}
                  className="hover:text-[var(--kv-cobalt)] transition-colors"
                >
                  Shop
                </Link>
              </li>
              <li>
                <Link to="/login" className="hover:text-[var(--kv-cobalt)] transition-colors">
                  Login
                </Link>
              </li>
            </ul>
          </div>

          {/* Contact */}
          <div className="space-y-3">
            <h3 className="kv-mono text-[11px] font-semibold text-[var(--kv-ink)]">
              Contact Details
            </h3>
            <ul className="space-y-2.5 text-sm text-[var(--kv-muted-1)]">
              <li className="flex items-start gap-2.5">
                <MapPin className="h-4 w-4 shrink-0 text-[var(--kv-cobalt)] mt-0.5" />
                <span>{STORE_CONFIG.contact.address}</span>
              </li>
              <li className="flex items-start gap-2.5">
                <Phone className="h-4 w-4 shrink-0 text-[var(--kv-cobalt)] mt-0.5" />
                <span>{STORE_CONFIG.contact.phone}</span>
              </li>
              <li className="flex items-start gap-2.5">
                <Mail className="h-4 w-4 shrink-0 text-[var(--kv-cobalt)] mt-0.5" />
                <span className="break-all">{STORE_CONFIG.contact.email}</span>
              </li>
            </ul>
          </div>

          {/* Store Timings */}
          <div className="space-y-3">
            <h3 className="kv-mono text-[11px] font-semibold text-[var(--kv-ink)]">
              Store Timings
            </h3>
            <ul className="space-y-2.5 text-sm text-[var(--kv-muted-1)]">
              <li className="flex items-start gap-2.5">
                <Clock className="h-4 w-4 shrink-0 text-[var(--kv-cobalt)] mt-0.5" />
                <div className="space-y-1">
                  <p>{STORE_CONFIG.timings.weekdays}</p>
                  <p>{STORE_CONFIG.timings.weekends}</p>
                </div>
              </li>
            </ul>
          </div>
        </div>

        <div className="mt-10 flex flex-wrap items-center justify-between gap-3 border-t border-[var(--kv-hairline)] pt-6">
          <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
            &copy; {STORE_CONFIG.copyrightYear} {STORE_CONFIG.name}. All rights reserved.
          </p>
          <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
            SAI SMARTRETAIL
          </p>
        </div>
      </div>
    </footer>
  );
}
