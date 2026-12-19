import { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { toast } from "sonner";

import { extractApiError } from "@/lib/api";
import { formatINR } from "@/lib/posApi";
import {
  fetchStaffOrders,
  formatOrderStatus,
  updateStaffOrderStatus,
} from "@/lib/shopApi";
import type { OrderStatus, OrderSummary } from "@/types/shop";

const STATUS_FILTERS: Array<{ value: string; label: string }> = [
  { value: "", label: "All" },
  { value: "pending", label: "Pending" },
  { value: "confirmed", label: "Confirmed" },
  { value: "packed", label: "Packed" },
  { value: "out_for_delivery", label: "Out for Delivery" },
  { value: "ready_for_pickup", label: "Ready for Pickup" },
  { value: "completed", label: "Completed" },
  { value: "cancelled", label: "Cancelled" },
];

export function OnlineOrdersPage() {
  const [orders, setOrders] = useState<OrderSummary[]>([]);
  const [statusFilter, setStatusFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [updatingId, setUpdatingId] = useState<number | null>(null);

  const loadOrders = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetchStaffOrders({
        status: (statusFilter || undefined) as OrderStatus | undefined,
        page_size: 50,
      });
      setOrders(res.items);
    } catch (err) {
      toast.error(extractApiError(err, "Failed to load online orders."));
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    void loadOrders();
  }, [loadOrders]);

  const advance = async (order: OrderSummary, target: OrderStatus) => {
    setUpdatingId(order.id);
    try {
      await updateStaffOrderStatus(order.id, target);
      toast.success(
        `${order.order_number} marked ${formatOrderStatus(target)}.`
      );
      await loadOrders();
    } catch (err) {
      toast.error(extractApiError(err, "Could not update order status."));
    } finally {
      setUpdatingId(null);
    }
  };

  const nextAction = (order: OrderSummary): { label: string; target: OrderStatus } | null => {
    if (order.status === "confirmed") {
      return { label: "Mark Packed", target: "packed" };
    }
    if (order.status === "packed") {
      return order.fulfillment_type === "pickup"
        ? { label: "Ready for Pickup", target: "ready_for_pickup" }
        : { label: "Out for Delivery", target: "out_for_delivery" };
    }
    if (order.status === "out_for_delivery" || order.status === "ready_for_pickup") {
      return { label: "Complete", target: "completed" };
    }
    return null;
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[var(--kv-hairline)] pb-4">
        <div>
          <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
            Online Fulfillment Queue
          </p>
          <h1 className="kv-display text-3xl sm:text-4xl text-[var(--kv-ink)]">
            Online Orders
          </h1>
        </div>
        <button
          type="button"
          onClick={() => void loadOrders()}
          disabled={loading}
          className="kv-btn-secondary !py-2"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      <div className="flex flex-wrap gap-2">
        {STATUS_FILTERS.map((f) => (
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

      <div className="kv-hairline-card overflow-hidden">
        {loading ? (
          <p className="p-8 text-center text-sm text-[var(--kv-muted-1)]">
            Loading orders...
          </p>
        ) : orders.length === 0 ? (
          <p className="p-8 text-center text-sm text-[var(--kv-muted-1)]">
            No online orders match this filter.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-[var(--kv-hairline)] text-left kv-mono text-[10px] text-[var(--kv-muted-2)]">
                  <th className="px-4 py-3">Order</th>
                  <th className="px-4 py-3">Customer</th>
                  <th className="px-4 py-3">Type</th>
                  <th className="px-4 py-3">Payment</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3 text-right">Total</th>
                  <th className="px-4 py-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--kv-hairline)]">
                {orders.map((order) => {
                  const action = nextAction(order);
                  return (
                    <tr key={order.id} className="hover:bg-[var(--kv-wash)]/40">
                      <td className="px-4 py-3">
                        <p className="font-mono text-xs font-semibold">
                          {order.order_number}
                        </p>
                        <p className="text-[11px] text-[var(--kv-muted-2)]">
                          {new Date(order.placed_at).toLocaleString("en-IN")}
                        </p>
                      </td>
                      <td className="px-4 py-3">{order.customer_name ?? "Customer"}</td>
                      <td className="px-4 py-3 kv-mono text-[10px] text-[var(--kv-muted-1)]">
                        {order.fulfillment_type}
                      </td>
                      <td className="px-4 py-3 kv-mono text-[10px] text-[var(--kv-muted-1)]">
                        {order.payment_method} ({order.payment_status ?? "pending"})
                      </td>
                      <td className="px-4 py-3">
                        <span className="kv-mono inline-block rounded-full border border-[var(--kv-hairline)] px-2.5 py-0.5 text-[10px]">
                          {formatOrderStatus(order.status)}
                        </span>
                        {order.refund_required && (
                          <span className="ml-1.5 kv-mono inline-block rounded-full border border-[var(--kv-cobalt)] bg-[var(--kv-wash)] px-2 py-0.5 text-[9px] text-[var(--kv-cobalt)]">
                            Refund
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-3 text-right font-semibold kv-money">
                        {formatINR(order.total_amount)}
                      </td>
                      <td className="px-4 py-3 text-right">
                        {action ? (
                          <button
                            type="button"
                            disabled={updatingId === order.id}
                            onClick={() => void advance(order, action.target)}
                            className="kv-btn-primary !px-3.5 !py-1.5 !text-[10px]"
                          >
                            {updatingId === order.id ? "..." : action.label}
                          </button>
                        ) : (
                          <span className="text-xs text-[var(--kv-muted-2)]">—</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
