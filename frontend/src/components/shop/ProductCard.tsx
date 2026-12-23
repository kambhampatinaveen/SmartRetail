import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { Bell, Minus, Package, Plus } from "lucide-react";
import { toast } from "sonner";

import { useAuth } from "@/context/AuthContext";
import { useCart } from "@/context/CartContext";
import { extractApiError } from "@/lib/api";
import { resolveMediaUrl } from "@/lib/managerApi";
import { formatINR } from "@/lib/posApi";
import { requestNotifyMe, stockBadgeMeta } from "@/lib/shopApi";
import type { PublicProduct } from "@/types/shop";

interface ProductCardProps {
  product: PublicProduct;
}

export function ProductCard({ product }: ProductCardProps) {
  const { user, isAuthenticated } = useAuth();
  const { cart, addItem, updateQuantity } = useCart();
  const navigate = useNavigate();
  const location = useLocation();

  const isStaff = isAuthenticated && user && (user.role === "manager" || user.role === "employee");
  const basePath = "/shop";
  const imgUrl = resolveMediaUrl(product.image_url);
  const badge = stockBadgeMeta(product.stock_status);
  const cartLine = cart?.items.find((i) => i.product_id === product.id);
  const outOfStock = product.stock_status === "out_of_stock";
  const [notified, setNotified] = useState(false);
  const [notifying, setNotifying] = useState(false);

  useEffect(() => {
    setNotified(false);
  }, [product.id, product.stock_status]);

  const handleNotifyMe = async () => {
    if (!isAuthenticated || user?.role !== "customer") {
      const next = encodeURIComponent(location.pathname + location.search);
      navigate(`/login?next=${next}`);
      return;
    }
    setNotifying(true);
    try {
      const res = await requestNotifyMe(product.id);
      setNotified(res.notify_requested);
      toast.success(res.message || "We'll notify you when this product is back.");
    } catch (err) {
      toast.error(extractApiError(err, "Could not save notification request."));
    } finally {
      setNotifying(false);
    }
  };

  const handleAdd = async () => {
    if (!isAuthenticated || user?.role !== "customer") {
      const next = encodeURIComponent(location.pathname + location.search);
      navigate(`/login?next=${next}`);
      return;
    }
    await addItem(product.id, 1);
  };

  return (
    <article className="group kv-hairline-card flex h-full flex-col overflow-hidden transition-colors hover:border-[var(--kv-cobalt)]">
      <Link
        to={`${basePath}/products/${product.id}`}
        className="relative aspect-square w-full overflow-hidden bg-white border-b border-[var(--kv-hairline)] p-2 flex items-center justify-center"
      >
        {imgUrl ? (
          <img
            src={imgUrl}
            alt={product.name}
            loading="lazy"
            decoding="async"
            className="h-full w-full object-contain transition-transform duration-300 group-hover:scale-[1.03]"
          />
        ) : (
          <div className="flex h-full flex-col items-center justify-center gap-2 text-[var(--kv-muted-2)]">
            <Package className="h-9 w-9 opacity-45" />
            <span className="kv-mono text-[10px]">{product.category_name}</span>
          </div>
        )}
        <span
          className={`kv-mono absolute left-2.5 top-2.5 rounded-full border px-2.5 py-0.5 text-[9px] ${badge.className}`}
        >
          {badge.label}
        </span>
      </Link>

      <div className="flex flex-1 flex-col gap-2 p-3.5">
        <p className="kv-mono text-[9px] text-[var(--kv-muted-2)] truncate">
          {product.category_name}
        </p>
        <Link
          to={`${basePath}/products/${product.id}`}
          className="text-sm font-semibold leading-snug text-[var(--kv-ink)] hover:text-[var(--kv-cobalt)] transition-colors line-clamp-2"
        >
          {product.name}
        </Link>
        <p className="text-[11px] text-[var(--kv-muted-2)]">{product.unit}</p>

        <div className="mt-auto pt-2 flex items-center justify-between gap-2">
          <span className="kv-display kv-money text-2xl text-[var(--kv-ink)]">
            {formatINR(product.price)}
          </span>

          {!isStaff &&
            (cartLine ? (
              <div className="inline-flex items-center rounded-full border border-[var(--kv-cobalt)] bg-[var(--kv-wash)]">
                <button
                  type="button"
                  aria-label="Decrease quantity"
                  onClick={() => void updateQuantity(cartLine.id, cartLine.quantity - 1)}
                  className="flex h-7 w-7 items-center justify-center text-[var(--kv-cobalt)] hover:bg-[var(--kv-cobalt)] hover:text-white rounded-l-full transition-colors cursor-pointer"
                >
                  <Minus className="h-3 w-3" />
                </button>
                <span className="w-6 text-center text-xs font-semibold kv-money text-[var(--kv-ink)]">
                  {cartLine.quantity}
                </span>
                <button
                  type="button"
                  aria-label="Increase quantity"
                  onClick={() => void updateQuantity(cartLine.id, cartLine.quantity + 1)}
                  className="flex h-7 w-7 items-center justify-center text-[var(--kv-cobalt)] hover:bg-[var(--kv-cobalt)] hover:text-white rounded-r-full transition-colors cursor-pointer"
                >
                  <Plus className="h-3 w-3" />
                </button>
              </div>
            ) : outOfStock ? (
              <button
                type="button"
                disabled={notified || notifying}
                onClick={() => void handleNotifyMe()}
                className="kv-btn-secondary !px-2.5 !py-1.5 !text-[10px] inline-flex items-center gap-1"
              >
                <Bell className="h-3 w-3" />
                {notified ? "We'll notify you" : notifying ? "Saving..." : "Notify me"}
              </button>
            ) : (
              <button
                type="button"
                onClick={() => void handleAdd()}
                className="kv-btn-secondary !px-3 !py-1.5 !text-[10px]"
              >
                Add
              </button>
            ))}
        </div>
      </div>
    </article>
  );
}
