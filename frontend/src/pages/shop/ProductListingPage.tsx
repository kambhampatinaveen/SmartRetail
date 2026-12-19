import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ChevronLeft, ChevronRight, SlidersHorizontal, X } from "lucide-react";

import { ProductCard } from "@/components/shop/ProductCard";
import { RevealCard } from "@/components/shop/RevealCard";
import { useLiveEventListener } from "@/hooks/useLiveEvents";
import { fetchPublicCategories, fetchPublicProducts } from "@/lib/shopApi";
import type { PublicCategory, PublicProduct } from "@/types/shop";

export function ProductListingPage() {
  const [searchParams, setSearchParams] = useSearchParams();

  const search = searchParams.get("search") ?? "";
  const categoryIdParam = searchParams.get("category_id") ?? "";
  const [minPrice, setMinPrice] = useState("");
  const [maxPrice, setMaxPrice] = useState("");
  const [inStockOnly, setInStockOnly] = useState(false);
  const [sort, setSort] = useState<"popular" | "price_asc" | "price_desc" | "newest">(
    "popular"
  );
  const [page, setPage] = useState(1);

  const [categories, setCategories] = useState<PublicCategory[]>([]);
  const [products, setProducts] = useState<PublicProduct[]>([]);
  const [total, setTotal] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [loading, setLoading] = useState(true);
  const [mobileFilterOpen, setMobileFilterOpen] = useState(false);

  useEffect(() => {
    void fetchPublicCategories().then(setCategories);
  }, []);

  const loadProducts = useCallback(async () => {
    setLoading(true);
    try {
      const data = await fetchPublicProducts({
        search: search.trim() || undefined,
        category_id: categoryIdParam ? Number(categoryIdParam) : undefined,
        min_price: minPrice ? Number(minPrice) : undefined,
        max_price: maxPrice ? Number(maxPrice) : undefined,
        in_stock_only: inStockOnly,
        sort,
        page,
        page_size: 12,
      });
      setProducts(data.items);
      setTotal(data.total);
      setTotalPages(data.total_pages);
    } finally {
      setLoading(false);
    }
  }, [search, categoryIdParam, minPrice, maxPrice, inStockOnly, sort, page]);

  useEffect(() => {
    void loadProducts();
  }, [loadProducts]);

  useLiveEventListener(
    useCallback(() => {
      void fetchPublicCategories().then(setCategories);
      void loadProducts();
    }, [loadProducts])
  );

  const setCategory = (value: string) => {
    const next = new URLSearchParams(searchParams);
    if (value) next.set("category_id", value);
    else next.delete("category_id");
    setSearchParams(next);
    setPage(1);
  };

  const resetFilters = () => {
    setSearchParams({});
    setMinPrice("");
    setMaxPrice("");
    setInStockOnly(false);
    setSort("popular");
    setPage(1);
  };

  const filterControls = (
    <div className="space-y-5">
      <div className="space-y-2">
        <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">Category</p>
        <div className="flex flex-col gap-1">
          <button
            type="button"
            onClick={() => setCategory("")}
            className={`text-left px-3 py-1.5 text-sm rounded-full transition-colors cursor-pointer ${
              !categoryIdParam
                ? "bg-[var(--kv-wash)] text-[var(--kv-cobalt)] font-medium"
                : "text-[var(--kv-muted-1)] hover:text-[var(--kv-ink)]"
            }`}
          >
            All Categories
          </button>
          {categories.map((cat) => (
            <button
              key={cat.id}
              type="button"
              onClick={() => setCategory(String(cat.id))}
              className={`text-left px-3 py-1.5 text-sm rounded-full transition-colors cursor-pointer flex justify-between ${
                categoryIdParam === String(cat.id)
                  ? "bg-[var(--kv-wash)] text-[var(--kv-cobalt)] font-medium"
                  : "text-[var(--kv-muted-1)] hover:text-[var(--kv-ink)]"
              }`}
            >
              <span>{cat.name}</span>
              <span className="text-xs kv-money text-[var(--kv-muted-2)]">
                {cat.product_count}
              </span>
            </button>
          ))}
        </div>
      </div>

      <div className="space-y-2 border-t border-[var(--kv-hairline)] pt-4">
        <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">Price Range (₹)</p>
        <div className="grid grid-cols-2 gap-2">
          <input
            type="number"
            min="0"
            placeholder="Min"
            value={minPrice}
            onChange={(e) => {
              setMinPrice(e.target.value);
              setPage(1);
            }}
            className="w-full border border-[var(--kv-hairline)] px-2.5 py-1.5 text-sm kv-money focus:border-[var(--kv-cobalt)] focus:outline-none"
          />
          <input
            type="number"
            min="0"
            placeholder="Max"
            value={maxPrice}
            onChange={(e) => {
              setMaxPrice(e.target.value);
              setPage(1);
            }}
            className="w-full border border-[var(--kv-hairline)] px-2.5 py-1.5 text-sm kv-money focus:border-[var(--kv-cobalt)] focus:outline-none"
          />
        </div>
      </div>

      <label className="flex items-center gap-2 text-sm border-t border-[var(--kv-hairline)] pt-4 cursor-pointer">
        <input
          type="checkbox"
          checked={inStockOnly}
          onChange={(e) => {
            setInStockOnly(e.target.checked);
            setPage(1);
          }}
          className="h-4 w-4 accent-[#2f63ff]"
        />
        <span>In stock only</span>
      </label>

      <button
        type="button"
        onClick={resetFilters}
        className="kv-btn-secondary w-full !py-2 !text-[10px]"
      >
        Reset Filters
      </button>
    </div>
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[var(--kv-hairline)] pb-4">
        <div>
          <p className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
            {total} {total === 1 ? "Product" : "Products"}
            {search ? ` matching "${search}"` : ""}
          </p>
          <h1 className="kv-display kv-glitch text-3xl sm:text-4xl text-[var(--kv-ink)]">
            Shop Catalog
          </h1>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setMobileFilterOpen(true)}
            className="lg:hidden kv-btn-secondary !px-3.5 !py-2 !text-[10px]"
          >
            <SlidersHorizontal className="h-3.5 w-3.5" />
            Filters
          </button>
          <select
            value={sort}
            onChange={(e) => {
              setSort(e.target.value as typeof sort);
              setPage(1);
            }}
            className="rounded-full border border-[var(--kv-hairline)] bg-white px-4 py-2 kv-mono text-[10px] focus:border-[var(--kv-cobalt)] focus:outline-none"
          >
            <option value="popular">Sort: Popular</option>
            <option value="price_asc">Price: Low to High</option>
            <option value="price_desc">Price: High to Low</option>
            <option value="newest">Newest</option>
          </select>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[240px_1fr] items-start">
        <aside className="hidden lg:block kv-hairline-card p-4 sticky top-20">
          {filterControls}
        </aside>

        <div className="space-y-6">
          {loading ? (
            <div className="grid grid-cols-2 gap-3 sm:gap-4 md:grid-cols-3 xl:grid-cols-4">
              {Array.from({ length: 8 }).map((_, idx) => (
                <div
                  key={idx}
                  className="aspect-[3/4] border border-[var(--kv-hairline)] bg-[var(--kv-wash)]/40 animate-pulse"
                />
              ))}
            </div>
          ) : products.length === 0 ? (
            <div className="kv-hairline-card p-12 text-center space-y-2">
              <p className="kv-display text-2xl text-[var(--kv-muted-2)]">
                No Products Found
              </p>
              <p className="text-sm text-[var(--kv-muted-1)]">
                Try clearing filters or searching another keyword.
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-3 sm:gap-4 md:grid-cols-3 xl:grid-cols-4">
              {products.map((product, idx) => (
                <RevealCard key={product.id} delayMs={Math.min(idx * 35, 240)}>
                  <ProductCard product={product} />
                </RevealCard>
              ))}
            </div>
          )}

          {totalPages > 1 && (
            <div className="flex items-center justify-between border-t border-[var(--kv-hairline)] pt-4">
              <span className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
                Page {page} of {totalPages}
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  disabled={page <= 1}
                  onClick={() => setPage((p) => p - 1)}
                  className="kv-btn-secondary !px-3.5 !py-1.5 !text-[10px]"
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                  Prev
                </button>
                <button
                  type="button"
                  disabled={page >= totalPages}
                  onClick={() => setPage((p) => p + 1)}
                  className="kv-btn-secondary !px-3.5 !py-1.5 !text-[10px]"
                >
                  Next
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Mobile bottom sheet filters */}
      {mobileFilterOpen && (
        <div className="fixed inset-0 z-50 flex flex-col justify-end lg:hidden">
          <div
            className="fixed inset-0 bg-black/40"
            onClick={() => setMobileFilterOpen(false)}
          />
          <div className="relative z-10 max-h-[85vh] overflow-y-auto bg-white border-t border-[var(--kv-hairline)] p-5 space-y-4">
            <div className="flex items-center justify-between border-b border-[var(--kv-hairline)] pb-3">
              <h2 className="kv-display text-2xl">Filters</h2>
              <button
                type="button"
                onClick={() => setMobileFilterOpen(false)}
                className="p-1"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            {filterControls}
            <button
              type="button"
              onClick={() => setMobileFilterOpen(false)}
              className="kv-btn-primary w-full"
            >
              Show {total} Results
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
