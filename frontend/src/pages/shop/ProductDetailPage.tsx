import { useCallback, useEffect, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, Bell, ChevronLeft, ChevronRight, Minus, Package, Plus, ShoppingBag } from "lucide-react";
import { toast } from "sonner";

import { ProductCard } from "@/components/shop/ProductCard";
import { useAuth } from "@/context/AuthContext";
import { useCart } from "@/context/CartContext";
import { useLiveEventListener } from "@/hooks/useLiveEvents";
import { extractApiError } from "@/lib/api";
import { resolveMediaUrl } from "@/lib/managerApi";
import { formatINR } from "@/lib/posApi";
import {
  fetchNotifyMeStatus,
  fetchPublicProduct,
  requestNotifyMe,
  stockBadgeMeta,
} from "@/lib/shopApi";
import type { PublicProductDetail } from "@/types/shop";

export function ProductDetailPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const location = useLocation();
  const { user, isAuthenticated } = useAuth();
  const { addItem, openDrawer } = useCart();
  const basePath = "/shop";
  const isStaff = isAuthenticated && user && (user.role === "manager" || user.role === "employee");

  const [product, setProduct] = useState<PublicProductDetail | null>(null);
  const [selectedIdx, setSelectedIdx] = useState(0);
  const [qty, setQty] = useState(1);
  const [loading, setLoading] = useState(true);
  const [adding, setAdding] = useState(false);
  const [notifyRequested, setNotifyRequested] = useState(false);
  const [notifying, setNotifying] = useState(false);

  const loadDetail = useCallback(() => {
    const productId = Number(id);
    if (!productId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    fetchPublicProduct(productId)
      .then(setProduct)
      .catch(() => setProduct(null))
      .finally(() => setLoading(false));
  }, [id]);

  useEffect(() => {
    setQty(1);
    setSelectedIdx(0);
    setNotifyRequested(false);
    loadDetail();
  }, [loadDetail]);

  useEffect(() => {
    const productId = Number(id);
    if (!productId || !isAuthenticated || user?.role !== "customer") return;
    if (product?.stock_status !== "out_of_stock") return;
    fetchNotifyMeStatus(productId)
      .then(setNotifyRequested)
      .catch(() => {});
  }, [id, isAuthenticated, user?.role, product?.stock_status]);

  useLiveEventListener(
    useCallback(() => {
      loadDetail();
    }, [loadDetail])
  );

  if (loading) {
    return <p className="py-16 text-center text-sm text-[var(--kv-muted-1)]">Loading product...</p>;
  }

  if (!product) {
    return (
      <div className="py-16 text-center space-y-4">
        <p className="kv-display text-3xl text-[var(--kv-muted-2)]">Product Not Found</p>
        <Link to={`${basePath}/products`} className="kv-btn-primary inline-flex">
          Back to Shop
        </Link>
      </div>
    );
  }

  const badge = stockBadgeMeta(product.stock_status);
  const gallery =
    product.images && product.images.length > 0
      ? product.images.map((i) => i.image_url)
      : product.image_url
        ? [product.image_url]
        : [];
  const activeUrl = gallery[selectedIdx] ? resolveMediaUrl(gallery[selectedIdx]) : null;
  const outOfStock = product.stock_status === "out_of_stock";

  const handleAdd = async () => {
    if (!isAuthenticated || user?.role !== "customer") {
      navigate(`/login?next=${encodeURIComponent(location.pathname)}`);
      return;
    }
    setAdding(true);
    const ok = await addItem(product.id, qty);
    setAdding(false);
    if (ok) openDrawer();
  };

  const handleNotifyMe = async () => {
    if (!isAuthenticated || user?.role !== "customer") {
      navigate(`/login?next=${encodeURIComponent(location.pathname)}`);
      return;
    }
    setNotifying(true);
    try {
      const res = await requestNotifyMe(product.id);
      setNotifyRequested(res.notify_requested);
      toast.success(res.message || "We'll notify you when this product is back.");
    } catch (err) {
      toast.error(extractApiError(err, "Could not save notification request."));
    } finally {
      setNotifying(false);
    }
  };

  return (
    <div className="space-y-12">
      <Link
        to={`${basePath}/products`}
        className="inline-flex items-center gap-1.5 kv-mono text-[11px] text-[var(--kv-muted-1)] hover:text-[var(--kv-cobalt)]"
      >
        <ArrowLeft className="h-3.5 w-3.5" />
        Back to Catalog
      </Link>

      <div className="grid grid-cols-1 gap-6 lg:gap-10 md:grid-cols-[minmax(0,420px)_1fr] items-start">
        <div className="w-full md:max-w-[420px] space-y-3 mx-auto md:mx-0">
          <div className="relative aspect-square w-full overflow-hidden border border-[var(--kv-hairline)] bg-white flex items-center justify-center">
            {activeUrl ? (
              <img
                src={activeUrl}
                alt={product.name}
                decoding="async"
                className="h-full w-full object-contain"
              />
            ) : (
              <div className="flex h-full flex-col items-center justify-center gap-3 text-[var(--kv-muted-2)]">
                <Package className="h-14 w-14 opacity-40" />
                <span className="kv-mono text-xs">{product.category_name}</span>
              </div>
            )}

            {gallery.length > 1 && (
              <>
                <button
                  type="button"
                  aria-label="Previous image"
                  onClick={() => setSelectedIdx((i) => (i - 1 + gallery.length) % gallery.length)}
                  className="absolute left-2 top-1/2 -translate-y-1/2 flex h-9 w-9 items-center justify-center rounded-full border border-[var(--kv-hairline)] bg-white/90 text-[var(--kv-ink)] shadow-sm hover:border-[var(--kv-cobalt)] hover:text-[var(--kv-cobalt)] transition-colors cursor-pointer"
                >
                  <ChevronLeft className="h-4 w-4" />
                </button>
                <button
                  type="button"
                  aria-label="Next image"
                  onClick={() => setSelectedIdx((i) => (i + 1) % gallery.length)}
                  className="absolute right-2 top-1/2 -translate-y-1/2 flex h-9 w-9 items-center justify-center rounded-full border border-[var(--kv-hairline)] bg-white/90 text-[var(--kv-ink)] shadow-sm hover:border-[var(--kv-cobalt)] hover:text-[var(--kv-cobalt)] transition-colors cursor-pointer"
                >
                  <ChevronRight className="h-4 w-4" />
                </button>
                <div
                  className="absolute bottom-2.5 left-1/2 -translate-x-1/2 flex items-center gap-1.5 rounded-full bg-white/90 border border-[var(--kv-hairline)] px-2.5 py-1 shadow-xs"
                  aria-label="Image indicators"
                >
                  {gallery.map((_, idx) => (
                    <button
                      key={`dot-${idx}`}
                      type="button"
                      aria-label={`Go to image ${idx + 1}`}
                      onClick={() => setSelectedIdx(idx)}
                      className={`h-2 w-2 rounded-full transition-colors cursor-pointer ${
                        idx === selectedIdx
                          ? "bg-[var(--kv-cobalt)]"
                          : "bg-[var(--kv-hairline)] hover:bg-[var(--kv-muted-2)]"
                      }`}
                    />
                  ))}
                </div>
              </>
            )}
          </div>
          {gallery.length > 1 && (
            <div className="flex items-center gap-2.5">
              {gallery.map((url, idx) => {
                const thumb = resolveMediaUrl(url);
                const active = idx === selectedIdx;
                return (
                  <button
                    key={`${url}-${idx}`}
                    type="button"
                    onClick={() => setSelectedIdx(idx)}
                    aria-label={`View image ${idx + 1}`}
                    className={`h-16 w-16 overflow-hidden border transition-colors cursor-pointer bg-white p-0.5 ${
                      active
                        ? "border-[var(--kv-cobalt)] ring-2 ring-[var(--kv-cobalt)]/25"
                        : "border-[var(--kv-hairline)] opacity-75 hover:opacity-100"
                    }`}
                  >
                    {thumb && (
                      <img
                        src={thumb}
                        alt={`${product.name} thumbnail ${idx + 1}`}
                        className="h-full w-full object-contain"
                      />
                    )}
                  </button>
                );
              })}
            </div>
          )}
        </div>

        <div className="space-y-4 md:pt-1">
          <div className="flex items-center gap-3">
            <span className="kv-mono text-[11px] text-[var(--kv-muted-2)]">
              {product.category_name}
            </span>
            <span
              className={`kv-mono rounded-full border px-2.5 py-0.5 text-[10px] ${badge.className}`}
            >
              {badge.label}
            </span>
          </div>

          <h1 className="kv-display kv-glitch text-4xl sm:text-5xl text-[var(--kv-ink)]">
            {product.name}
          </h1>

          <div className="flex items-baseline gap-3">
            <span className="kv-display kv-money text-5xl text-[var(--kv-cobalt)]">
              {formatINR(product.price)}
            </span>
            <span className="kv-mono text-xs text-[var(--kv-muted-2)]">
              / {product.unit}
            </span>
          </div>

          {product.description && (
            <p className="text-sm text-[var(--kv-muted-1)] leading-relaxed">
              {product.description}
            </p>
          )}

          {!isStaff && (
            <div className="flex flex-wrap items-center gap-3 pt-4 border-t border-[var(--kv-hairline)]">
              <div className="inline-flex items-center rounded-full border border-[var(--kv-hairline)]">
                <button
                  type="button"
                  disabled={outOfStock || qty <= 1}
                  onClick={() => setQty((q) => Math.max(1, q - 1))}
                  className="flex h-10 w-10 items-center justify-center hover:text-[var(--kv-cobalt)] disabled:opacity-40 cursor-pointer"
                >
                  <Minus className="h-4 w-4" />
                </button>
                <span className="w-10 text-center font-semibold kv-money">{qty}</span>
                <button
                  type="button"
                  disabled={outOfStock}
                  onClick={() => setQty((q) => q + 1)}
                  className="flex h-10 w-10 items-center justify-center hover:text-[var(--kv-cobalt)] disabled:opacity-40 cursor-pointer"
                >
                  <Plus className="h-4 w-4" />
                </button>
              </div>

              <button
                type="button"
                disabled={outOfStock || adding}
                onClick={() => void handleAdd()}
                className="kv-btn-primary !px-8 !py-3 flex-1 sm:flex-none disabled:opacity-50"
              >
                <ShoppingBag className="h-4 w-4" />
                {outOfStock ? "Product unavailable" : adding ? "Adding..." : "Add to Cart"}
              </button>

              {outOfStock && (
                <button
                  type="button"
                  disabled={notifyRequested || notifying}
                  onClick={() => void handleNotifyMe()}
                  className="kv-btn-secondary !px-6 !py-3 inline-flex items-center gap-2"
                >
                  <Bell className="h-4 w-4" />
                  {notifyRequested
                    ? "We'll notify you"
                    : notifying
                      ? "Saving..."
                      : "Notify me"}
                </button>
              )}
            </div>
          )}
        </div>
      </div>

      {product.related_products.length > 0 && (
        <section className="space-y-5 border-t border-[var(--kv-hairline)] pt-10">
          <h2 className="kv-display text-3xl text-[var(--kv-ink)]">
            You May Also Like
          </h2>
          <div className="grid grid-cols-2 gap-3 sm:gap-4 md:grid-cols-4">
            {product.related_products.map((rel) => (
              <ProductCard key={rel.id} product={rel} />
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
