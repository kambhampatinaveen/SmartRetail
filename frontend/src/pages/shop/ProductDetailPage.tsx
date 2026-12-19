import { useCallback, useEffect, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, Minus, Plus, ShoppingBag } from "lucide-react";

import { ProductCard } from "@/components/shop/ProductCard";
import { useAuth } from "@/context/AuthContext";
import { useCart } from "@/context/CartContext";
import { useLiveEventListener } from "@/hooks/useLiveEvents";
import { resolveMediaUrl } from "@/lib/managerApi";
import { formatINR } from "@/lib/posApi";
import { fetchPublicProduct, stockBadgeMeta } from "@/lib/shopApi";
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
  const [qty, setQty] = useState(1);
  const [loading, setLoading] = useState(true);
  const [adding, setAdding] = useState(false);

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
    loadDetail();
  }, [loadDetail]);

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
  const imgUrl = resolveMediaUrl(product.image_url);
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

  return (
    <div className="space-y-12">
      <Link
        to={`${basePath}/products`}
        className="inline-flex items-center gap-1.5 kv-mono text-[11px] text-[var(--kv-muted-1)] hover:text-[var(--kv-cobalt)]"
      >
        <ArrowLeft className="h-3.5 w-3.5" />
        Back to Catalog
      </Link>

      <div className="grid grid-cols-1 gap-8 md:grid-cols-2 items-start">
        <div className="aspect-square w-full overflow-hidden border border-[var(--kv-hairline)] bg-[var(--kv-wash)]">
          {imgUrl ? (
            <img
              src={imgUrl}
              alt={product.name}
              className="h-full w-full object-cover"
            />
          ) : (
            <div className="flex h-full items-center justify-center kv-mono text-sm text-[var(--kv-muted-2)]">
              {product.category_name}
            </div>
          )}
        </div>

        <div className="space-y-5 md:pt-4">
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
                className="kv-btn-primary !px-8 !py-3 flex-1 sm:flex-none"
              >
                <ShoppingBag className="h-4 w-4" />
                {outOfStock ? "Out of Stock" : adding ? "Adding..." : "Add to Cart"}
              </button>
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
