import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  Boxes,
  PackageX,
  PlusCircle,
  Printer,
  Search,
  SlidersHorizontal,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { toast } from "sonner";

import { CHART_COLORS, ChartCard } from "@/components/shared/ChartCard";
import { BarcodeLabelsDialog, type LabelItem } from "@/components/shared/BarcodeLabelsDialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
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
import { fetchInventoryHealth, type InventoryHealthResponse } from "@/lib/analyticsApi";
import { extractApiError } from "@/lib/api";
import {
  addStock,
  adjustStock,
  fetchCategories,
  fetchInventory,
  fetchSuppliers,
  updateMinStock,
} from "@/lib/managerApi";
import type { Category, InventoryItem, Supplier } from "@/types/manager";

export function InventoryPage() {
  const [items, setItems] = useState<InventoryItem[]>([]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [suppliers, setSuppliers] = useState<Supplier[]>([]);
  const [labelDialogOpen, setLabelDialogOpen] = useState(false);
  const [labelItems, setLabelItems] = useState<LabelItem[]>([]);
  const [search, setSearch] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState<"all" | "low_stock" | "out_of_stock">(
    "all"
  );
  const [totalInInventory, setTotalInInventory] = useState(0);
  const [lowStockCount, setLowStockCount] = useState(0);
  const [outOfStockCount, setOutOfStockCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [invHealth, setInvHealth] = useState<InventoryHealthResponse | null>(null);

  // Add stock dialog
  const [addTarget, setAddTarget] = useState<InventoryItem | null>(null);
  const [addQty, setAddQty] = useState("");
  const [addBatch, setAddBatch] = useState("");
  const [addExpiry, setAddExpiry] = useState("");
  const [addSupplierId, setAddSupplierId] = useState("");
  const [addReason, setAddReason] = useState("Stock received");
  const [submitting, setSubmitting] = useState(false);

  // Adjust stock dialog
  const [adjustTarget, setAdjustTarget] = useState<InventoryItem | null>(null);
  const [adjustDelta, setAdjustDelta] = useState("");
  const [adjustReason, setAdjustReason] = useState("");

  // Min stock dialog
  const [minTarget, setMinTarget] = useState<InventoryItem | null>(null);
  const [minValue, setMinValue] = useState("");

  const loadInventory = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [data, health] = await Promise.all([
        fetchInventory({
          search: search.trim() || undefined,
          category_id: categoryFilter ? Number(categoryFilter) : undefined,
          status: statusFilter,
          page_size: 100,
        }),
        fetchInventoryHealth(false).catch(() => null),
      ]);
      setItems(data.items);
      setTotalInInventory(data.total_in_inventory);
      setLowStockCount(data.low_stock_count);
      setOutOfStockCount(data.out_of_stock_count);
      setInvHealth(health);
    } catch (err) {
      const msg = extractApiError(err, "Failed to load inventory.");
      setError(msg);
      toast.error(msg);
    } finally {
      setLoading(false);
    }
  }, [search, categoryFilter, statusFilter]);

  useEffect(() => {
    fetchCategories().then(setCategories).catch(() => {});
    fetchSuppliers().then(setSuppliers).catch(() => {});
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void loadInventory();
    }, 200);
    return () => window.clearTimeout(timer);
  }, [loadInventory]);

  useLiveEventListener(
    useCallback(() => {
      void loadInventory();
    }, [loadInventory])
  );

  const handleAddStock = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!addTarget) return;
    const qty = Number(addQty);
    if (!Number.isInteger(qty) || qty <= 0) {
      toast.error("Quantity must be a positive whole number.");
      return;
    }

    setSubmitting(true);
    try {
      await addStock(addTarget.product_id, {
        quantity: qty,
        batch_number: addBatch.trim() || undefined,
        expiry_date: addExpiry || undefined,
        supplier_id: addSupplierId ? Number(addSupplierId) : undefined,
        reason: addReason.trim() || "Stock received",
      });
      toast.success(`Added ${qty} to ${addTarget.product_name}.`);
      setAddTarget(null);
      await loadInventory();
    } catch (err) {
      toast.error(extractApiError(err, "Failed to add stock."));
    } finally {
      setSubmitting(false);
    }
  };

  const handleAdjustStock = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!adjustTarget) return;
    const delta = Number(adjustDelta);
    if (!Number.isInteger(delta) || delta === 0) {
      toast.error("Adjustment must be a non-zero whole number.");
      return;
    }
    if (adjustReason.trim().length < 3) {
      toast.error("Please enter a clear reason (at least 3 characters).");
      return;
    }

    setSubmitting(true);
    try {
      await adjustStock(adjustTarget.product_id, {
        quantity_change: delta,
        reason: adjustReason.trim(),
      });
      toast.success(`Adjusted stock for ${adjustTarget.product_name}.`);
      setAdjustTarget(null);
      await loadInventory();
    } catch (err) {
      toast.error(extractApiError(err, "Failed to adjust stock."));
    } finally {
      setSubmitting(false);
    }
  };

  const handleUpdateMinStock = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!minTarget) return;
    const val = Number(minValue);
    if (!Number.isInteger(val) || val < 0) {
      toast.error("Minimum stock limit must be 0 or greater.");
      return;
    }

    setSubmitting(true);
    try {
      await updateMinStock(minTarget.product_id, val);
      toast.success(`Updated minimum limit for ${minTarget.product_name}.`);
      setMinTarget(null);
      await loadInventory();
    } catch (err) {
      toast.error(extractApiError(err, "Failed to update minimum limit."));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Inventory</h1>
        <p className="text-sm text-muted-foreground">
          Live stock levels for active products (available minus online reserved).
        </p>
      </div>

      {/* Summary Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground">
              Total Products in Inventory
            </CardTitle>
            <Boxes className="h-4 w-4 text-muted-foreground" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold">{totalInInventory}</div>
          </CardContent>
        </Card>

        <Card className={lowStockCount > 0 ? "border-amber-300 bg-amber-50/40" : ""}>
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground">
              Low Stock Products
            </CardTitle>
            <AlertTriangle
              className={`h-4 w-4 ${
                lowStockCount > 0 ? "text-amber-600" : "text-muted-foreground"
              }`}
            />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold">{lowStockCount}</div>
          </CardContent>
        </Card>

        <Card className={outOfStockCount > 0 ? "border-red-300 bg-red-50/40" : ""}>
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground">
              Out of Stock Products
            </CardTitle>
            <PackageX
              className={`h-4 w-4 ${
                outOfStockCount > 0 ? "text-red-600" : "text-muted-foreground"
              }`}
            />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold">{outOfStockCount}</div>
          </CardContent>
        </Card>
      </div>

      {/* Inventory Charts */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <ChartCard
          className="lg:col-span-8"
          title="Closest to Minimum Limit (Top 15)"
          loading={loading}
          empty={!invHealth || invHealth.closest_to_limit.length === 0}
          emptyText="No active products in inventory yet"
          csvFilename="inventory-closest-limit"
          csvRows={invHealth?.closest_to_limit as unknown as Array<Record<string, unknown>>}
          pngFilename="inventory-closest-limit"
        >
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={(invHealth?.closest_to_limit ?? []).slice(0, 12)}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="product_name" tick={{ fontSize: 10 }} interval={0} angle={-18} textAnchor="end" height={48} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Legend wrapperStyle={{ fontSize: 11 }} />
                <Bar dataKey="sellable_quantity" name="Current Stock" fill={CHART_COLORS.accent} radius={[4, 4, 0, 0]} />
                <Bar dataKey="min_stock" name="Min Limit" fill={CHART_COLORS.muted} radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </ChartCard>

        <ChartCard
          className="lg:col-span-4"
          title="Status Distribution"
          description="Click slice to filter table"
          loading={loading}
          empty={!invHealth || invHealth.total_active === 0}
          emptyText="No active products yet"
          pngFilename="inventory-status-distribution"
        >
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={
                    invHealth
                      ? [
                          { name: "In Stock", key: "all", value: invHealth.counts.in_stock, color: CHART_COLORS.success },
                          { name: "Low Stock", key: "low_stock", value: invHealth.counts.low_stock, color: CHART_COLORS.warning },
                          { name: "Out of Stock", key: "out_of_stock", value: invHealth.counts.out_of_stock, color: CHART_COLORS.danger },
                          { name: "Past", key: "all", value: invHealth.counts.past, color: CHART_COLORS.muted },
                        ].filter((d) => d.value > 0)
                      : []
                  }
                  dataKey="value"
                  nameKey="name"
                  innerRadius={45}
                  outerRadius={74}
                  onClick={(entry) => {
                    const k = entry?.key as "all" | "low_stock" | "out_of_stock" | undefined;
                    if (k) setStatusFilter(k);
                  }}
                  className="cursor-pointer"
                >
                  {invHealth &&
                    [
                      { value: invHealth.counts.in_stock, color: CHART_COLORS.success },
                      { value: invHealth.counts.low_stock, color: CHART_COLORS.warning },
                      { value: invHealth.counts.out_of_stock, color: CHART_COLORS.danger },
                      { value: invHealth.counts.past, color: CHART_COLORS.muted },
                    ]
                      .filter((d) => d.value > 0)
                      .map((entry, idx) => <Cell key={idx} fill={entry.color} />)}
                </Pie>
                <Tooltip />
                <Legend wrapperStyle={{ fontSize: 11 }} />
              </PieChart>
            </ResponsiveContainer>
          </div>
        </ChartCard>
      </div>

      {/* Filters */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        <div className="relative flex-1 max-w-md">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            placeholder="Search by product name or barcode..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="pl-9"
          />
        </div>
        <select
          value={categoryFilter}
          onChange={(e) => setCategoryFilter(e.target.value)}
          className="h-9 rounded-md border border-input bg-transparent px-3 text-sm shadow-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <option value="">All Categories</option>
          {categories.map((cat) => (
            <option key={cat.id} value={cat.id}>
              {cat.name}
            </option>
          ))}
        </select>
        <div className="flex items-center gap-1.5">
          {(
            [
              ["all", "All"],
              ["low_stock", "Low Stock"],
              ["out_of_stock", "Out of Stock"],
            ] as const
          ).map(([val, label]) => (
            <Button
              key={val}
              variant={statusFilter === val ? "default" : "outline"}
              size="sm"
              onClick={() => setStatusFilter(val)}
            >
              {label}
            </Button>
          ))}
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive">
          {error}
        </div>
      )}

      {/* Table: Product name, Category, Stock, Minimum limit, Status badge */}
      <Card>
        <CardContent className="p-0">
          {loading ? (
            <p className="p-8 text-center text-sm text-muted-foreground">
              Loading inventory...
            </p>
          ) : items.length === 0 ? (
            <p className="p-10 text-center text-sm text-muted-foreground">
              No active products match the selected filters.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b bg-muted/40 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
                    <th className="px-4 py-3">Product Name</th>
                    <th className="px-4 py-3">Category</th>
                    <th className="px-4 py-3 text-right">Stock</th>
                    <th className="px-4 py-3 text-right">Minimum Limit</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {items.map((item) => {
                    const isOut = item.stock_status === "out_of_stock";
                    const isLow = item.stock_status === "low_stock";
                    const rowClass = isOut
                      ? "bg-red-50/70 hover:bg-red-50"
                      : isLow
                        ? "bg-amber-50/70 hover:bg-amber-50"
                        : "hover:bg-muted/20";

                    return (
                      <tr key={item.product_id} className={rowClass}>
                        <td className="px-4 py-3">
                          <div className="font-medium">{item.product_name}</div>
                          {isOut && item.days_until_past !== null && (
                            <p className="text-xs font-medium text-red-700 mt-0.5">
                              {item.days_until_past > 0
                                ? `Moves to past products in ${item.days_until_past} ${
                                    item.days_until_past === 1 ? "day" : "days"
                                  }`
                                : "Scheduled to move to past products"}
                            </p>
                          )}
                        </td>
                        <td className="px-4 py-3 text-muted-foreground">
                          {item.category_name}
                        </td>
                        <td className="px-4 py-3 text-right font-semibold tabular-nums">
                          <span>{item.sellable_quantity}</span>
                          {item.reserved_quantity > 0 && (
                            <span className="ml-1 text-xs font-normal text-muted-foreground">
                              ({item.reserved_quantity} reserved)
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-3 text-right tabular-nums">
                          <button
                            type="button"
                            onClick={() => {
                              setMinTarget(item);
                              setMinValue(String(item.min_stock));
                            }}
                            className="underline decoration-dotted underline-offset-4 hover:text-primary cursor-pointer"
                            title="Edit minimum limit"
                          >
                            {item.min_stock}
                          </button>
                        </td>
                        <td className="px-4 py-3">
                          {isOut ? (
                            <Badge variant="destructive">OUT OF STOCK</Badge>
                          ) : isLow ? (
                            <Badge variant="warning">LOW STOCK</Badge>
                          ) : (
                            <Badge variant="secondary">IN STOCK</Badge>
                          )}
                        </td>
                        <td className="px-4 py-3 text-right">
                          <div className="inline-flex items-center gap-1.5">
                            <Button
                              size="sm"
                              onClick={() => {
                                setAddTarget(item);
                                setAddQty("");
                                setAddBatch("");
                                setAddExpiry("");
                                setAddSupplierId("");
                                setAddReason("Stock received");
                              }}
                            >
                              <PlusCircle className="h-3.5 w-3.5" />
                              Add stock
                            </Button>
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => {
                                setAdjustTarget(item);
                                setAdjustDelta("");
                                setAdjustReason("");
                              }}
                            >
                              <SlidersHorizontal className="h-3.5 w-3.5" />
                              Adjust
                            </Button>
                            {item.barcode && (
                              <Button
                                variant="outline"
                                size="icon"
                                className="h-8 w-8"
                                title="Print Code 128 label"
                                onClick={() => {
                                  setLabelItems([
                                    {
                                      id: `inv-${item.product_id}`,
                                      name: item.product_name,
                                      price: item.price,
                                      barcode: item.barcode!,
                                    },
                                  ]);
                                  setLabelDialogOpen(true);
                                }}
                              >
                                <Printer className="h-3.5 w-3.5" />
                              </Button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Add Stock Dialog */}
      <Dialog open={Boolean(addTarget)} onOpenChange={(o) => !o && setAddTarget(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Add Stock — {addTarget?.product_name}</DialogTitle>
            <DialogDescription>
              Current available stock: {addTarget?.sellable_quantity} (physical:{" "}
              {addTarget?.available_quantity}).
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={(e) => void handleAddStock(e)} className="space-y-4">
            <div className="space-y-1">
              <Label htmlFor="add-qty">Quantity *</Label>
              <Input
                id="add-qty"
                type="number"
                min="1"
                step="1"
                required
                value={addQty}
                onChange={(e) => setAddQty(e.target.value)}
              />
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="space-y-1">
                <Label htmlFor="add-batch">Batch Number (optional)</Label>
                <Input
                  id="add-batch"
                  value={addBatch}
                  onChange={(e) => setAddBatch(e.target.value)}
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="add-expiry">Expiry Date (optional)</Label>
                <Input
                  id="add-expiry"
                  type="date"
                  value={addExpiry}
                  onChange={(e) => setAddExpiry(e.target.value)}
                />
              </div>
            </div>
            {suppliers.length > 0 && (
              <div className="space-y-1">
                <Label htmlFor="add-supplier">Supplier (optional)</Label>
                <select
                  id="add-supplier"
                  value={addSupplierId}
                  onChange={(e) => setAddSupplierId(e.target.value)}
                  className="flex h-9 w-full rounded-md border border-input bg-transparent px-3 text-sm"
                >
                  <option value="">None</option>
                  {suppliers.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </select>
              </div>
            )}
            <div className="space-y-1">
              <Label htmlFor="add-reason">Reason</Label>
              <Input
                id="add-reason"
                value={addReason}
                onChange={(e) => setAddReason(e.target.value)}
              />
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setAddTarget(null)}>
                Cancel
              </Button>
              <Button type="submit" disabled={submitting}>
                {submitting ? "Adding..." : "Add Stock"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Adjust Stock Dialog */}
      <Dialog
        open={Boolean(adjustTarget)}
        onOpenChange={(o) => !o && setAdjustTarget(null)}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Adjust Stock — {adjustTarget?.product_name}</DialogTitle>
            <DialogDescription>
              Use a positive number to add or negative number to deduct (current:{" "}
              {adjustTarget?.available_quantity}).
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={(e) => void handleAdjustStock(e)} className="space-y-4">
            <div className="space-y-1">
              <Label htmlFor="adj-delta">Quantity Change *</Label>
              <Input
                id="adj-delta"
                type="number"
                step="1"
                required
                value={adjustDelta}
                onChange={(e) => setAdjustDelta(e.target.value)}
                placeholder="-5 or +10"
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="adj-reason">Reason *</Label>
              <Input
                id="adj-reason"
                required
                value={adjustReason}
                onChange={(e) => setAdjustReason(e.target.value)}
                placeholder="Damaged goods, audit recount, etc."
              />
            </div>
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => setAdjustTarget(null)}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={submitting}>
                {submitting ? "Saving..." : "Apply Adjustment"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Edit Minimum Limit Dialog */}
      <Dialog open={Boolean(minTarget)} onOpenChange={(o) => !o && setMinTarget(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Minimum Stock Limit — {minTarget?.product_name}</DialogTitle>
            <DialogDescription>
              Alerts trigger when available stock drops to or below this limit.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={(e) => void handleUpdateMinStock(e)} className="space-y-4">
            <div className="space-y-1">
              <Label htmlFor="min-val">Minimum Limit *</Label>
              <Input
                id="min-val"
                type="number"
                min="0"
                step="1"
                required
                value={minValue}
                onChange={(e) => setMinValue(e.target.value)}
              />
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setMinTarget(null)}>
                Cancel
              </Button>
              <Button type="submit" disabled={submitting}>
                {submitting ? "Saving..." : "Update Limit"}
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
