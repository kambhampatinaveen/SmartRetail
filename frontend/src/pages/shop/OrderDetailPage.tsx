import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, Check, RotateCcw, X } from "lucide-react";
import { toast } from "sonner";

import { useLiveEventListener } from "@/hooks/useLiveEvents";
import { extractApiError } from "@/lib/api";
import { formatINR } from "@/lib/posApi";
import {
  cancelCustomerOrder,
  createCustomerReturnRequest,
  fetchCustomerOrder,
  fetchCustomerOrderReturns,
  formatOrderStatus,
} from "@/lib/shopApi";
import type { OrderDetail, OrderStatus, ReturnRequest } from "@/types/shop";

export function OrderDetailPage() {
  const { id } = useParams<{ id: string }>();
  const ordersPath = "/shop/orders";
  const [order, setOrder] = useState<OrderDetail | null>(null);
  const [returns, setReturns] = useState<ReturnRequest[]>([]);
  const [loading, setLoading] = useState(true);

  // Cancel modal
  const [cancelOpen, setCancelOpen] = useState(false);
  const [cancelReason, setCancelReason] = useState("");
  const [cancelling, setCancelling] = useState(false);

  // Return modal
  const [returnOpen, setReturnOpen] = useState(false);
  const [returnQty, setReturnQty] = useState<Record<number, number>>({});
  const [returnReason, setReturnReason] = useState("");
  const [submittingReturn, setSubmittingReturn] = useState(false);

  const loadOrder = useCallback(async (silent = false) => {
    const orderId = Number(id);
    if (!orderId) return;
    if (!silent) setLoading(true);
    try {
      const [ord, rets] = await Promise.all([
        fetchCustomerOrder(orderId),
        fetchCustomerOrderReturns(orderId).catch(() => [] as ReturnRequest[]),
      ]);
      setOrder(ord);
      setReturns(rets);
    } catch (err) {
      if (!silent) toast.error(extractApiError(err, "Could not load order."));
    } finally {
      if (!silent) setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    void loadOrder();
  }, [loadOrder]);

  useLiveEventListener(
    useCallback(
      (ev) => {
        if (
          ev.type === "order_status_changed" ||
          ev.type === "return_status_changed" ||
          ev.type === "poll_refresh" ||
          ev.type === "window_focus"
        ) {
          void loadOrder(true);
        }
      },
      [loadOrder]
    )
  );

  const handleConfirmCancel = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!order) return;
    const cleaned = cancelReason.trim();
    if (cleaned.length < 3) {
      toast.error("Please enter a cancellation reason (at least 3 characters).");
      return;
    }
    setCancelling(true);
    try {
      setOrder(await cancelCustomerOrder(order.id, cleaned));
      setCancelOpen(false);
      setCancelReason("");
      toast.success("Order cancelled.");
    } catch (err) {
      toast.error(extractApiError(err, "Could not cancel order."));
    } finally {
      setCancelling(false);
    }
  };

  // Remaining returnable quantity per order_item_id across REQUESTED/CONFIRMED requests
  const claimedByItem = new Map<number, number>();
  returns.forEach((ret) => {
    if (ret.status === "REQUESTED" || ret.status === "CONFIRMED") {
      ret.items.forEach((ri) => {
        claimedByItem.set(ri.order_item_id, (claimedByItem.get(ri.order_item_id) ?? 0) + ri.quantity);
      });
    }
  });
  const hasPendingReturn = returns.some((r) => r.status === "REQUESTED");
  const hasReturnableItems =
    order?.items.some((oi) => oi.quantity - (claimedByItem.get(oi.id) ?? 0) > 0) ?? false;

  const handleSubmitReturn = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!order) return;
    const selected = order.items
      .map((oi) => ({ order_item_id: oi.id, quantity: returnQty[oi.id] ?? 0 }))
      .filter((x) => x.quantity > 0);
    if (selected.length === 0) {
      toast.error("Select at least one item quantity to return.");
      return;
    }
    const cleaned = returnReason.trim();
    if (cleaned.length < 3) {
      toast.error("Please enter a return reason (at least 3 characters).");
      return;
    }
    setSubmittingReturn(true);
    try {
      await createCustomerReturnRequest(order.id, { items: selected, reason: cleaned });
      toast.success("Return request submitted.");
      setReturnOpen(false);
      setReturnQty({});
      setReturnReason("");
      await loadOrder(true);
    } catch (err) {
      toast.error(extractApiError(err, "Could not submit return request."));
    } finally {
      setSubmittingReturn(false);
    }
  };

  if (loading) {
    return <p className="py-16 text-center text-sm text-[var(--kv-muted-1)]">Loading order...</p>;
  }
  if (!order) {
    return <p className="py-16 text-center text-sm text-[var(--kv-muted-1)]">Order not found.</p>;
  }

  const timelineSteps: Array<{ key: OrderStatus; label: string }> =
    order.fulfillment_type === "pickup"
      ? [
          { key: "pending", label: "Placed" },
          { key: "confirmed", label: "Confirmed" },
          { key: "packing", label: "Preparing" },
          { key: "ready_for_pickup", label: "Ready for Pickup" },
          { key: "completed", label: "Completed" },
        ]
      : [
          { key: "pending", label: "Placed" },
          { key: "confirmed", label: "Confirmed" },
          { key: "packing", label: "Preparing" },
          { key: "packed", label: "Ready for Delivery" },
          { key: "out_for_delivery", label: "Out for Delivery" },
          { key: "completed", label: "Completed" },
        ];

  const timestampMap = new Map<string, string>();
  order.status_history.forEach((h) => timestampMap.set(h.status, h.created_at));
  const currentIdx = timelineSteps.findIndex((s) => s.key === order.status);

  return (
    <div className="space-y-6">
      <Link
        to={ordersPath}
        className="inline-flex items-center gap-1.5 kv-mono text-[11px] text-[var(--kv-muted-1)] hover:text-[var(--kv-cobalt)]"
      >
        <ArrowLeft className="h-3.5 w-3.5" />
        All Orders
      </Link>

      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--kv-hairline)] pb-4">
        <div>
          <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
            Placed {new Date(order.placed_at).toLocaleString("en-IN")}
          </p>
          <h1 className="kv-display kv-glitch text-4xl text-[var(--kv-ink)]">
            {order.order_number}
          </h1>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <span className="kv-mono rounded-full border border-[var(--kv-cobalt)] bg-[var(--kv-wash)] px-3.5 py-1 text-[11px] text-[var(--kv-cobalt)]">
            {formatOrderStatus(order.status)}
          </span>
          {order.can_cancel && (
            <button
              type="button"
              onClick={() => setCancelOpen(true)}
              className="kv-btn-secondary !px-4 !py-1.5 !text-[10px]"
            >
              Cancel Order
            </button>
          )}
          {order.can_return && !hasPendingReturn && hasReturnableItems && (
            <button
              type="button"
              onClick={() => {
                setReturnQty({});
                setReturnReason("");
                setReturnOpen(true);
              }}
              className="kv-btn-secondary !px-4 !py-1.5 !text-[10px] inline-flex items-center gap-1.5"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Return
            </button>
          )}
        </div>
      </div>

      {order.cancel_reason && (
        <div className="kv-hairline-card border-[#f5c2c2] bg-[#fff5f5] p-4 text-sm text-[#8a1c1c]">
          <strong>Cancellation reason:</strong> {order.cancel_reason}
        </div>
      )}

      {order.refund_required && (
        <div className="kv-hairline-card border-[var(--kv-cobalt)] bg-[var(--kv-wash)] p-4 text-sm">
          This cancelled online order has been flagged for a refund review.
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12 items-start">
        <div className="lg:col-span-5 kv-hairline-card p-6 space-y-5">
          <h2 className="kv-mono text-xs font-semibold">Order Timeline</h2>
          {order.status === "cancelled" ? (
            <div className="space-y-3">
              {order.status_history.map((evt, idx) => (
                <div key={idx} className="flex gap-3">
                  <div className="h-3 w-3 mt-1 rounded-full bg-[var(--kv-cobalt)] shrink-0" />
                  <div>
                    <p className="text-sm font-semibold">{formatOrderStatus(evt.status)}</p>
                    <p className="text-xs text-[var(--kv-muted-2)]">
                      {new Date(evt.created_at).toLocaleString("en-IN")}
                    </p>
                    {evt.notes && <p className="text-xs text-[var(--kv-muted-1)]">{evt.notes}</p>}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <ol className="space-y-5">
              {timelineSteps.map((step, idx) => {
                const done = currentIdx >= idx;
                const active = currentIdx === idx;
                const ts = timestampMap.get(step.key);
                return (
                  <li key={step.key} className="flex gap-3.5">
                    <div className="flex flex-col items-center">
                      <div
                        className={`flex h-6 w-6 items-center justify-center rounded-full border text-xs ${
                          active
                            ? "border-[var(--kv-cobalt)] bg-[var(--kv-cobalt)] text-white"
                            : done
                              ? "border-[var(--kv-cobalt)] bg-[var(--kv-wash)] text-[var(--kv-cobalt)]"
                              : "border-[var(--kv-hairline)] text-[var(--kv-muted-2)]"
                        }`}
                      >
                        {done ? <Check className="h-3.5 w-3.5" /> : idx + 1}
                      </div>
                      {idx < timelineSteps.length - 1 && (
                        <div
                          className={`w-px flex-1 min-h-[20px] ${
                            currentIdx > idx ? "bg-[var(--kv-cobalt)]" : "bg-[var(--kv-hairline)]"
                          }`}
                        />
                      )}
                    </div>
                    <div className="pb-1">
                      <p
                        className={`text-sm font-semibold ${
                          active ? "text-[var(--kv-cobalt)]" : done ? "text-[var(--kv-ink)]" : "text-[var(--kv-muted-2)]"
                        }`}
                      >
                        {step.label}
                      </p>
                      <p className="text-xs text-[var(--kv-muted-2)]">
                        {ts ? new Date(ts).toLocaleString("en-IN") : "Pending"}
                      </p>
                    </div>
                  </li>
                );
              })}
            </ol>
          )}
          {order.can_return && order.return_window_ends_at && (
            <p className="border-t border-[var(--kv-hairline)] pt-3 text-[11px] text-[var(--kv-muted-2)]">
              Eligible for return until {new Date(order.return_window_ends_at).toLocaleString("en-IN")} (within 48 hours of delivery).
            </p>
          )}
        </div>

        <div className="lg:col-span-7 space-y-5">
          <div className="kv-hairline-card overflow-hidden">
            <div className="border-b border-[var(--kv-hairline)] px-5 py-3">
              <h2 className="kv-mono text-xs font-semibold">Items</h2>
            </div>
            <ul className="divide-y divide-[var(--kv-hairline)]">
              {order.items.map((item) => (
                <li key={item.id} className="px-5 py-3 flex justify-between gap-3 text-sm">
                  <div>
                    <p className="font-medium">{item.product_name}</p>
                    <p className="text-xs text-[var(--kv-muted-2)] kv-money">
                      {item.quantity} &times; {formatINR(item.unit_price)}
                    </p>
                  </div>
                  <span className="font-semibold kv-money">{formatINR(item.line_total)}</span>
                </li>
              ))}
            </ul>
            <div className="border-t border-[var(--kv-hairline)] px-5 py-4 space-y-1.5 text-sm">
              <div className="flex justify-between">
                <span className="text-[var(--kv-muted-1)]">Subtotal</span>
                <span className="kv-money">{formatINR(order.subtotal)}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-[var(--kv-muted-1)]">Delivery Fee</span>
                <span className="kv-money">
                  {Number(order.delivery_fee) === 0 ? "FREE" : formatINR(order.delivery_fee)}
                </span>
              </div>
              <div className="flex items-baseline justify-between pt-2 border-t border-[var(--kv-hairline)]">
                <span className="kv-mono text-xs font-semibold">Total</span>
                <span className="kv-display text-3xl text-[var(--kv-cobalt)] kv-money">
                  {formatINR(order.total_amount)}
                </span>
              </div>
            </div>
          </div>

          <div className="kv-hairline-card p-5 space-y-2 text-sm">
            <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
              Fulfillment &amp; Payment
            </p>
            <p className="font-medium">{order.shipping_address ?? "Store Pickup"}</p>
            <p className="text-xs text-[var(--kv-muted-1)] uppercase font-mono">
              {order.payment_method} &middot; Payment: {order.payment_status ?? "pending"}
            </p>
          </div>

          {returns.length > 0 && (
            <div className="kv-hairline-card p-5 space-y-3">
              <h2 className="kv-mono text-xs font-semibold">Return Requests</h2>
              {returns.map((ret) => (
                <div key={ret.id} className="border border-[var(--kv-hairline)] p-3.5 space-y-2 text-sm">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="kv-mono text-[10px] font-semibold">
                      Return #{ret.id} &middot; {new Date(ret.created_at).toLocaleString("en-IN")}
                    </span>
                    <span
                      className={`kv-mono rounded-full border px-2.5 py-0.5 text-[10px] ${
                        ret.status === "CONFIRMED"
                          ? "border-[#2f63ff] bg-[#eef2ff] text-[#2f63ff]"
                          : ret.status === "REJECTED"
                            ? "border-[#f5c2c2] bg-[#fff5f5] text-[#a11616]"
                            : "border-[var(--kv-hairline)] text-[var(--kv-ink)]"
                      }`}
                    >
                      {ret.status}
                    </span>
                  </div>
                  <p className="text-xs text-[var(--kv-muted-1)]">
                    <strong>Reason:</strong> {ret.reason}
                  </p>
                  {ret.rejection_reason && (
                    <p className="text-xs text-[#a11616]">
                      <strong>Rejection reason:</strong> {ret.rejection_reason}
                    </p>
                  )}
                  <ul className="space-y-1 text-xs text-[var(--kv-muted-1)]">
                    {ret.items.map((ri) => (
                      <li key={ri.id} className="flex justify-between">
                        <span>
                          {ri.product_name} &times; {ri.quantity}
                        </span>
                        <span className="kv-money">{formatINR(ri.line_total)}</span>
                      </li>
                    ))}
                  </ul>
                  <p className="text-xs font-semibold kv-money pt-1 border-t border-[var(--kv-hairline)]">
                    Returned Amount: {formatINR(ret.refund_amount)}
                  </p>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Cancel Order Modal */}
      {cancelOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4"
          onClick={() => setCancelOpen(false)}
        >
          <form
            onSubmit={(e) => void handleConfirmCancel(e)}
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md border border-[var(--kv-hairline)] bg-white p-6 space-y-4 shadow-xl"
          >
            <div className="flex items-center justify-between border-b border-[var(--kv-hairline)] pb-3">
              <h2 className="text-lg font-bold">Cancel Order {order.order_number}?</h2>
              <button type="button" onClick={() => setCancelOpen(false)} className="cursor-pointer">
                <X className="h-5 w-5 text-[var(--kv-muted-2)]" />
              </button>
            </div>
            <p className="text-xs text-[var(--kv-muted-1)]">
              Please tell us why you want to cancel this order. Stock will be released back to the store.
            </p>
            <textarea
              required
              minLength={3}
              maxLength={500}
              rows={3}
              placeholder="e.g. Ordered by mistake, found another item..."
              value={cancelReason}
              onChange={(e) => setCancelReason(e.target.value)}
              className="w-full border border-[var(--kv-hairline)] p-2.5 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setCancelOpen(false)}
                className="kv-btn-secondary !px-4 !py-2 !text-[11px]"
              >
                Keep Order
              </button>
              <button
                type="submit"
                disabled={cancelling}
                className="kv-btn-primary !px-5 !py-2 !text-[11px]"
              >
                {cancelling ? "Cancelling..." : "Confirm Cancel"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Return Request Modal */}
      {returnOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4"
          onClick={() => setReturnOpen(false)}
        >
          <form
            onSubmit={(e) => void handleSubmitReturn(e)}
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-lg border border-[var(--kv-hairline)] bg-white p-6 space-y-4 shadow-xl max-h-[85vh] overflow-y-auto"
          >
            <div className="flex items-center justify-between border-b border-[var(--kv-hairline)] pb-3">
              <h2 className="text-lg font-bold">Request Return — {order.order_number}</h2>
              <button type="button" onClick={() => setReturnOpen(false)} className="cursor-pointer">
                <X className="h-5 w-5 text-[var(--kv-muted-2)]" />
              </button>
            </div>
            <p className="text-xs text-[var(--kv-muted-1)]">
              Choose the items and quantities you want to return, and describe the issue.
            </p>
            <div className="divide-y divide-[var(--kv-hairline)] border border-[var(--kv-hairline)]">
              {order.items.map((oi) => {
                const maxQty = oi.quantity - (claimedByItem.get(oi.id) ?? 0);
                if (maxQty <= 0) return null;
                return (
                  <div key={oi.id} className="flex items-center justify-between gap-3 p-3 text-sm">
                    <div>
                      <p className="font-medium">{oi.product_name}</p>
                      <p className="text-xs text-[var(--kv-muted-2)] kv-money">
                        {formatINR(oi.unit_price)} &middot; Max {maxQty}
                      </p>
                    </div>
                    <input
                      type="number"
                      min={0}
                      max={maxQty}
                      value={returnQty[oi.id] ?? 0}
                      onChange={(e) => {
                        const raw = parseInt(e.target.value, 10);
                        const clamped = Number.isNaN(raw) ? 0 : Math.max(0, Math.min(maxQty, raw));
                        setReturnQty((prev) => ({ ...prev, [oi.id]: clamped }));
                      }}
                      className="w-20 border border-[var(--kv-hairline)] py-1 text-center text-sm kv-money"
                    />
                  </div>
                );
              })}
            </div>
            <textarea
              required
              minLength={3}
              maxLength={500}
              rows={3}
              placeholder="e.g. Damaged pack, wrong item received..."
              value={returnReason}
              onChange={(e) => setReturnReason(e.target.value)}
              className="w-full border border-[var(--kv-hairline)] p-2.5 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setReturnOpen(false)}
                className="kv-btn-secondary !px-4 !py-2 !text-[11px]"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={submittingReturn}
                className="kv-btn-primary !px-5 !py-2 !text-[11px]"
              >
                {submittingReturn ? "Submitting..." : "Submit Return Request"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
