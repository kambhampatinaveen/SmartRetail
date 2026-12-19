import { useCallback, useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { ChevronLeft, ChevronRight, Package, Plus, Printer, Search } from "lucide-react";
import { toast } from "sonner";

import { BarcodeLabelsDialog, type LabelItem } from "@/components/shared/BarcodeLabelsDialog";
import { ProductCatalogTab } from "@/components/shared/ProductCatalogTab";
import { ProductFormDialog } from "@/components/shared/ProductFormDialog";
import { useLiveEventListener } from "@/hooks/useLiveEvents";
import { extractApiError } from "@/lib/api";
import { fetchCategories, fetchProduct, fetchProducts, formatCurrency } from "@/lib/managerApi";
import type { CatalogProductItem, Category, ProductTableItem } from "@/types/manager";

type EmployeeProductsTab = "active" | "catalog";

export function EmployeeProductsPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const initialTab: EmployeeProductsTab =
    searchParams.get("tab") === "catalog" ? "catalog" : "active";

  const [tab, setTab] = useState<EmployeeProductsTab>(initialTab);
  const [products, setProducts] = useState<ProductTableItem[]>([]);
  const [activeCount, setActiveCount] = useState(0);
  const [catalogCount, setCatalogCount] = useState(0);
  const [categories, setCategories] = useState<Category[]>([]);
  const [search, setSearch] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [addOpen, setAddOpen] = useState(false);
  const [prefillCatalog, setPrefillCatalog] = useState<CatalogProductItem | null>(null);
  const [labelDialogOpen, setLabelDialogOpen] = useState(false);
  const [labelItems, setLabelItems] = useState<LabelItem[]>([]);

  const loadCategories = useCallback(async () => {
    try {
      setCategories(await fetchCategories());
    } catch {
      // ignore
    }
  }, []);

  const loadProducts = useCallback(async () => {
    setLoading(true);
    try {
      const data = await fetchProducts({
        search: search.trim() || undefined,
        category_id: categoryFilter ? Number(categoryFilter) : undefined,
        status: "active",
        page,
        page_size: 10,
      });
      setProducts(data.items);
      setTotal(data.total);
      setActiveCount(data.active_count);
      if (typeof data.catalog_count === "number") setCatalogCount(data.catalog_count);
      setTotalPages(data.total_pages);
    } catch (err) {
      toast.error(extractApiError(err, "Failed to load products."));
    } finally {
      setLoading(false);
    }
  }, [search, categoryFilter, page]);

  useEffect(() => {
    void loadCategories();
  }, [loadCategories]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void loadProducts();
    }, 150);
    return () => window.clearTimeout(timer);
  }, [loadProducts]);

  useLiveEventListener(
    useCallback(() => {
      void loadProducts();
    }, [loadProducts])
  );

  const switchTab = (next: EmployeeProductsTab) => {
    setTab(next);
    const params = new URLSearchParams(searchParams);
    if (next === "catalog") params.set("tab", "catalog");
    else params.delete("tab");
    setSearchParams(params, { replace: true });
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--kv-hairline)] pb-5">
        <div className="space-y-1">
          <p className="kv-mono text-[11px] text-[var(--kv-muted-2)]">
            Active Store & Reference Catalog
          </p>
          <h1 className="kv-display kv-glitch text-4xl text-[var(--kv-ink)]">Products</h1>
        </div>
        <button
          type="button"
          onClick={() => {
            setPrefillCatalog(null);
            setAddOpen(true);
          }}
          className="kv-btn-primary"
        >
          <Plus className="h-4 w-4" />
          Add Product
        </button>
      </div>

      {/* Tabs: ACTIVE and PRODUCT CATALOG (no Past Products tab for employees) */}
      <div className="flex flex-wrap items-center gap-2 border-b border-[var(--kv-hairline)] pb-3">
        <button
          type="button"
          onClick={() => switchTab("active")}
          className={`kv-btn-secondary !px-4 !py-1.5 !text-[10px] ${
            tab === "active" ? "kv-btn-pill-active" : ""
          }`}
        >
          ACTIVE ({activeCount})
        </button>
        <button
          type="button"
          onClick={() => switchTab("catalog")}
          className={`kv-btn-secondary !px-4 !py-1.5 !text-[10px] ${
            tab === "catalog" ? "kv-btn-pill-active" : ""
          }`}
        >
          PRODUCT CATALOG ({catalogCount})
        </button>
      </div>

      {tab === "catalog" ? (
        <ProductCatalogTab
          mode="employee"
          categories={categories}
          onAddToShop={(entry) => {
            setPrefillCatalog(entry);
            setAddOpen(true);
          }}
          onViewShopProduct={() => {
            navigate("/employee/inventory");
          }}
          onCountChange={setCatalogCount}
        />
      ) : (
        <>
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
            <div className="relative flex-1 max-w-md">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--kv-muted-2)]" />
              <input
                type="text"
                placeholder="Search by product name or barcode..."
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setPage(1);
                }}
                className="w-full rounded-full border border-[var(--kv-hairline)] bg-white pl-9 pr-4 py-2 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
              />
            </div>
            <select
              value={categoryFilter}
              onChange={(e) => {
                setCategoryFilter(e.target.value);
                setPage(1);
              }}
              className="rounded-full border border-[var(--kv-hairline)] bg-white px-4 py-2 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
            >
              <option value="">All Categories</option>
              {categories.map((cat) => (
                <option key={cat.id} value={cat.id}>
                  {cat.name}
                </option>
              ))}
            </select>
          </div>

          <div className="kv-hairline-card overflow-hidden">
            {loading ? (
              <p className="p-10 text-center text-sm text-[var(--kv-muted-1)]">
                Loading products...
              </p>
            ) : products.length === 0 ? (
              <div className="flex flex-col items-center justify-center p-12 text-center">
                <Package className="mb-3 h-10 w-10 text-[var(--kv-muted-2)]" />
                <p className="font-semibold">No active products found</p>
                <p className="text-sm text-[var(--kv-muted-1)]">
                  Add a product or browse Product Catalog to stock items quickly.
                </p>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-[var(--kv-hairline)] text-left kv-mono text-[10px] text-[var(--kv-muted-2)]">
                      <th className="px-5 py-3">Product Name</th>
                      <th className="px-5 py-3">Category</th>
                      <th className="px-5 py-3 text-right">Price</th>
                      <th className="px-5 py-3 text-right w-24">Label</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--kv-hairline)]">
                    {products.map((product) => (
                      <tr
                        key={product.id}
                        className="hover:bg-[var(--kv-wash)]/40 transition-colors"
                      >
                        <td className="px-5 py-3.5 font-medium">{product.name}</td>
                        <td className="px-5 py-3.5 text-[var(--kv-muted-1)]">
                          {product.category_name}
                        </td>
                        <td className="px-5 py-3.5 text-right font-semibold kv-money">
                          {formatCurrency(product.price)}
                        </td>
                        <td className="px-5 py-3.5 text-right">
                          <button
                            type="button"
                            onClick={async () => {
                              try {
                                const full = await fetchProduct(product.id);
                                if (!full.barcode) {
                                  toast.error("This product has no barcode to print.");
                                  return;
                                }
                                setLabelItems([
                                  {
                                    id: `emp-prod-${full.id}`,
                                    name: full.name,
                                    price: full.price,
                                    barcode: full.barcode,
                                  },
                                ]);
                                setLabelDialogOpen(true);
                              } catch (err) {
                                toast.error(extractApiError(err, "Could not load barcode."));
                              }
                            }}
                            className="inline-flex items-center gap-1 rounded-full border border-[var(--kv-hairline)] px-2.5 py-1 text-[10px] kv-mono hover:border-[var(--kv-cobalt)] hover:text-[var(--kv-cobalt)] cursor-pointer"
                            title="Print Code 128 label"
                          >
                            <Printer className="h-3 w-3" />
                            Print
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {totalPages > 1 && (
            <div className="flex items-center justify-between text-sm text-[var(--kv-muted-1)]">
              <span className="kv-mono text-[10px]">
                Page {page} of {totalPages} ({total} products)
              </span>
              <div className="flex items-center gap-2">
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
        </>
      )}

      <ProductFormDialog
        open={addOpen}
        onOpenChange={setAddOpen}
        categories={categories}
        prefillCatalog={prefillCatalog}
        role="employee"
        onSaved={async () => {
          setPrefillCatalog(null);
          await loadProducts();
        }}
      />
      <BarcodeLabelsDialog
        open={labelDialogOpen}
        onOpenChange={setLabelDialogOpen}
        items={labelItems}
      />
    </div>
  );
}
