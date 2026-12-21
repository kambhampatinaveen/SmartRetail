import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight } from "lucide-react";

import { useLiveEventListener } from "@/hooks/useLiveEvents";
import { formatINR } from "@/lib/posApi";
import { fetchCustomerOrders, formatOrderStatus } from "@/lib/shopApi";
import type { OrderSummary } from "@/types/shop";

export function OrdersHistoryPage() {
  const basePath = "/shop";
  const [orders, setOrders] = useState<OrderSummary[]>([]);
  const [loading, setLoading] = useState(true);

  const loadOrders = useCallback(() => {
    fetchCustomerOrders(1, 30)
      .then((res) => setOrders(res.items))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    loadOrders();
  }, [loadOrders]);

  useLiveEventListener(
    useCallback(
      (ev) => {
        if (
          ev.type === "order_status_changed" ||
          ev.type === "return_status_changed" ||
          ev.type === "poll_refresh" ||
          ev.type === "window_focus"
        ) {
          loadOrders();
        }
      },
      [loadOrders]
    )
  );

  return (
    <div className="space-y-6">
      <div className="border-b border-[var(--kv-hairline)] pb-4">
        <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">Your Purchases</p>
        <h1 className="kv-display kv-glitch text-4xl text-[var(--kv-ink)]">Orders</h1>
      </div>

      {loading ? (
        <p className="py-12 text-center text-sm text-[var(--kv-muted-1)]">
          Loading orders...
        </p>
      ) : orders.length === 0 ? (
        <div className="kv-hairline-card p-12 text-center space-y-4">
          <p className="kv-display text-2xl text-[var(--kv-muted-2)]">No Orders Yet</p>
          <Link to="/shop/products" className="kv-btn-primary inline-flex">
            Start Shopping
          </Link>
        </div>
      ) : (
        <div className="space-y-3">
          {orders.map((order) => (
            <Link
              key={order.id}
              to={`${basePath}/orders/${order.id}`}
              className="kv-hairline-card p-4 sm:p-5 flex flex-wrap items-center justify-between gap-4 hover:border-[var(--kv-cobalt)] transition-colors block"
            >
              <div className="space-y-1">
                <p className="font-mono text-sm font-semibold">{order.order_number}</p>
                <p className="text-xs text-[var(--kv-muted-1)]">
                  {new Date(order.placed_at).toLocaleString("en-IN")} &middot;{" "}
                  {order.item_count} item(s) &middot; {order.fulfillment_type}
                </p>
              </div>
              <div className="flex items-center gap-4">
                <span className="kv-mono rounded-full border border-[var(--kv-hairline)] px-3 py-1 text-[10px]">
                  {formatOrderStatus(order.status)}
                </span>
                <span className="kv-display text-2xl kv-money text-[var(--kv-cobalt)]">
                  {formatINR(order.total_amount)}
                </span>
                <ArrowRight className="h-4 w-4 text-[var(--kv-muted-2)]" />
              </div>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
