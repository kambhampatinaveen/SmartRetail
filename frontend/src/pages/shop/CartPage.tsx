import { Link } from "react-router-dom";
import { AlertTriangle, ArrowRight, Minus, Plus, Trash2 } from "lucide-react";

import { useCart } from "@/context/CartContext";
import { resolveMediaUrl } from "@/lib/managerApi";
import { formatINR } from "@/lib/posApi";

export function CartPage() {
  const basePath = "/shop";
  const { cart, loading, updateQuantity, removeItem, clearCart } = useCart();

  if (loading && !cart) {
    return <p className="py-16 text-center text-sm text-[var(--kv-muted-1)]">Loading cart...</p>;
  }

  if (!cart || cart.items.length === 0) {
    return (
      <div className="py-20 text-center space-y-4">
        <h1 className="kv-display kv-glitch text-4xl text-[var(--kv-ink)]">
          Your Cart Is Empty
        </h1>
        <p className="text-sm text-[var(--kv-muted-1)]">
          Explore fresh products straight from our store shelves.
        </p>
        <Link to={`${basePath}/products`} className="kv-btn-primary inline-flex">
          Browse Shop
        </Link>
      </div>
    );
  }

  const hasStockIssue = cart.items.some((item) => item.exceeds_stock);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[var(--kv-hairline)] pb-4">
        <div>
          <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
            {cart.item_count} {cart.item_count === 1 ? "Item" : "Items"}
          </p>
          <h1 className="kv-display kv-glitch text-4xl text-[var(--kv-ink)]">
            Shopping Cart
          </h1>
        </div>
        <button
          type="button"
          onClick={() => void clearCart()}
          className="kv-mono text-[11px] text-[var(--kv-muted-2)] hover:text-[var(--kv-cobalt)] cursor-pointer"
        >
          Clear Cart
        </button>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12 items-start">
        <div className="lg:col-span-8 kv-hairline-card divide-y divide-[var(--kv-hairline)]">
          {cart.items.map((item) => {
            const imgUrl = resolveMediaUrl(item.image_url);
            return (
              <div
                key={item.id}
                className={`p-4 flex gap-4 ${item.exceeds_stock ? "bg-[var(--kv-wash)]" : ""}`}
              >
                <div className="h-20 w-20 shrink-0 overflow-hidden border border-[var(--kv-hairline)] bg-[var(--kv-wash)]">
                  {imgUrl && (
                    <img
                      src={imgUrl}
                      alt={item.product_name}
                      className="h-full w-full object-cover"
                    />
                  )}
                </div>

                <div className="flex-1 min-w-0 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                  <div className="min-w-0 space-y-1">
                    <Link
                      to={`${basePath}/products/${item.product_id}`}
                      className="font-semibold hover:text-[var(--kv-cobalt)] truncate block"
                    >
                      {item.product_name}
                    </Link>
                    <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
                      {item.category_name} &middot; {formatINR(item.unit_price)} / {item.unit}
                    </p>
                    {item.exceeds_stock && (
                      <p className="inline-flex items-center gap-1 text-xs font-medium text-[var(--kv-cobalt)]">
                        <AlertTriangle className="h-3.5 w-3.5" />
                        Stock changed — max {item.max_orderable} available
                      </p>
                    )}
                    {item.price_changed && (
                      <p className="text-xs text-[var(--kv-muted-1)]">
                        Price updated to latest shelf rate.
                      </p>
                    )}
                  </div>

                  <div className="flex items-center gap-4">
                    <div className="inline-flex items-center rounded-full border border-[var(--kv-hairline)]">
                      <button
                        type="button"
                        onClick={() => void updateQuantity(item.id, item.quantity - 1)}
                        className="flex h-8 w-8 items-center justify-center hover:text-[var(--kv-cobalt)] cursor-pointer"
                      >
                        <Minus className="h-3.5 w-3.5" />
                      </button>
                      <span className="w-8 text-center text-sm font-semibold kv-money">
                        {item.quantity}
                      </span>
                      <button
                        type="button"
                        onClick={() => void updateQuantity(item.id, item.quantity + 1)}
                        className="flex h-8 w-8 items-center justify-center hover:text-[var(--kv-cobalt)] cursor-pointer"
                      >
                        <Plus className="h-3.5 w-3.5" />
                      </button>
                    </div>
                    <span className="w-24 text-right font-semibold kv-money">
                      {formatINR(item.line_total)}
                    </span>
                    <button
                      type="button"
                      onClick={() => void removeItem(item.id)}
                      className="text-[var(--kv-muted-2)] hover:text-[var(--kv-ink)] cursor-pointer"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>

        <aside className="lg:col-span-4 kv-hairline-card p-5 space-y-4 lg:sticky lg:top-20">
          <h2 className="kv-mono text-xs font-semibold">Order Summary</h2>
          <div className="space-y-2 text-sm border-b border-[var(--kv-hairline)] pb-4">
            <div className="flex justify-between">
              <span className="text-[var(--kv-muted-1)]">Subtotal</span>
              <span className="kv-money">{formatINR(cart.subtotal)}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-[var(--kv-muted-1)]">Delivery Fee</span>
              <span className="kv-money">
                {Number(cart.delivery_fee) === 0 ? "FREE" : formatINR(cart.delivery_fee)}
              </span>
            </div>
            <p className="text-[11px] text-[var(--kv-muted-2)]">
              Free delivery on orders above {formatINR(cart.free_delivery_threshold)}, or
              pick up free at the store.
            </p>
          </div>
          <div className="flex items-baseline justify-between">
            <span className="kv-mono text-xs font-semibold">Total</span>
            <span className="kv-display text-4xl text-[var(--kv-cobalt)] kv-money">
              {formatINR(cart.total_amount)}
            </span>
          </div>
          {hasStockIssue ? (
            <p className="text-xs text-[var(--kv-cobalt)] font-medium">
              Please reduce quantities exceeding available stock before checkout.
            </p>
          ) : (
            <Link to={`${basePath}/checkout`} className="kv-btn-primary w-full !py-3">
              Proceed to Checkout
              <ArrowRight className="h-4 w-4" />
            </Link>
          )}
        </aside>
      </div>
    </div>
  );
}
