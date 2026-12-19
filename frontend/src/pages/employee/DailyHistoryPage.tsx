import { Fragment, useCallback, useEffect, useState } from "react";
import { ChevronDown, ChevronUp, RefreshCw } from "lucide-react";
import { toast } from "sonner";

import { CountUpNumber } from "@/components/pos/CountUpNumber";
import { useLiveEventListener } from "@/hooks/useLiveEvents";
import { extractApiError } from "@/lib/api";
import { fetchEmployeeDailyHistory, formatINR } from "@/lib/posApi";
import type { DailyHistoryData } from "@/types/pos";

function msUntilNextMidnightIST(): number {
  const now = new Date();
  const istParts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(now);
  const y = Number(istParts.find((p) => p.type === "year")?.value);
  const m = Number(istParts.find((p) => p.type === "month")?.value);
  const d = Number(istParts.find((p) => p.type === "day")?.value);
  // 00:00:02 IST next day = 18:30:02 UTC same date (IST = UTC+05:30)
  const nextMidnightUtc = Date.UTC(y, m - 1, d + 1, 0, 0, 2) - 5.5 * 3600 * 1000;
  return Math.max(5_000, nextMidnightUtc - now.getTime());
}

export function DailyHistoryPage() {
  const [data, setData] = useState<DailyHistoryData | null>(null);
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setData(await fetchEmployeeDailyHistory());
    } catch (err) {
      toast.error(extractApiError(err, "Failed to load today's sales history."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // Auto-reset at next midnight in STORE_TIMEZONE & on tab visibility restore
  useEffect(() => {
    let midnightTimer: number | null = null;
    const scheduleMidnight = () => {
      midnightTimer = window.setTimeout(() => {
        void load();
        scheduleMidnight();
      }, msUntilNextMidnightIST());
    };
    scheduleMidnight();

    const handleVisibility = () => {
      if (document.visibilityState === "visible") void load();
    };
    document.addEventListener("visibilitychange", handleVisibility);

    return () => {
      if (midnightTimer !== null) window.clearTimeout(midnightTimer);
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, [load]);

  useLiveEventListener(
    useCallback(() => {
      void load();
    }, [load])
  );

  const headingDate = data?.today_date
    ? new Date(`${data.today_date}T00:00:00+05:30`).toLocaleDateString("en-IN", {
        timeZone: data.timezone,
        weekday: "long",
        day: "numeric",
        month: "long",
        year: "numeric",
      })
    : "Today";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--kv-hairline)] pb-5">
        <div className="space-y-1">
          <p className="kv-mono text-[11px] text-[var(--kv-cobalt)]">
            Daily History · {data?.timezone ?? "Asia/Kolkata"} (00:00 – 23:59)
          </p>
          <h1 className="kv-display kv-glitch text-3xl sm:text-4xl text-[var(--kv-ink)]">
            {headingDate}
          </h1>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          disabled={loading}
          className="kv-btn-secondary"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      {/* KPI Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="kv-hairline-card p-5 space-y-2">
          <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
            Total Sold Today
          </p>
          <p className="kv-display text-4xl text-[var(--kv-cobalt)] kv-money">
            <CountUpNumber
              value={data ? Number(data.total_sold_today) : 0}
              decimals={2}
              prefix="₹"
            />
          </p>
        </div>

        <div className="kv-hairline-card p-5 space-y-2">
          <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">Bills Today</p>
          <p className="kv-display text-4xl text-[var(--kv-ink)] kv-money">
            <CountUpNumber value={data?.bill_count ?? 0} decimals={0} />
          </p>
        </div>

        <div className="kv-hairline-card p-5 space-y-2">
          <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">Items Sold</p>
          <p className="kv-display text-4xl text-[var(--kv-ink)] kv-money">
            <CountUpNumber value={data?.items_sold ?? 0} decimals={0} />
          </p>
        </div>

        <div className="kv-hairline-card p-5 space-y-2">
          <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">Refunds Today</p>
          <p className="kv-display text-4xl text-[var(--kv-ink)] kv-money">
            {formatINR(data?.refunds_today ?? "0.00")}
          </p>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12 items-start">
        {/* Bills list */}
        <section className="lg:col-span-8 kv-hairline-card overflow-hidden">
          <div className="border-b border-[var(--kv-hairline)] px-5 py-3.5">
            <h2 className="kv-mono text-xs font-semibold">Today&apos;s Bills</h2>
          </div>

          {loading && !data ? (
            <p className="p-8 text-center text-sm text-[var(--kv-muted-1)]">
              Loading today&apos;s bills...
            </p>
          ) : !data || data.bills.length === 0 ? (
            <p className="p-10 text-center text-sm text-[var(--kv-muted-1)]">
              No sales completed today yet.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-[var(--kv-hairline)] text-left kv-mono text-[10px] text-[var(--kv-muted-2)]">
                    <th className="w-8 px-3 py-3" />
                    <th className="px-3 py-3">Time</th>
                    <th className="px-3 py-3">Invoice</th>
                    <th className="px-3 py-3">Payment</th>
                    <th className="px-5 py-3 text-right">Total</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--kv-hairline)]">
                  {data.bills.map((bill) => {
                    const isOpen = expandedId === bill.sale_id;
                    return (
                      <Fragment key={bill.sale_id}>
                        <tr
                          onClick={() => setExpandedId(isOpen ? null : bill.sale_id)}
                          className="cursor-pointer hover:bg-[var(--kv-wash)]/40 transition-colors"
                        >
                          <td className="px-3 py-3 text-[var(--kv-muted-2)]">
                            {isOpen ? (
                              <ChevronUp className="h-4 w-4" />
                            ) : (
                              <ChevronDown className="h-4 w-4" />
                            )}
                          </td>
                          <td className="px-3 py-3 text-xs whitespace-nowrap">
                            {new Date(bill.sold_at).toLocaleTimeString("en-IN", {
                              timeZone: data.timezone,
                              hour: "2-digit",
                              minute: "2-digit",
                            })}
                          </td>
                          <td className="px-3 py-3 font-mono text-xs font-medium">
                            {bill.invoice_number}
                          </td>
                          <td className="px-3 py-3 kv-mono text-[10px] text-[var(--kv-muted-1)]">
                            {bill.payment_method}
                          </td>
                          <td className="px-5 py-3 text-right font-semibold kv-money">
                            <div>{formatINR(bill.net_total)}</div>
                            {Number(bill.refund_amount) > 0 && (
                              <div className="text-[11px] font-normal text-red-600">
                                -{formatINR(bill.refund_amount)} refund
                              </div>
                            )}
                          </td>
                        </tr>
                        {isOpen && (
                          <tr className="bg-[var(--kv-wash)]/30">
                            <td colSpan={5} className="px-6 py-4">
                              <table className="w-full text-xs">
                                <thead>
                                  <tr className="border-b border-[var(--kv-hairline)] text-left kv-mono text-[9px] text-[var(--kv-muted-2)]">
                                    <th className="py-1.5 pr-4">Product</th>
                                    <th className="py-1.5 pr-4 text-right">Qty</th>
                                    <th className="py-1.5 pr-4 text-right">Price</th>
                                    <th className="py-1.5 text-right">Total</th>
                                  </tr>
                                </thead>
                                <tbody className="divide-y divide-[var(--kv-hairline)]/60">
                                  {bill.items.map((item, idx) => (
                                    <tr key={idx}>
                                      <td className="py-1.5 pr-4 font-medium">
                                        {item.product_name}
                                        {item.returned_quantity > 0 && (
                                          <span className="ml-2 text-red-600">
                                            ({item.returned_quantity} returned)
                                          </span>
                                        )}
                                      </td>
                                      <td className="py-1.5 pr-4 text-right kv-money">
                                        {item.quantity}
                                      </td>
                                      <td className="py-1.5 pr-4 text-right kv-money">
                                        {formatINR(item.unit_price)}
                                      </td>
                                      <td className="py-1.5 text-right kv-money font-semibold">
                                        {formatINR(item.line_total)}
                                      </td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {/* Product-wise summary: What I sold today */}
        <section className="lg:col-span-4 kv-hairline-card overflow-hidden">
          <div className="border-b border-[var(--kv-hairline)] px-5 py-3.5">
            <h2 className="kv-mono text-xs font-semibold">What I Sold Today</h2>
          </div>
          <div className="p-5">
            {!data || data.product_summary.length === 0 ? (
              <p className="text-sm text-[var(--kv-muted-1)]">
                No items sold yet today.
              </p>
            ) : (
              <div className="space-y-3">
                {data.product_summary.map((p) => (
                  <div
                    key={p.product_id}
                    className="flex items-center justify-between gap-2 border-b border-[var(--kv-hairline)] pb-2.5 last:border-b-0 last:pb-0 text-sm"
                  >
                    <div className="min-w-0">
                      <p className="font-medium truncate">{p.product_name}</p>
                      <p className="text-xs text-[var(--kv-muted-2)] kv-money">
                        Qty: {p.quantity_sold}
                      </p>
                    </div>
                    <span className="font-semibold kv-money shrink-0">
                      {formatINR(p.amount)}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
