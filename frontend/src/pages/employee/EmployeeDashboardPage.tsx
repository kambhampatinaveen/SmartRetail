import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, ExternalLink, FileText, RefreshCw } from "lucide-react";
import { toast } from "sonner";

import { CountUpNumber } from "@/components/pos/CountUpNumber";
import { ReceiptModal } from "@/components/pos/ReceiptModal";
import { useLiveEventListener } from "@/hooks/useLiveEvents";
import { extractApiError } from "@/lib/api";
import { fetchEmployeeDashboard, fetchInvoice, formatINR } from "@/lib/posApi";
import { formatOrderStatus } from "@/lib/shopApi";
import type { EmployeeDashboardData, Invoice } from "@/types/pos";

export function EmployeeDashboardPage() {
  const [data, setData] = useState<EmployeeDashboardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [receipt, setReceipt] = useState<Invoice | null>(null);
  const [receiptOpen, setReceiptOpen] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setData(await fetchEmployeeDashboard());
    } catch (err) {
      toast.error(extractApiError(err, "Failed to load dashboard."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    const handleVisibility = () => {
      if (document.visibilityState === "visible") void load();
    };
    document.addEventListener("visibilitychange", handleVisibility);
    return () => document.removeEventListener("visibilitychange", handleVisibility);
  }, [load]);

  useLiveEventListener(
    useCallback(() => {
      void load();
    }, [load])
  );

  const openInvoice = async (saleId: number) => {
    try {
      const inv = await fetchInvoice(saleId);
      setReceipt(inv);
      setReceiptOpen(true);
    } catch (err) {
      toast.error(extractApiError(err, "Failed to load invoice."));
    }
  };

  const activity = data?.latest_activity ?? [];

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--kv-hairline)] pb-6">
        <div className="space-y-1">
          <p className="kv-mono text-[11px] text-[var(--kv-muted-2)]">
            Store Counter &amp; Online Orders &middot; {data?.timezone ?? "Asia/Kolkata"}
          </p>
          <h1 className="kv-display kv-glitch text-4xl sm:text-5xl text-[var(--kv-ink)]">
            POS Overview
          </h1>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={() => void load()}
            disabled={loading}
            className="kv-btn-secondary"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
          <Link to="/employee/billing" className="kv-btn-primary">
            Open Billing
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      </div>

      {/* 3 KPI Cards: My Store Sales, Online Orders, Items Sold */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <div className="kv-hairline-card kv-fade-up p-6">
          <p className="kv-mono text-[11px] text-[var(--kv-muted-2)]">
            My Store Sales Today
          </p>
          <p className="kv-display text-4xl sm:text-5xl text-[var(--kv-cobalt)] mt-3">
            <CountUpNumber
              value={data ? Number(data.my_store_sales_total) : 0}
              decimals={2}
              prefix="₹"
            />
          </p>
          <p className="kv-mono text-[10px] text-[var(--kv-muted-2)] mt-2">
            {data?.my_store_bill_count ?? 0}{" "}
            {(data?.my_store_bill_count ?? 0) === 1 ? "bill" : "bills"}
          </p>
        </div>

        <div
          className="kv-hairline-card kv-fade-up p-6"
          style={{ animationDelay: "0.06s" }}
        >
          <p className="kv-mono text-[11px] text-[var(--kv-muted-2)]">
            Online Orders Today
          </p>
          <p className="kv-display text-4xl sm:text-5xl text-[var(--kv-ink)] mt-3">
            <CountUpNumber
              value={data ? Number(data.online_orders_total) : 0}
              decimals={2}
              prefix="₹"
            />
          </p>
          <p className="kv-mono text-[10px] text-[var(--kv-muted-2)] mt-2">
            {data?.online_orders_count ?? 0}{" "}
            {(data?.online_orders_count ?? 0) === 1 ? "order" : "orders"} (all store)
          </p>
        </div>

        <div
          className="kv-hairline-card kv-fade-up p-6"
          style={{ animationDelay: "0.12s" }}
        >
          <p className="kv-mono text-[11px] text-[var(--kv-muted-2)]">
            Items Sold Today
          </p>
          <p className="kv-display text-4xl sm:text-5xl text-[var(--kv-ink)] mt-3">
            <CountUpNumber value={data?.items_sold_today ?? 0} decimals={0} />
          </p>
          <p className="kv-mono text-[10px] text-[var(--kv-muted-2)] mt-2">
            Combined: {formatINR(data?.combined_sales_total ?? "0.00")}
          </p>
        </div>
      </div>

      {/* Latest activity (mixed STORE + ONLINE, newest first) */}
      <section className="kv-hairline-card kv-fade-up" style={{ animationDelay: "0.16s" }}>
        <div className="flex items-center justify-between gap-3 border-b border-[var(--kv-hairline)] px-5 py-4">
          <h2 className="kv-mono text-xs font-semibold text-[var(--kv-ink)]">
            Latest Activity
          </h2>
          <Link
            to="/employee/daily-history"
            className="kv-mono text-[11px] text-[var(--kv-cobalt)] hover:underline"
          >
            View Daily History
          </Link>
        </div>

        {loading && !data ? (
          <p className="p-8 text-center text-sm text-[var(--kv-muted-1)]">
            Loading today&apos;s activity...
          </p>
        ) : activity.length === 0 ? (
          <p className="p-8 text-center text-sm text-[var(--kv-muted-1)]">
            No store bills or online orders yet today.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-[var(--kv-hairline)] text-left kv-mono text-[10px] text-[var(--kv-muted-2)]">
                  <th className="px-5 py-3">Channel</th>
                  <th className="px-5 py-3">Reference</th>
                  <th className="px-5 py-3">Time</th>
                  <th className="px-5 py-3 text-center">Items</th>
                  <th className="px-5 py-3">Payment</th>
                  <th className="px-5 py-3">Status</th>
                  <th className="px-5 py-3 text-right">Total</th>
                  <th className="px-5 py-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--kv-hairline)]">
                {activity.map((row) => {
                  const isOnline = row.channel === "ONLINE";
                  return (
                    <tr
                      key={row.id}
                      className="hover:bg-[var(--kv-wash)]/40 transition-colors"
                    >
                      <td className="px-5 py-3">
                        <span
                          className={`kv-mono inline-block rounded-full px-2.5 py-0.5 text-[10px] border ${
                            isOnline
                              ? "border-[var(--kv-cobalt)] text-[var(--kv-cobalt)] bg-[var(--kv-wash)]"
                              : "border-[var(--kv-ink)] text-[var(--kv-ink)] bg-white"
                          }`}
                        >
                          {row.channel}
                        </span>
                      </td>
                      <td className="px-5 py-3">
                        <p className="font-mono text-xs font-medium">
                          {row.reference_number}
                        </p>
                        {isOnline && row.handled_by_me && (
                          <span className="kv-mono mt-0.5 inline-block text-[9px] text-emerald-700">
                            Handled by me
                          </span>
                        )}
                      </td>
                      <td className="px-5 py-3 text-xs text-[var(--kv-muted-1)] whitespace-nowrap">
                        {new Date(row.timestamp).toLocaleTimeString("en-IN", {
                          timeZone: data?.timezone ?? "Asia/Kolkata",
                          hour: "2-digit",
                          minute: "2-digit",
                        })}
                      </td>
                      <td className="px-5 py-3 text-center kv-money">
                        {row.item_count}
                      </td>
                      <td className="px-5 py-3 kv-mono text-[11px] text-[var(--kv-muted-1)]">
                        {row.payment_method}
                      </td>
                      <td className="px-5 py-3">
                        <span className="kv-mono inline-block rounded-full px-2.5 py-0.5 text-[10px] border border-[var(--kv-hairline)] text-[var(--kv-ink)]">
                          {formatOrderStatus(row.status)}
                        </span>
                      </td>
                      <td className="px-5 py-3 text-right font-semibold kv-money">
                        {formatINR(row.total_amount)}
                      </td>
                      <td className="px-5 py-3 text-right">
                        {isOnline ? (
                          <Link
                            to="/employee/orders"
                            className="kv-btn-secondary !px-3 !py-1 !text-[10px]"
                          >
                            <ExternalLink className="h-3 w-3" />
                            Order
                          </Link>
                        ) : (
                          <button
                            type="button"
                            onClick={() => void openInvoice(row.record_id)}
                            className="kv-btn-secondary !px-3 !py-1 !text-[10px]"
                          >
                            <FileText className="h-3 w-3" />
                            Invoice
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <ReceiptModal
        invoice={receipt}
        open={receiptOpen}
        onOpenChange={setReceiptOpen}
      />
    </div>
  );
}
