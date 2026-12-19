import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { Search, Undo2 } from "lucide-react";
import { toast } from "sonner";

import { extractApiError } from "@/lib/api";
import { fetchInvoiceByNumber, formatINR, submitReturn } from "@/lib/posApi";
import type { Invoice, ReturnSummary } from "@/types/pos";

export function ReturnsPage() {
  const [searchParams] = useSearchParams();
  const initialInvoice = searchParams.get("invoice") ?? "";

  const [invoiceInput, setInvoiceInput] = useState(initialInvoice);
  const [invoice, setInvoice] = useState<Invoice | null>(null);
  const [loading, setLoading] = useState(false);

  const [returnQty, setReturnQty] = useState<Record<number, number>>({});
  const [reason, setReason] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [refundSummary, setRefundSummary] = useState<ReturnSummary | null>(null);

  const loadInvoice = useCallback(async (number: string) => {
    const cleaned = number.trim();
    if (!cleaned) return;
    setLoading(true);
    setRefundSummary(null);
    try {
      const data = await fetchInvoiceByNumber(cleaned);
      setInvoice(data);
      setReturnQty({});
    } catch (err) {
      setInvoice(null);
      toast.error(extractApiError(err, `Invoice "${cleaned}" not found.`));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (initialInvoice) {
      void loadInvoice(initialInvoice);
    }
  }, [initialInvoice, loadInvoice]);

  const handleSearch = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void loadInvoice(invoiceInput);
  };

  const selectedItems = invoice
    ? invoice.items
        .map((item) => ({
          sale_item_id: item.sale_item_id,
          quantity: returnQty[item.sale_item_id] ?? 0,
          unit_price: Number(item.unit_price),
        }))
        .filter((item) => item.quantity > 0)
    : [];

  const estimatedRefund = selectedItems.reduce(
    (sum, item) => sum + item.quantity * item.unit_price,
    0
  );

  const handleProcessReturn = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!invoice) return;
    if (selectedItems.length === 0) {
      toast.error("Enter a return quantity for at least one item.");
      return;
    }
    if (reason.trim().length < 3) {
      toast.error("Please enter a return reason (min 3 characters).");
      return;
    }

    setSubmitting(true);
    try {
      const summary = await submitReturn(invoice.sale_id, {
        items: selectedItems.map(({ sale_item_id, quantity }) => ({
          sale_item_id,
          quantity,
        })),
        reason: reason.trim(),
      });
      setRefundSummary(summary);
      toast.success(
        `Refund processed: ${formatINR(summary.refund_amount)}`
      );
      setReason("");
      // Reload invoice to reflect updated returnable quantities
      const refreshed = await fetchInvoiceByNumber(invoice.invoice_number);
      setInvoice(refreshed);
      setReturnQty({});
    } catch (err) {
      toast.error(extractApiError(err, "Failed to process return."));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="border-b border-[var(--kv-hairline)] pb-4">
        <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
          Partial &amp; Full Refunds
        </p>
        <h1 className="kv-display kv-glitch text-3xl sm:text-4xl text-[var(--kv-ink)]">
          Returns
        </h1>
      </div>

      <form
        onSubmit={handleSearch}
        className="kv-hairline-card p-4 flex flex-col gap-3 sm:flex-row sm:items-end"
      >
        <div className="flex-1 space-y-1.5">
          <label
            htmlFor="ret-invoice-search"
            className="kv-mono block text-[10px] text-[var(--kv-muted-2)]"
          >
            Invoice Number
          </label>
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--kv-muted-2)]" />
            <input
              id="ret-invoice-search"
              type="text"
              placeholder="INV-20261219-0001"
              value={invoiceInput}
              onChange={(e) => setInvoiceInput(e.target.value)}
              className="w-full border border-[var(--kv-hairline)] pl-9 pr-3 py-2.5 text-sm font-mono focus:border-[var(--kv-cobalt)] focus:outline-none"
              required
            />
          </div>
        </div>
        <button type="submit" disabled={loading} className="kv-btn-primary !py-2.5">
          {loading ? "Searching..." : "Find Invoice"}
        </button>
      </form>

      {refundSummary && (
        <div className="kv-hairline-card kv-fade-up border-[var(--kv-cobalt)] bg-[var(--kv-wash)] p-5 space-y-2">
          <p className="kv-mono text-[10px] text-[var(--kv-cobalt)]">
            Refund Completed &middot; Stock Restored
          </p>
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <p className="text-sm font-medium text-[var(--kv-ink)]">
              Invoice <span className="font-mono">{refundSummary.invoice_number}</span>{" "}
              (status: <span className="uppercase">{refundSummary.sale_status}</span>)
            </p>
            <p className="kv-display text-3xl text-[var(--kv-cobalt)] kv-money">
              {formatINR(refundSummary.refund_amount)}
            </p>
          </div>
          <p className="text-xs text-[var(--kv-muted-1)]">
            Reason: {refundSummary.reason}
          </p>
        </div>
      )}

      {invoice && (
        <form onSubmit={(e) => void handleProcessReturn(e)} className="kv-hairline-card overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--kv-hairline)] px-5 py-4">
            <div>
              <p className="font-mono text-sm font-semibold">{invoice.invoice_number}</p>
              <p className="text-xs text-[var(--kv-muted-1)]">
                Sold {new Date(invoice.sold_at).toLocaleString("en-IN")} by{" "}
                {invoice.cashier_name}
              </p>
            </div>
            <span className="kv-mono rounded-full border border-[var(--kv-hairline)] px-3 py-1 text-[10px]">
              {invoice.status}
            </span>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-[var(--kv-hairline)] text-left kv-mono text-[10px] text-[var(--kv-muted-2)]">
                  <th className="px-5 py-3">Item</th>
                  <th className="px-4 py-3 text-right">Unit Price</th>
                  <th className="px-4 py-3 text-center">Sold</th>
                  <th className="px-4 py-3 text-center">Returned</th>
                  <th className="px-4 py-3 text-center">Returnable</th>
                  <th className="px-5 py-3 text-center">Return Qty</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--kv-hairline)]">
                {invoice.items.map((item) => {
                  const val = returnQty[item.sale_item_id] ?? 0;
                  return (
                    <tr key={item.sale_item_id}>
                      <td className="px-5 py-3">
                        <p className="font-medium">{item.product_name}</p>
                        <p className="font-mono text-[11px] text-[var(--kv-muted-2)]">
                          {item.barcode}
                        </p>
                      </td>
                      <td className="px-4 py-3 text-right kv-money">
                        {formatINR(item.unit_price)}
                      </td>
                      <td className="px-4 py-3 text-center kv-money">{item.quantity}</td>
                      <td className="px-4 py-3 text-center kv-money text-[var(--kv-muted-2)]">
                        {item.returned_quantity}
                      </td>
                      <td className="px-4 py-3 text-center kv-money font-semibold">
                        {item.returnable_quantity}
                      </td>
                      <td className="px-5 py-3 text-center">
                        <input
                          type="number"
                          min={0}
                          max={item.returnable_quantity}
                          disabled={item.returnable_quantity === 0}
                          value={val}
                          onChange={(e) => {
                            const raw = parseInt(e.target.value, 10);
                            const clamped = Number.isNaN(raw)
                              ? 0
                              : Math.max(0, Math.min(item.returnable_quantity, raw));
                            setReturnQty((prev) => ({
                              ...prev,
                              [item.sale_item_id]: clamped,
                            }));
                          }}
                          className="w-20 border border-[var(--kv-hairline)] py-1.5 text-center text-sm kv-money focus:border-[var(--kv-cobalt)] focus:outline-none disabled:opacity-40"
                        />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="border-t border-[var(--kv-hairline)] p-5 flex flex-col gap-4 sm:flex-row sm:items-end">
            <div className="flex-1 space-y-1.5">
              <label
                htmlFor="ret-reason"
                className="kv-mono block text-[10px] text-[var(--kv-muted-2)]"
              >
                Return Reason (required)
              </label>
              <input
                id="ret-reason"
                type="text"
                placeholder="e.g. Damaged pack, wrong item purchased"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                required
                minLength={3}
                className="w-full border border-[var(--kv-hairline)] px-3 py-2.5 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
              />
            </div>

            <div className="text-right shrink-0 space-y-1">
              <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
                Estimated Refund
              </p>
              <p className="kv-display text-3xl kv-money text-[var(--kv-cobalt)]">
                {formatINR(estimatedRefund)}
              </p>
            </div>

            <button
              type="submit"
              disabled={submitting || selectedItems.length === 0}
              className="kv-btn-primary !py-3 shrink-0"
            >
              <Undo2 className="h-3.5 w-3.5" />
              {submitting ? "Processing..." : "Confirm Return"}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
