import { useCallback, useEffect, useState } from "react";
import { Link, useOutletContext } from "react-router-dom";
import { ArrowRight, MapPin } from "lucide-react";

import { CountUpNumber } from "@/components/pos/CountUpNumber";
import { ProductCard } from "@/components/shop/ProductCard";
import { RevealCard } from "@/components/shop/RevealCard";
import { useLiveEventListener } from "@/hooks/useLiveEvents";
import { fetchFestivalPicks, fetchPopularThisWeek } from "@/lib/analyticsApi";
import { fetchPublicCategories, fetchPublicProducts } from "@/lib/shopApi";
import type { PublicCategory, PublicProduct, PublicShopDetail } from "@/types/shop";

export function ShopHomePage() {
  const ctx = useOutletContext<{ shop: PublicShopDetail | null } | undefined>();
  const shop = ctx?.shop ?? null;
  const basePath = "/shop";

  const [categories, setCategories] = useState<PublicCategory[]>([]);
  const [products, setProducts] = useState<PublicProduct[]>([]);
  const [popularWeek, setPopularWeek] = useState<PublicProduct[]>([]);
  const [festivalName, setFestivalName] = useState<string | null>(null);
  const [festivalPicks, setFestivalPicks] = useState<PublicProduct[]>([]);
  const [totalProducts, setTotalProducts] = useState(0);
  const [loading, setLoading] = useState(true);

  const loadHome = useCallback(async () => {
    setLoading(true);
    try {
      const [cats, prods, popWk, festPk] = await Promise.all([
        fetchPublicCategories(),
        fetchPublicProducts({ page: 1, page_size: 10, sort: "popular" }),
        fetchPopularThisWeek().catch(() => ({ enabled: false, items: [] })),
        fetchFestivalPicks().catch(() => ({ enabled: false, festival_name: null, items: [] })),
      ]);
      setCategories(cats);
      setProducts(prods.items);
      setTotalProducts(prods.total);
      setPopularWeek(popWk.enabled ? popWk.items : []);
      setFestivalName(festPk.enabled ? festPk.festival_name : null);
      setFestivalPicks(festPk.enabled ? festPk.items : []);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadHome();
  }, [loadHome]);

  useLiveEventListener(
    useCallback(() => {
      void loadHome();
    }, [loadHome])
  );

  return (
    <div className="space-y-12 sm:space-y-16">
      <section className="border-b border-[var(--kv-hairline)] pb-10 sm:pb-14 pt-4">
        <div className="max-w-3xl space-y-6">
          <p className="kv-mono inline-flex items-center gap-1.5 text-[11px] text-[var(--kv-cobalt)]">
            <MapPin className="h-3.5 w-3.5" />
            {shop ? `${shop.city}, ${shop.state}` : "Live Store Inventory"}
          </p>
          <h1 className="kv-display kv-glitch text-5xl sm:text-7xl leading-[0.9] text-[var(--kv-ink)]">
            FRESH
            <br />
            FROM OUR
            <br />
            <span className="text-[var(--kv-cobalt)]">SHELVES</span>
          </h1>
          <p className="max-w-lg text-base text-[var(--kv-muted-1)] leading-relaxed">
            {shop?.description ||
              "Order fresh essentials directly from this store's live inventory for delivery or same-day pickup."}
          </p>
          <div className="flex flex-wrap gap-3 pt-1">
            <Link to={`${basePath}/products`} className="kv-btn-primary !px-6 !py-3">
              Shop Now
              <ArrowRight className="h-4 w-4" />
            </Link>
            <Link to={`${basePath}/orders`} className="kv-btn-secondary !px-6 !py-3">
              View Orders
            </Link>
          </div>
        </div>
      </section>

      <section className="space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="kv-mono text-xs font-semibold text-[var(--kv-ink)]">
            Shop by Category
          </h2>
          <Link
            to={`${basePath}/products`}
            className="kv-mono text-[11px] text-[var(--kv-cobalt)] hover:underline"
          >
            All Products
          </Link>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link to={`${basePath}/products`} className="kv-btn-primary !px-4 !py-2 !text-[11px]">
            All
          </Link>
          {categories.map((cat) => (
            <Link
              key={cat.id}
              to={`${basePath}/products?category_id=${cat.id}`}
              className="kv-btn-secondary !px-4 !py-2 !text-[11px]"
            >
              {cat.name}
            </Link>
          ))}
        </div>
      </section>

      {festivalName && festivalPicks.length > 0 && (
        <section className="space-y-5">
          <div className="flex items-end justify-between border-b border-[var(--kv-hairline)] pb-3">
            <div>
              <p className="kv-mono text-[10px] text-[var(--kv-cobalt)]">Seasonal Picks</p>
              <h2 className="kv-display text-3xl sm:text-4xl text-[var(--kv-ink)]">
                {festivalName} Picks
              </h2>
            </div>
            <Link
              to={`${basePath}/products`}
              className="kv-mono text-[11px] text-[var(--kv-cobalt)] hover:underline"
            >
              View All
            </Link>
          </div>
          <div className="grid grid-cols-2 gap-3 sm:gap-4 md:grid-cols-3 lg:grid-cols-4">
            {festivalPicks.slice(0, 4).map((product, idx) => (
              <RevealCard key={product.id} delayMs={Math.min(idx * 45, 220)}>
                <ProductCard product={product} />
              </RevealCard>
            ))}
          </div>
        </section>
      )}

      {popularWeek.length > 0 && (
        <section className="space-y-5">
          <div className="flex items-end justify-between border-b border-[var(--kv-hairline)] pb-3">
            <h2 className="kv-display text-3xl sm:text-4xl text-[var(--kv-ink)]">
              Popular This Week
            </h2>
            <Link
              to={`${basePath}/products`}
              className="kv-mono text-[11px] text-[var(--kv-cobalt)] hover:underline"
            >
              View All
            </Link>
          </div>
          <div className="grid grid-cols-2 gap-3 sm:gap-4 md:grid-cols-3 lg:grid-cols-4">
            {popularWeek.slice(0, 4).map((product, idx) => (
              <RevealCard key={product.id} delayMs={Math.min(idx * 45, 220)}>
                <ProductCard product={product} />
              </RevealCard>
            ))}
          </div>
        </section>
      )}

      <section className="space-y-5">
        <div className="flex items-end justify-between border-b border-[var(--kv-hairline)] pb-3">
          <h2 className="kv-display text-3xl sm:text-4xl text-[var(--kv-ink)]">
            Popular Products
          </h2>
          <Link
            to={`${basePath}/products`}
            className="kv-mono text-[11px] text-[var(--kv-cobalt)] hover:underline"
          >
            View All
          </Link>
        </div>

        {loading ? (
          <div className="grid grid-cols-2 gap-3 sm:gap-4 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
            {Array.from({ length: 10 }).map((_, idx) => (
              <div
                key={idx}
                className="aspect-[3/4] border border-[var(--kv-hairline)] bg-[var(--kv-wash)]/40 animate-pulse"
              />
            ))}
          </div>
        ) : products.length === 0 ? (
          <div className="kv-hairline-card p-10 text-center text-sm text-[var(--kv-muted-1)]">
            This shop hasn&apos;t added products yet. Check back soon!
          </div>
        ) : (
          <div className="grid grid-cols-2 gap-3 sm:gap-4 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
            {products.map((product, idx) => (
              <RevealCard key={product.id} delayMs={Math.min(idx * 45, 280)}>
                <ProductCard product={product} />
              </RevealCard>
            ))}
          </div>
        )}
      </section>

      <section className="grid grid-cols-1 divide-y sm:grid-cols-3 sm:divide-y-0 sm:divide-x divide-[var(--kv-hairline)] border-y border-[var(--kv-hairline)]">
        <div className="py-7 sm:px-6 text-center space-y-1">
          <p className="kv-display text-5xl text-[var(--kv-cobalt)]">
            <CountUpNumber value={totalProducts} decimals={0} />
          </p>
          <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">Live Products</p>
        </div>
        <div className="py-7 sm:px-6 text-center space-y-1">
          <p className="kv-display text-5xl text-[var(--kv-ink)]">Same-Day</p>
          <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
            Pickup &amp; Local Delivery
          </p>
        </div>
        <div className="py-7 sm:px-6 text-center space-y-1">
          <p className="kv-display text-5xl text-[var(--kv-ink)]">
            <CountUpNumber value={100} decimals={0} />%
          </p>
          <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
            Shared Counter &amp; Web Stock
          </p>
        </div>
      </section>
    </div>
  );
}
