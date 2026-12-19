import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowRight, CheckCircle2 } from "lucide-react";

import { formatINR } from "@/lib/posApi";
import { fetchCustomerOrder, formatOrderStatus } from "@/lib/shopApi";
import type { OrderDetail } from "@/types/shop";

export function OrderSuccessPage() {
  const { id } = useParams<{ id: string }>();
  const basePath = "/shop";
  const [order, setOrder] = useState<OrderDetail | null>(null);

  useEffect(() => {
    const orderId = Number(id);
    if (!orderId) return;
    fetchCustomerOrder(orderId).then(setOrder).catch(() => setOrder(null));
  }, [id]);

  return (
    <div className="mx-auto max-w-xl py-12 text-center space-y-6">
      <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-full bg-[var(--kv-wash)] text-[var(--kv-cobalt)]">
        <CheckCircle2 className="h-8 w-8" />
      </div>
      <div className="space-y-2">
        <p className="kv-mono text-[11px] text-[var(--kv-cobalt)]">Order Placed</p>
        <h1 className="kv-display kv-glitch text-5xl text-[var(--kv-ink)]">
          Thank You
        </h1>
        {order && (
          <p className="font-mono text-sm text-[var(--kv-muted-1)]">
            {order.order_number}
          </p>
        )}
      </div>

      {order && (
        <div className="kv-hairline-card p-5 text-left space-y-3 text-sm">
          <div className="flex justify-between">
            <span className="text-[var(--kv-muted-1)]">Status</span>
            <span className="kv-mono text-xs text-[var(--kv-cobalt)]">
              {formatOrderStatus(order.status)}
            </span>
          </div>
          <div className="flex justify-between">
            <span className="text-[var(--kv-muted-1)]">Fulfillment</span>
            <span className="uppercase font-mono text-xs">{order.fulfillment_type}</span>
          </div>
          <div className="flex justify-between border-t border-[var(--kv-hairline)] pt-3">
            <span className="font-semibold">Total</span>
            <span className="kv-display text-2xl kv-money text-[var(--kv-cobalt)]">
              {formatINR(order.total_amount)}
            </span>
          </div>
        </div>
      )}

      <div className="flex flex-wrap justify-center gap-3">
        <Link to={`${basePath}/orders/${id}`} className="kv-btn-primary">
          Track Order
          <ArrowRight className="h-4 w-4" />
        </Link>
        <Link to={`${basePath}/products`} className="kv-btn-secondary">
          Continue Shopping
        </Link>
      </div>
    </div>
  );
}
