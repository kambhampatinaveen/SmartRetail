import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  Archive,
  ChevronLeft,
  ChevronRight,
  Package,
  Pencil,
  Plus,
  Printer,
  RotateCcw,
  Search,
} from "lucide-react";
import { toast } from "sonner";

import { BarcodeLabelsDialog, type LabelItem } from "@/components/shared/BarcodeLabelsDialog";
import { ProductCatalogTab } from "@/components/shared/ProductCatalogTab";
import { ProductFormDialog } from "@/components/shared/ProductFormDialog";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useLiveEventListener } from "@/hooks/useLiveEvents";
import { extractApiError } from "@/lib/api";
import {
  addStock,
  fetchCategories,
  fetchProduct,
  fetchProducts,
  formatCurrency,
  moveProductToPast,
} from "@/lib/managerApi";
import type {
  CatalogProductItem,
  Category,
  Product,
  ProductTableItem,
} from "@/types/manager";

type ManagerProductsTab = "active" | "past" | "catalog";

export function ProductsPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const rawTab = searchParams.get("tab");
  const initialTab: ManagerProductsTab =
    rawTab === "past" ? "past" : rawTab === "catalog" ? "catalog" : "active";

  const [tab, setTab] = useState<ManagerProductsTab>(initialTab);
  const [products, setProducts] = useState<ProductTableItem[]>([]);
  const [activeCount, setActiveCount] = useState(0);
  const [pastCount, setPastCount] = useState(0);
  const [catalogCount, setCatalogCount] = useState(0);
  const [categories, setCategories] = useState<Category[]>([]);
  const [search, setSearch] = useState("");
  const [categoryFilter, setCategoryFilter] = useState<string>("");
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Shared Add / Edit dialog
  const [dialogOpen, setDialogOpen] = useState(false);
  const [editing, setEditing] = useState<Product | null>(null);
  const [prefillCatalog, setPrefillCatalog] = useState<CatalogProductItem | null>(null);

  // Move to past confirmation dialog
  const [pastTarget, setPastTarget] = useState<ProductTableItem | null>(null);
  const [movingPast, setMovingPast] = useState(false);

  // Restock past product dialog
  const [restockTarget, setRestockTarget] = useState<Product | null>(null);
  const [restockQty, setRestockQty] = useState("");
  const [restockMinLimit, setRestockMinLimit] = useState("");
  const [restockReason, setRestockReason] = useState("Restocked from Past Products");
  const [restocking, setRestocking] = useState(false);

  // Label printing
  const [labelDialogOpen, setLabelDialogOpen] = useState(false);
  const [labelItems, setLabelItems] = useState<LabelItem[]>([]);

  const loadCategories = useCallback(async () => {
    try {
      setCategories(await fetchCategories());
    } catch (err) {
      toast.error(extractApiError(err, "Failed to load categories."));
    }
  }, []);

  const loadProducts = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchProducts({
        search: search.trim() || undefined,
        category_id: categoryFilter ? Number(categoryFilter) : undefined,
        status: tab === "past" ? "past" : "active",
        page,
        page_size: 10,
      });
      setProducts(data.items);
      setTotal(data.total);
      setActiveCount(data.active_count);
      setPastCount(data.past_count);
      if (typeof data.catalog_count === "number") setCatalogCount(data.catalog_count);
      setTotalPages(data.total_pages);
    } catch (err) {
      const msg = extractApiError(err, "Failed to load products.");
      setError(msg);
      toast.error(msg);
    } finally {
      setLoading(false);
    }
  }, [search, categoryFilter, tab, page]);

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

  const switchTab = (next: ManagerProductsTab) => {
    setTab(next);
    setPage(1);
    const params = new URLSearchParams(searchParams);
    if (next === "active") params.delete("tab");
    else params.set("tab", next);
    setSearchParams(params, { replace: true });
  };

  const openAddDialog = () => {
    setEditing(null);
    setPrefillCatalog(null);
    setDialogOpen(true);
  };

  const openAddFromCatalog = (entry: CatalogProductItem) => {
    setEditing(null);
    setPrefillCatalog(entry);
    setDialogOpen(true);
  };

  const openEditDialog = async (item: ProductTableItem) => {
    try {
      setPrefillCatalog(null);
      setEditing(await fetchProduct(item.id));
      setDialogOpen(true);
    } catch (err) {
      toast.error(extractApiError(err, "Could not load product details."));
    }
  };

  const openEditById = async (productId: number) => {
    try {
      setPrefillCatalog(null);
      setEditing(await fetchProduct(productId));
      setDialogOpen(true);
    } catch (err) {
      toast.error(extractApiError(err, "Could not load product details."));
    }
  };

  const openRestockById = async (productId: number) => {
    try {
      const full = await fetchProduct(productId);
      setRestockTarget(full);
      setRestockQty("");
      setRestockMinLimit(String(full.min_stock));
      setRestockReason("Restocked from Past Products");
    } catch (err) {
      toast.error(extractApiError(err, "Could not load product details."));
    }
  };

  const openRestockDialog = async (item: ProductTableItem) => {
    try {
      const full = await fetchProduct(item.id);
      setRestockTarget(full);
      setRestockQty("");
      setRestockMinLimit(String(full.min_stock));
      setRestockReason("Restocked from Past Products");
    } catch (err) {
      toast.error(extractApiError(err, "Could not load product details."));
    }
  };

  const handleConfirmMoveToPast = async () => {
    if (!pastTarget) return;
    setMovingPast(true);
    try {
      await moveProductToPast(pastTarget.id);
      toast.success(`Moved '${pastTarget.name}' to Past Products.`);
      setPastTarget(null);
      await loadProducts();
    } catch (err) {
      toast.error(extractApiError(err, "Failed to move product to past products."));
    } finally {
      setMovingPast(false);
    }
  };

  const handleRestockPastProduct = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!restockTarget) return;

    const qty = Number(restockQty);
    if (!Number.isInteger(qty) || qty <= 0) {
      toast.error("Restock quantity must be a positive whole number.");
      return;
    }
    const minLimit = Number(restockMinLimit);
    if (restockMinLimit.trim() === "" || !Number.isInteger(minLimit) || minLimit < 0) {
      toast.error("Minimum stock limit must be 0 or more.");
      return;
    }

    setRestocking(true);
    try {
      await addStock(restockTarget.id, {
        quantity: qty,
        min_stock: minLimit,
        reason: restockReason.trim() || "Restocked from Past Products",
      });
      toast.success(`'${restockTarget.name}' is back in Inventory with ${qty} stock.`);
      setRestockTarget(null);
      await loadProducts();
    } catch (err) {
      toast.error(extractApiError(err, "Failed to restock product."));
    } finally {
      setRestocking(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Products</h1>
          <p className="text-sm text-muted-foreground">
            Manage active catalog items and restock past products.
          </p>
        </div>
        <Button onClick={openAddDialog}>
          <Plus className="h-4 w-4" />
          Add Product
        </Button>
      </div>

      {/* Tabs: ACTIVE / PAST PRODUCTS / PRODUCT CATALOG */}
      <div className="flex flex-wrap items-center gap-2 border-b pb-3">
        <Button
          variant={tab === "active" ? "default" : "outline"}
          size="sm"
          onClick={() => switchTab("active")}
        >
          ACTIVE ({activeCount})
        </Button>
        <Button
          variant={tab === "past" ? "default" : "outline"}
          size="sm"
          onClick={() => switchTab("past")}
        >
          PAST PRODUCTS ({pastCount})
        </Button>
        <Button
          variant={tab === "catalog" ? "default" : "outline"}
          size="sm"
          onClick={() => switchTab("catalog")}
        >
          PRODUCT CATALOG ({catalogCount})
        </Button>
      </div>

      {tab === "catalog" ? (
        <ProductCatalogTab
          mode="manager"
          categories={categories}
          onAddToShop={openAddFromCatalog}
          onViewShopProduct={(shopProductId, status) => {
            if (status === "past") void openRestockById(shopProductId);
            else void openEditById(shopProductId);
          }}
          onCountChange={setCatalogCount}
        />
      ) : (
        <>
          {/* Search & Category filter */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        <div className="relative flex-1 max-w-md">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            placeholder="Search by product name or barcode..."
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            className="pl-9"
          />
        </div>
        <select
          value={categoryFilter}
          onChange={(e) => {
            setCategoryFilter(e.target.value);
            setPage(1);
          }}
          className="h-9 rounded-md border border-input bg-transparent px-3 text-sm shadow-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <option value="">All Categories</option>
          {categories.map((cat) => (
            <option key={cat.id} value={cat.id}>
              {cat.name}
            </option>
          ))}
        </select>
      </div>

      {error && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive">
          {error}
        </div>
      )}

      {/* Lean Table: ONLY Product name, Category, Price + Row actions */}
      <Card>
        <CardContent className="p-0">
          {loading ? (
            <p className="p-8 text-center text-sm text-muted-foreground">
              Loading products...
            </p>
          ) : products.length === 0 ? (
            <div className="flex flex-col items-center justify-center p-12 text-center">
              <Package className="mb-3 h-10 w-10 text-muted-foreground/50" />
              <p className="font-medium">
                {tab === "active" ? "No active products found" : "No past products"}
              </p>
              <p className="text-sm text-muted-foreground">
                {tab === "active"
                  ? "Add your first product or adjust your search filters."
                  : "Products moved out of stock for 3 days or archived will appear here."}
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b bg-muted/40 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
                    <th className="px-4 py-3">Product Name</th>
                    <th className="px-4 py-3">Category</th>
                    <th className="px-4 py-3 text-right">Price</th>
                    <th className="px-4 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {products.map((product) => (
                    <tr key={product.id} className="hover:bg-muted/20">
                      <td className="px-4 py-3 font-medium">
                        <div>{product.name}</div>
                        {tab === "past" && product.past_since && (
                          <div className="text-xs text-muted-foreground">
                            Moved {new Date(product.past_since).toLocaleDateString("en-IN")}
                          </div>
                        )}
                      </td>
                      <td className="px-4 py-3 text-muted-foreground">
                        {product.category_name}
                      </td>
                      <td className="px-4 py-3 text-right font-semibold tabular-nums">
                        {formatCurrency(product.price)}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          {tab === "past" && (
                            <Button
                              variant="default"
                              size="sm"
                              onClick={() => void openRestockDialog(product)}
                            >
                              <RotateCcw className="h-3.5 w-3.5" />
                              Restock
                            </Button>
                          )}
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={async () => {
                              try {
                                const full = await fetchProduct(product.id);
                                if (!full.barcode) {
                                  toast.error("This product has no barcode to print.");
                                  return;
                                }
                                setLabelItems([
                                  {
                                    id: `prod-${full.id}`,
                                    name: full.name,
                                    price: full.price,
                                    barcode: full.barcode,
                                  },
                                ]);
                                setLabelDialogOpen(true);
                              } catch (err) {
                                toast.error(extractApiError(err, "Could not load product barcode."));
                              }
                            }}
                            title="Print Code 128 label"
                          >
                            <Printer className="h-3.5 w-3.5" />
                            Label
                          </Button>
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => void openEditDialog(product)}
                          >
                            <Pencil className="h-3.5 w-3.5" />
                            Edit
                          </Button>
                          {tab === "active" && (
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => setPastTarget(product)}
                              title="Move to past products"
                            >
                              <Archive className="h-3.5 w-3.5" />
                              Move to Past
                            </Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {totalPages > 1 && (
        <div className="flex items-center justify-between text-sm text-muted-foreground">
          <span>
            Showing page {page} of {totalPages} ({total} products)
          </span>
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={page <= 1}
              onClick={() => setPage((p) => p - 1)}
            >
              <ChevronLeft className="h-4 w-4" />
              Prev
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={page >= totalPages}
              onClick={() => setPage((p) => p + 1)}
            >
              Next
              <ChevronRight className="h-4 w-4" />
            </Button>
          </div>
        </div>
      )}
        </>
      )}

      {/* Shared Add / Edit Product Dialog */}
      <ProductFormDialog
        open={dialogOpen}
        onOpenChange={setDialogOpen}
        categories={categories}
        editing={editing}
        prefillCatalog={prefillCatalog}
        role="manager"
        onOpenExistingProduct={(id) => void openEditById(id)}
        onRestockPastProduct={(id) => void openRestockById(id)}
        onSaved={async () => {
          setPrefillCatalog(null);
          await loadProducts();
          navigate(tab === "catalog" ? "/manager/products?tab=catalog" : `/manager/products${tab === "past" ? "?tab=past" : ""}`, { replace: true });
        }}
      />

      {/* Move to Past Products confirmation dialog */}
      <Dialog open={Boolean(pastTarget)} onOpenChange={(o) => !o && setPastTarget(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Move to Past Products?</DialogTitle>
            <DialogDescription>
              <strong>{pastTarget?.name}</strong> will be hidden from the storefront,
              blocked from POS billing, and removed from Inventory. All sales history,
              barcode, and category are preserved, and you can restock it anytime from
              the Past Products tab.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setPastTarget(null)}>
              Cancel
            </Button>
            <Button
              variant="destructive"
              disabled={movingPast}
              onClick={() => void handleConfirmMoveToPast()}
            >
              {movingPast ? "Moving..." : "Move to Past Products"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Restock Past Product Dialog */}
      <Dialog
        open={Boolean(restockTarget)}
        onOpenChange={(o) => !o && setRestockTarget(null)}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Restock {restockTarget?.name}</DialogTitle>
            <DialogDescription>
              Restocking sets this product back to ACTIVE and returns it to Inventory
              with its existing barcode, category, and history.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={(e) => void handleRestockPastProduct(e)} className="space-y-4">
            <div className="space-y-1">
              <Label htmlFor="restock-qty">Quantity to Add *</Label>
              <Input
                id="restock-qty"
                type="number"
                min="1"
                step="1"
                required
                value={restockQty}
                onChange={(e) => setRestockQty(e.target.value)}
                placeholder="40"
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="restock-min">Minimum Stock Limit *</Label>
              <Input
                id="restock-min"
                type="number"
                min="0"
                step="1"
                required
                value={restockMinLimit}
                onChange={(e) => setRestockMinLimit(e.target.value)}
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="restock-reason">Reason</Label>
              <Input
                id="restock-reason"
                value={restockReason}
                onChange={(e) => setRestockReason(e.target.value)}
              />
            </div>
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => setRestockTarget(null)}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={restocking}>
                {restocking ? "Restocking..." : "Restock & Activate"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
      <BarcodeLabelsDialog
        open={labelDialogOpen}
        onOpenChange={setLabelDialogOpen}
        items={labelItems}
      />
    </div>
  );
}
