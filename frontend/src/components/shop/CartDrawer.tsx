import { Link } from "react-router-dom";
import { AlertTriangle, Minus, Plus, Trash2, X } from "lucide-react";

import { useCart } from "@/context/CartContext";
import { resolveMediaUrl } from "@/lib/managerApi";
import { formatINR } from "@/lib/posApi";

export function CartDrawer() {
  const { cart, drawerOpen, closeDrawer, updateQuantity, removeItem } = useCart();
  const basePath = "/shop";

  if (!drawerOpen) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <div
        className="fixed inset-0 bg-black/35 backdrop-blur-[1px]"
        onClick={closeDrawer}
      />
      <aside className="relative z-10 flex h-full w-full max-w-md flex-col bg-white border-l border-[var(--kv-hairline)] shadow-xl transition-transform duration-300">
        <div className="flex h-16 items-center justify-between border-b border-[var(--kv-hairline)] px-5">
          <h2 className="kv-display text-2xl text-[var(--kv-ink)]">
            Your Cart ({cart?.item_count ?? 0})
          </h2>
          <button
            type="button"
            onClick={closeDrawer}
            className="rounded-full p-1.5 text-[var(--kv-muted-1)] hover:bg-[var(--kv-wash)] hover:text-[var(--kv-cobalt)] cursor-pointer"
            aria-label="Close cart drawer"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          {!cart || cart.items.length === 0 ? (
            <div className="py-16 text-center space-y-3">
              <p className="kv-display text-2xl text-[var(--kv-muted-2)]">
                Empty Bag
              </p>
              <p className="text-sm text-[var(--kv-muted-1)]">
                Add fresh essentials from our shelves to get started.
              </p>
              <Link
                to={`${basePath}/products`}
                onClick={closeDrawer}
                className="kv-btn-primary inline-flex"
              >
                Browse Products
              </Link>
            </div>
          ) : (
            cart.items.map((item) => {
              const imgUrl = resolveMediaUrl(item.image_url);
              return (
                <div
                  key={item.id}
                  className={`flex gap-3 pb-4 border-b border-[var(--kv-hairline)] ${
                    item.exceeds_stock ? "bg-[var(--kv-wash)]/60 p-2" : ""
                  }`}
                >
                  <div className="h-16 w-16 shrink-0 overflow-hidden border border-[var(--kv-hairline)] bg-white p-0.5 flex items-center justify-center">
                    {imgUrl && (
                      <img
                        src={imgUrl}
                        alt={item.product_name}
                        className="h-full w-full object-contain"
                      />
                    )}
                  </div>
                  <div className="flex-1 min-w-0 space-y-1">
                    <div className="flex items-start justify-between gap-2">
                      <p className="text-sm font-semibold truncate">
                        {item.product_name}
                      </p>
                      <button
                        type="button"
                        onClick={() => void removeItem(item.id)}
                        className="text-[var(--kv-muted-2)] hover:text-[var(--kv-ink)] cursor-pointer"
                        aria-label="Remove item"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                    <p className="text-xs text-[var(--kv-muted-2)] kv-money">
                      {formatINR(item.unit_price)} / {item.unit}
                    </p>
                    {item.exceeds_stock && (
                      <p className="flex items-center gap-1 text-[11px] font-medium text-[var(--kv-cobalt)]">
                        <AlertTriangle className="h-3 w-3" />
                        Stock changed — max {item.max_orderable} available
                      </p>
                    )}
                    <div className="flex items-center justify-between pt-1">
                      <div className="inline-flex items-center rounded-full border border-[var(--kv-hairline)]">
                        <button
                          type="button"
                          onClick={() =>
                            void updateQuantity(item.id, item.quantity - 1)
                          }
                          className="flex h-6 w-6 items-center justify-center hover:text-[var(--kv-cobalt)] cursor-pointer"
                        >
                          <Minus className="h-3 w-3" />
                        </button>
                        <span className="w-7 text-center text-xs kv-money font-semibold">
                          {item.quantity}
                        </span>
                        <button
                          type="button"
                          onClick={() =>
                            void updateQuantity(item.id, item.quantity + 1)
                          }
                          className="flex h-6 w-6 items-center justify-center hover:text-[var(--kv-cobalt)] cursor-pointer"
                        >
                          <Plus className="h-3 w-3" />
                        </button>
                      </div>
                      <span className="text-sm font-semibold kv-money">
                        {formatINR(item.line_total)}
                      </span>
                    </div>
                  </div>
                </div>
              );
            })
          )}
        </div>

        {cart && cart.items.length > 0 && (
          <div className="border-t border-[var(--kv-hairline)] p-5 space-y-3 bg-white">
            <div className="space-y-1 text-sm">
              <div className="flex justify-between">
                <span className="text-[var(--kv-muted-1)]">Subtotal</span>
                <span className="kv-money">{formatINR(cart.subtotal)}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-[var(--kv-muted-1)]">Delivery Fee</span>
                <span className="kv-money">
                  {Number(cart.delivery_fee) === 0
                    ? "FREE"
                    : formatINR(cart.delivery_fee)}
                </span>
              </div>
            </div>
            <div className="flex items-baseline justify-between pt-2 border-t border-[var(--kv-hairline)]">
              <span className="kv-mono text-[11px] font-semibold">Total</span>
              <span className="kv-display text-3xl text-[var(--kv-cobalt)] kv-money">
                {formatINR(cart.total_amount)}
              </span>
            </div>
            <div className="grid grid-cols-2 gap-2.5 pt-1">
              <Link
                to={`${basePath}/cart`}
                onClick={closeDrawer}
                className="kv-btn-secondary w-full"
              >
                View Cart
              </Link>
              <Link
                to={`${basePath}/checkout`}
                onClick={closeDrawer}
                className="kv-btn-primary w-full"
              >
                Checkout
              </Link>
            </div>
          </div>
        )}
      </aside>
    </div>
  );
}
