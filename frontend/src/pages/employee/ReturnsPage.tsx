import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { Check, RefreshCw, Search, Undo2, X } from "lucide-react";
import { toast } from "sonner";

import { useLiveEventListener } from "@/hooks/useLiveEvents";
import { extractApiError } from "@/lib/api";
import { fetchInvoiceByNumber, formatINR, submitReturn } from "@/lib/posApi";
import { confirmStaffReturn, fetchStaffReturns, rejectStaffReturn } from "@/lib/shopApi";
import type { Invoice, ReturnSummary } from "@/types/pos";
import type { ReturnRequest } from "@/types/shop";

export function ReturnsPage() {
  const [searchParams] = useSearchParams();
  const initialInvoice = searchParams.get("invoice") ?? "";
  const [tab, setTab] = useState<"online" | "pos">(initialInvoice ? "pos" : "online");

  // Online return requests state
  const [onlineReturns, setOnlineReturns] = useState<ReturnRequest[]>([]);
  const [statusFilter, setStatusFilter] = useState<string>("REQUESTED");
  const [onlineLoading, setOnlineLoading] = useState(true);
  const [sellableMap, setSellableMap] = useState<Record<number, boolean>>({});
  const [rejectingId, setRejectingId] = useState<number | null>(null);
  const [rejectReason, setRejectReason] = useState("");
  const [busyId, setBusyId] = useState<number | null>(null);

  const loadOnlineReturns = useCallback(async () => {
    setOnlineLoading(true);
    try {
      const data = await fetchStaffReturns(statusFilter || undefined);
      setOnlineReturns(data);
      // Default every undecided item to sellable=false (safer so staff explicitly opt-in to restock!)
      setSellableMap((prev) => {
        const next = { ...prev };
        data.forEach((ret) => {
          ret.items.forEach((it) => {
            if (next[it.id] === undefined) next[it.id] = false;
          });
        });
        return next;
      });
    } catch (err) {
      toast.error(extractApiError(err, "Failed to load online return requests."));
    } finally {
      setOnlineLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    if (tab === "online") void loadOnlineReturns();
  }, [tab, loadOnlineReturns]);

  useLiveEventListener(
    useCallback(
      (ev) => {
        if (
          tab === "online" &&
          (ev.type === "return_requested" ||
            ev.type === "return_status_changed" ||
            ev.type === "poll_refresh" ||
            ev.type === "window_focus")
        ) {
          void loadOnlineReturns();
        }
      },
      [tab, loadOnlineReturns]
    )
  );

  const handleConfirmOnline = async (ret: ReturnRequest) => {
    setBusyId(ret.id);
    try {
      await confirmStaffReturn(
        ret.id,
        ret.items.map((it) => ({
          return_item_id: it.id,
          is_sellable: Boolean(sellableMap[it.id]),
        }))
      );
      toast.success(`Return #${ret.id} confirmed. Payments were not auto-refunded.`);
      await loadOnlineReturns();
    } catch (err) {
      toast.error(extractApiError(err, "Could not confirm return."));
    } finally {
      setBusyId(null);
    }
  };

  const handleRejectOnline = async (retId: number) => {
    const cleaned = rejectReason.trim();
    if (cleaned.length < 3) {
      toast.error("Please provide a rejection reason (at least 3 characters).");
      return;
    }
    setBusyId(retId);
    try {
      await rejectStaffReturn(retId, cleaned);
      toast.success(`Return #${retId} rejected.`);
      setRejectingId(null);
      setRejectReason("");
      await loadOnlineReturns();
    } catch (err) {
      toast.error(extractApiError(err, "Could not reject return."));
    } finally {
      setBusyId(null);
    }
  };

  // Existing POS invoice returns state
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
      toast.success(`Refund processed: ${formatINR(summary.refund_amount)}`);
      setReason("");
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
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[var(--kv-hairline)] pb-4">
        <div>
          <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
            Online Requests &amp; In-Store Refunds
          </p>
          <h1 className="kv-display kv-glitch text-3xl sm:text-4xl text-[var(--kv-ink)]">
            Returns
          </h1>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => setTab("online")}
            className={`kv-btn-secondary !px-4 !py-1.5 !text-[10px] ${
              tab === "online" ? "kv-btn-pill-active" : ""
            }`}
          >
            Online Order Returns
          </button>
          <button
            type="button"
            onClick={() => setTab("pos")}
            className={`kv-btn-secondary !px-4 !py-1.5 !text-[10px] ${
              tab === "pos" ? "kv-btn-pill-active" : ""
            }`}
          >
            POS Invoice Returns
          </button>
        </div>
      </div>

      {tab === "online" ? (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap gap-2">
              {[
                { value: "REQUESTED", label: "Pending" },
                { value: "CONFIRMED", label: "Confirmed" },
                { value: "REJECTED", label: "Rejected" },
                { value: "", label: "All" },
              ].map((f) => (
                <button
                  key={f.value || "all"}
                  type="button"
                  onClick={() => setStatusFilter(f.value)}
                  className={`kv-btn-secondary !px-3.5 !py-1.5 !text-[10px] ${
                    statusFilter === f.value ? "kv-btn-pill-active" : ""
                  }`}
                >
                  {f.label}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={() => void loadOnlineReturns()}
              disabled={onlineLoading}
              className="kv-btn-secondary !py-1.5 !text-[10px]"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${onlineLoading ? "animate-spin" : ""}`} />
              Refresh
            </button>
          </div>

          <p className="text-xs text-[var(--kv-muted-2)]">
            Mark each returned item as <strong>Sellable</strong> to add it back to stock. Damaged items are never restocked. Confirming a return does not mark payments as refunded automatically.
          </p>

          {onlineLoading ? (
            <p className="py-10 text-center text-sm text-[var(--kv-muted-1)]">Loading returns...</p>
          ) : onlineReturns.length === 0 ? (
            <div className="kv-hairline-card p-10 text-center text-sm text-[var(--kv-muted-1)]">
              No return requests match this filter.
            </div>
          ) : (
            <div className="space-y-4">
              {onlineReturns.map((ret) => (
                <div key={ret.id} className="kv-hairline-card p-5 space-y-4">
                  <div className="flex flex-wrap items-start justify-between gap-2 border-b border-[var(--kv-hairline)] pb-3">
                    <div>
                      <p className="font-mono text-xs font-semibold text-[var(--kv-cobalt)]">
                        Order #{ret.order_number} &middot; Return #{ret.id}
                      </p>
                      <p className="text-sm font-semibold">{ret.customer_name}</p>
                      <p className="text-xs text-[var(--kv-muted-2)]">
                        {new Date(ret.created_at).toLocaleString("en-IN")} &middot; {ret.customer_email}
                      </p>
                    </div>
                    <div className="text-right space-y-1">
                      <span
                        className={`kv-mono inline-block rounded-full border px-2.5 py-0.5 text-[10px] ${
                          ret.status === "CONFIRMED"
                            ? "border-[#2f63ff] bg-[#eef2ff] text-[#2f63ff]"
                            : ret.status === "REJECTED"
                              ? "border-[#f5c2c2] bg-[#fff5f5] text-[#a11616]"
                              : "border-[var(--kv-hairline)]"
                        }`}
                      >
                        {ret.status}
                      </span>
                      <p className="kv-display text-2xl kv-money text-[var(--kv-ink)]">
                        {formatINR(ret.refund_amount)}
                      </p>
                    </div>
                  </div>

                  <p className="text-sm">
                    <strong>Customer reason:</strong> {ret.reason}
                  </p>
                  {ret.rejection_reason && (
                    <p className="text-sm text-[#a11616]">
                      <strong>Rejection reason:</strong> {ret.rejection_reason}
                    </p>
                  )}

                  <ul className="divide-y divide-[var(--kv-hairline)] border border-[var(--kv-hairline)]">
                    {ret.items.map((it) => (
                      <li
                        key={it.id}
                        className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5 text-sm"
                      >
                        <div>
                          <p className="font-medium">{it.product_name}</p>
                          <p className="text-xs text-[var(--kv-muted-2)] kv-money">
                            Qty {it.quantity} &times; {formatINR(it.unit_price)} ={" "}
                            {formatINR(it.line_total)}
                          </p>
                        </div>
                        {ret.status === "REQUESTED" ? (
                          <label className="inline-flex items-center gap-2 text-xs cursor-pointer select-none">
                            <input
                              type="checkbox"
                              checked={Boolean(sellableMap[it.id])}
                              onChange={(e) =>
                                setSellableMap((prev) => ({
                                  ...prev,
                                  [it.id]: e.target.checked,
                                }))
                              }
                            />
                            <span>
                              {sellableMap[it.id]
                                ? "Sellable (restock)"
                                : "Damaged (do not restock)"}
                            </span>
                          </label>
                        ) : (
                          <span className="kv-mono text-[10px] text-[var(--kv-muted-1)]">
                            {it.restocked
                              ? "Restocked (Sellable)"
                              : it.is_sellable === false
                                ? "Damaged (Not restocked)"
                                : "Not restocked"}
                          </span>
                        )}
                      </li>
                    ))}
                  </ul>

                  {ret.status === "REQUESTED" && (
                    <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
                      {rejectingId === ret.id ? (
                        <div className="flex w-full flex-col gap-2 sm:flex-row sm:items-center">
                          <input
                            type="text"
                            placeholder="Reason for rejecting return..."
                            value={rejectReason}
                            onChange={(e) => setRejectReason(e.target.value)}
                            className="flex-1 border border-[var(--kv-hairline)] px-3 py-2 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
                          />
                          <button
                            type="button"
                            disabled={busyId === ret.id}
                            onClick={() => void handleRejectOnline(ret.id)}
                            className="kv-btn-primary !px-4 !py-2 !text-[10px]"
                          >
                            Submit Reject
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setRejectingId(null);
                              setRejectReason("");
                            }}
                            className="kv-btn-secondary !px-3 !py-2 !text-[10px]"
                          >
                            Cancel
                          </button>
                        </div>
                      ) : (
                        <>
                          <button
                            type="button"
                            disabled={busyId === ret.id}
                            onClick={() => {
                              setRejectingId(ret.id);
                              setRejectReason("");
                            }}
                            className="kv-btn-secondary !px-4 !py-2 !text-[10px] inline-flex items-center gap-1"
                          >
                            <X className="h-3.5 w-3.5" />
                            Reject
                          </button>
                          <button
                            type="button"
                            disabled={busyId === ret.id}
                            onClick={() => void handleConfirmOnline(ret)}
                            className="kv-btn-primary !px-4 !py-2 !text-[10px] inline-flex items-center gap-1"
                          >
                            <Check className="h-3.5 w-3.5" />
                            {busyId === ret.id ? "Saving..." : "Confirm Return"}
                          </button>
                        </>
                      )}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      ) : (
        <>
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
        </>
      )}
    </div>
  );
}
