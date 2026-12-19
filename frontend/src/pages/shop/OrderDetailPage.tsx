import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, Check } from "lucide-react";
import { toast } from "sonner";

import { extractApiError } from "@/lib/api";
import { formatINR } from "@/lib/posApi";
import {
  cancelCustomerOrder,
  fetchCustomerOrder,
  formatOrderStatus,
} from "@/lib/shopApi";
import type { OrderDetail, OrderStatus } from "@/types/shop";

export function OrderDetailPage() {
  const { id } = useParams<{ id: string }>();
  const ordersPath = "/shop/orders";
  const [order, setOrder] = useState<OrderDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [cancelling, setCancelling] = useState(false);

  const loadOrder = useCallback(async () => {
    const orderId = Number(id);
    if (!orderId) return;
    setLoading(true);
    try {
      setOrder(await fetchCustomerOrder(orderId));
    } catch (err) {
      toast.error(extractApiError(err, "Could not load order."));
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    void loadOrder();
  }, [loadOrder]);

  const handleCancel = async () => {
    if (!order) return;
    if (!window.confirm(`Cancel order ${order.order_number}?`)) return;
    setCancelling(true);
    try {
      setOrder(await cancelCustomerOrder(order.id));
      toast.success("Order cancelled.");
    } catch (err) {
      toast.error(extractApiError(err, "Could not cancel order."));
    } finally {
      setCancelling(false);
    }
  };

  if (loading) {
    return <p className="py-16 text-center text-sm text-[var(--kv-muted-1)]">Loading order...</p>;
  }
  if (!order) {
    return <p className="py-16 text-center text-sm text-[var(--kv-muted-1)]">Order not found.</p>;
  }

  const timelineSteps: Array<{ key: OrderStatus; label: string }> = [
    { key: "pending", label: "Placed" },
    { key: "confirmed", label: "Confirmed" },
    { key: "packed", label: "Packed" },
    order.fulfillment_type === "pickup"
      ? { key: "ready_for_pickup", label: "Ready for Pickup" }
      : { key: "out_for_delivery", label: "Out for Delivery" },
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
        <div className="flex items-center gap-3">
          <span className="kv-mono rounded-full border border-[var(--kv-cobalt)] bg-[var(--kv-wash)] px-3.5 py-1 text-[11px] text-[var(--kv-cobalt)]">
            {formatOrderStatus(order.status)}
          </span>
          {order.can_cancel && (
            <button
              type="button"
              disabled={cancelling}
              onClick={() => void handleCancel()}
              className="kv-btn-secondary !px-4 !py-1.5 !text-[10px]"
            >
              {cancelling ? "Cancelling..." : "Cancel Order"}
            </button>
          )}
        </div>
      </div>

      {order.refund_required && (
        <div className="kv-hairline-card border-[var(--kv-cobalt)] bg-[var(--kv-wash)] p-4 text-sm">
          This cancelled online order has been flagged for a refund.
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12 items-start">
        {/* Vertical timeline */}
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
        </div>

        {/* Items & Summary */}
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
        </div>
      </div>
    </div>
  );
}
