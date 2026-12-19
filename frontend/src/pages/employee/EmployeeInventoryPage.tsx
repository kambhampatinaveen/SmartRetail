import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, Boxes, PackageX, Search } from "lucide-react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { useLiveEventListener } from "@/hooks/useLiveEvents";
import { extractApiError } from "@/lib/api";
import { fetchCategories, fetchInventory } from "@/lib/managerApi";
import type { Category, InventoryItem } from "@/types/manager";

export function EmployeeInventoryPage() {
  const [items, setItems] = useState<InventoryItem[]>([]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [search, setSearch] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState<"all" | "low_stock" | "out_of_stock">(
    "all"
  );
  const [totalInInventory, setTotalInInventory] = useState(0);
  const [lowStockCount, setLowStockCount] = useState(0);
  const [outOfStockCount, setOutOfStockCount] = useState(0);
  const [loading, setLoading] = useState(true);

  const loadInventory = useCallback(async () => {
    setLoading(true);
    try {
      const data = await fetchInventory({
        search: search.trim() || undefined,
        category_id: categoryFilter ? Number(categoryFilter) : undefined,
        status: statusFilter,
        page_size: 100,
      });
      setItems(data.items);
      setTotalInInventory(data.total_in_inventory);
      setLowStockCount(data.low_stock_count);
      setOutOfStockCount(data.out_of_stock_count);
    } catch (err) {
      toast.error(extractApiError(err, "Failed to load inventory."));
    } finally {
      setLoading(false);
    }
  }, [search, categoryFilter, statusFilter]);

  useEffect(() => {
    fetchCategories().then(setCategories).catch(() => {});
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void loadInventory();
    }, 150);
    return () => window.clearTimeout(timer);
  }, [loadInventory]);

  useLiveEventListener(
    useCallback(() => {
      void loadInventory();
    }, [loadInventory])
  );

  return (
    <div className="space-y-6">
      <div className="border-b border-[var(--kv-hairline)] pb-5 space-y-1">
        <p className="kv-mono text-[11px] text-[var(--kv-muted-2)]">
          Read-Only Live Stock Levels
        </p>
        <h1 className="kv-display kv-glitch text-4xl text-[var(--kv-ink)]">Inventory</h1>
      </div>

      {/* Summary Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <div className="kv-hairline-card p-5 space-y-2">
          <div className="flex items-center justify-between text-[var(--kv-muted-2)]">
            <span className="kv-mono text-[10px]">Total in Inventory</span>
            <Boxes className="h-4 w-4" />
          </div>
          <p className="kv-display text-4xl text-[var(--kv-ink)] kv-money">
            {totalInInventory}
          </p>
        </div>

        <div
          className={`kv-hairline-card p-5 space-y-2 ${
            lowStockCount > 0 ? "border-amber-300 bg-amber-50/50" : ""
          }`}
        >
          <div className="flex items-center justify-between text-amber-700">
            <span className="kv-mono text-[10px]">Low Stock</span>
            <AlertTriangle className="h-4 w-4" />
          </div>
          <p className="kv-display text-4xl text-[var(--kv-ink)] kv-money">
            {lowStockCount}
          </p>
        </div>

        <div
          className={`kv-hairline-card p-5 space-y-2 ${
            outOfStockCount > 0 ? "border-red-300 bg-red-50/50" : ""
          }`}
        >
          <div className="flex items-center justify-between text-red-700">
            <span className="kv-mono text-[10px]">Out of Stock</span>
            <PackageX className="h-4 w-4" />
          </div>
          <p className="kv-display text-4xl text-[var(--kv-ink)] kv-money">
            {outOfStockCount}
          </p>
        </div>
      </div>

      {/* Filters */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        <div className="relative flex-1 max-w-md">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--kv-muted-2)]" />
          <input
            type="text"
            placeholder="Search by product name or barcode..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full rounded-full border border-[var(--kv-hairline)] bg-white pl-9 pr-4 py-2 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
          />
        </div>
        <select
          value={categoryFilter}
          onChange={(e) => setCategoryFilter(e.target.value)}
          className="rounded-full border border-[var(--kv-hairline)] bg-white px-4 py-2 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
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
            <button
              key={val}
              type="button"
              onClick={() => setStatusFilter(val)}
              className={
                statusFilter === val
                  ? "kv-btn-primary !px-3.5 !py-1.5 !text-[10px]"
                  : "kv-btn-secondary !px-3.5 !py-1.5 !text-[10px]"
              }
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {/* Read-only table */}
      <div className="kv-hairline-card overflow-hidden">
        {loading ? (
          <p className="p-10 text-center text-sm text-[var(--kv-muted-1)]">
            Loading inventory...
          </p>
        ) : items.length === 0 ? (
          <p className="p-10 text-center text-sm text-[var(--kv-muted-1)]">
            No active products match the selected filters.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-[var(--kv-hairline)] text-left kv-mono text-[10px] text-[var(--kv-muted-2)]">
                  <th className="px-5 py-3">Product Name</th>
                  <th className="px-5 py-3">Category</th>
                  <th className="px-5 py-3 text-right">Stock</th>
                  <th className="px-5 py-3 text-right">Minimum Limit</th>
                  <th className="px-5 py-3 text-right">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--kv-hairline)]">
                {items.map((item) => {
                  const isOut = item.stock_status === "out_of_stock";
                  const isLow = item.stock_status === "low_stock";
                  const rowClass = isOut
                    ? "bg-red-50/70"
                    : isLow
                      ? "bg-amber-50/70"
                      : "";
                  return (
                    <tr key={item.product_id} className={rowClass}>
                      <td className="px-5 py-3.5 font-medium">{item.product_name}</td>
                      <td className="px-5 py-3.5 text-[var(--kv-muted-1)]">
                        {item.category_name}
                      </td>
                      <td className="px-5 py-3.5 text-right font-semibold kv-money">
                        {item.sellable_quantity}
                      </td>
                      <td className="px-5 py-3.5 text-right text-[var(--kv-muted-1)] kv-money">
                        {item.min_stock}
                      </td>
                      <td className="px-5 py-3.5 text-right">
                        {isOut ? (
                          <Badge variant="destructive">OUT OF STOCK</Badge>
                        ) : isLow ? (
                          <Badge variant="warning">LOW STOCK</Badge>
                        ) : (
                          <Badge variant="secondary">IN STOCK</Badge>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
