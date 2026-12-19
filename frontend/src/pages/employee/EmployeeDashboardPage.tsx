import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, FileText, RefreshCw } from "lucide-react";
import { toast } from "sonner";

import { CountUpNumber } from "@/components/pos/CountUpNumber";
import { ReceiptModal } from "@/components/pos/ReceiptModal";
import { useLiveEventListener } from "@/hooks/useLiveEvents";
import { extractApiError } from "@/lib/api";
import { fetchEmployeeDashboard, fetchInvoice, formatINR } from "@/lib/posApi";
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

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--kv-hairline)] pb-6">
        <div className="space-y-1">
          <p className="kv-mono text-[11px] text-[var(--kv-muted-2)]">
            Store Counter &middot; Live Shift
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

      {/* Big Anton KPIs */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div className="kv-hairline-card kv-fade-up p-6 sm:p-8">
          <p className="kv-mono text-[11px] text-[var(--kv-muted-2)]">
            Today&apos;s Sales Total
          </p>
          <p className="kv-display text-5xl sm:text-6xl text-[var(--kv-cobalt)] mt-3">
            <CountUpNumber
              value={data ? Number(data.today_sales_total) : 0}
              decimals={2}
              prefix="₹"
            />
          </p>
        </div>

        <div
          className="kv-hairline-card kv-fade-up p-6 sm:p-8"
          style={{ animationDelay: "0.08s" }}
        >
          <p className="kv-mono text-[11px] text-[var(--kv-muted-2)]">
            Bills Completed Today
          </p>
          <p className="kv-display text-5xl sm:text-6xl text-[var(--kv-ink)] mt-3">
            <CountUpNumber value={data?.today_bill_count ?? 0} decimals={0} />
          </p>
        </div>
      </div>

      {/* Last 5 sales */}
      <section className="kv-hairline-card kv-fade-up" style={{ animationDelay: "0.14s" }}>
        <div className="flex items-center justify-between gap-3 border-b border-[var(--kv-hairline)] px-5 py-4">
          <h2 className="kv-mono text-xs font-semibold text-[var(--kv-ink)]">
            Last 5 Sales
          </h2>
          <Link
            to="/employee/daily-history"
            className="kv-mono text-[11px] text-[var(--kv-cobalt)] hover:underline"
          >
            View All
          </Link>
        </div>

        {loading && !data ? (
          <p className="p-8 text-center text-sm text-[var(--kv-muted-1)]">
            Loading recent sales...
          </p>
        ) : !data || data.recent_sales.length === 0 ? (
          <p className="p-8 text-center text-sm text-[var(--kv-muted-1)]">
            No sales recorded yet. Open Billing to ring up your first sale.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-[var(--kv-hairline)] text-left kv-mono text-[10px] text-[var(--kv-muted-2)]">
                  <th className="px-5 py-3">Invoice</th>
                  <th className="px-5 py-3">Time</th>
                  <th className="px-5 py-3 text-center">Items</th>
                  <th className="px-5 py-3">Payment</th>
                  <th className="px-5 py-3">Status</th>
                  <th className="px-5 py-3 text-right">Total</th>
                  <th className="px-5 py-3 text-right">Receipt</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--kv-hairline)]">
                {data.recent_sales.map((sale) => (
                  <tr key={sale.id} className="hover:bg-[var(--kv-wash)]/40 transition-colors">
                    <td className="px-5 py-3 font-mono text-xs font-medium">
                      {sale.invoice_number}
                    </td>
                    <td className="px-5 py-3 text-xs text-[var(--kv-muted-1)] whitespace-nowrap">
                      {new Date(sale.sold_at).toLocaleString("en-IN")}
                    </td>
                    <td className="px-5 py-3 text-center kv-money">{sale.item_count}</td>
                    <td className="px-5 py-3 kv-mono text-[11px] text-[var(--kv-muted-1)]">
                      {sale.payment_method ?? "—"}
                    </td>
                    <td className="px-5 py-3">
                      <span
                        className={`kv-mono inline-block rounded-full px-2.5 py-0.5 text-[10px] border ${
                          sale.status === "refunded"
                            ? "border-[var(--kv-cobalt)] text-[var(--kv-cobalt)] bg-[var(--kv-wash)]"
                            : "border-[var(--kv-hairline)] text-[var(--kv-ink)]"
                        }`}
                      >
                        {sale.status}
                      </span>
                    </td>
                    <td className="px-5 py-3 text-right font-semibold kv-money">
                      {formatINR(sale.total_amount)}
                    </td>
                    <td className="px-5 py-3 text-right">
                      <button
                        type="button"
                        onClick={() => void openInvoice(sale.id)}
                        className="kv-btn-secondary !px-3 !py-1 !text-[10px]"
                      >
                        <FileText className="h-3 w-3" />
                        Invoice
                      </button>
                    </td>
                  </tr>
                ))}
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
