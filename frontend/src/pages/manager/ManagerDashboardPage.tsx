import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  Archive,
  ArrowRight,
  IndianRupee,
  Package,
  PackageX,
  RefreshCw,
} from "lucide-react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { useLiveEventListener } from "@/hooks/useLiveEvents";
import { extractApiError } from "@/lib/api";
import { fetchDashboardSummary, formatCurrency } from "@/lib/managerApi";
import type { DashboardSummary } from "@/types/manager";

export function ManagerDashboardPage() {
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadSummary = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchDashboardSummary();
      setSummary(data);
    } catch (err) {
      const msg = extractApiError(err, "Failed to load dashboard summary.");
      setError(msg);
      toast.error(msg);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSummary();
  }, [loadSummary]);

  useLiveEventListener(
    useCallback(() => {
      void loadSummary();
    }, [loadSummary])
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Dashboard</h1>
          <p className="text-sm text-muted-foreground">
            Live store catalog, stock alerts, and today&apos;s sales overview.
          </p>
        </div>
        <Button
          variant="outline"
          size="sm"
          onClick={() => void loadSummary()}
          disabled={loading}
        >
          <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </Button>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive"
        >
          {error}
        </div>
      )}

      {loading && !summary ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
          {Array.from({ length: 5 }).map((_, i) => (
            <Card key={i} className="h-28 animate-pulse bg-muted/40" />
          ))}
        </div>
      ) : summary ? (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
            <Card>
              <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
                <CardTitle className="text-sm font-medium text-muted-foreground">
                  Total Products
                </CardTitle>
                <Package className="h-4 w-4 text-muted-foreground" />
              </CardHeader>
              <CardContent>
                <div className="text-2xl font-bold">{summary.active_products}</div>
                <p className="text-xs text-muted-foreground">Active catalog items</p>
              </CardContent>
            </Card>

            <Card
              className={
                summary.low_stock_count > 0 ? "border-amber-300 bg-amber-50/40" : ""
              }
            >
              <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
                <CardTitle className="text-sm font-medium text-muted-foreground">
                  Low Stock
                </CardTitle>
                <AlertTriangle
                  className={`h-4 w-4 ${
                    summary.low_stock_count > 0
                      ? "text-amber-600"
                      : "text-muted-foreground"
                  }`}
                />
              </CardHeader>
              <CardContent>
                <div className="text-2xl font-bold">{summary.low_stock_count}</div>
                <Link
                  to="/manager/inventory"
                  className="text-xs text-amber-700 hover:underline"
                >
                  Review in Inventory →
                </Link>
              </CardContent>
            </Card>

            <Card
              className={
                summary.out_of_stock_count > 0 ? "border-red-300 bg-red-50/40" : ""
              }
            >
              <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
                <CardTitle className="text-sm font-medium text-muted-foreground">
                  Out of Stock
                </CardTitle>
                <PackageX
                  className={`h-4 w-4 ${
                    summary.out_of_stock_count > 0
                      ? "text-red-600"
                      : "text-muted-foreground"
                  }`}
                />
              </CardHeader>
              <CardContent>
                <div className="text-2xl font-bold">{summary.out_of_stock_count}</div>
                <Link
                  to="/manager/inventory"
                  className="text-xs text-red-700 hover:underline"
                >
                  Restock before 3 days →
                </Link>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
                <CardTitle className="text-sm font-medium text-muted-foreground">
                  Past Products
                </CardTitle>
                <Archive className="h-4 w-4 text-muted-foreground" />
              </CardHeader>
              <CardContent>
                <div className="text-2xl font-bold">{summary.past_products_count}</div>
                <Link
                  to="/manager/products?tab=past"
                  className="text-xs text-primary hover:underline"
                >
                  View past tab →
                </Link>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
                <CardTitle className="text-sm font-medium text-muted-foreground">
                  Today&apos;s Sales
                </CardTitle>
                <IndianRupee className="h-4 w-4 text-muted-foreground" />
              </CardHeader>
              <CardContent>
                <div className="text-2xl font-bold tabular-nums">
                  {formatCurrency(summary.sales_today)}
                </div>
                <Link
                  to="/manager/sales-history"
                  className="text-xs text-primary hover:underline"
                >
                  Open Sales History →
                </Link>
              </CardContent>
            </Card>
          </div>

          <Card>
            <CardHeader className="flex flex-row items-center justify-between gap-4">
              <div>
                <CardTitle className="text-lg flex items-center gap-2">
                  <AlertTriangle className="h-4 w-4 text-amber-600" />
                  Low-Stock Products
                </CardTitle>
                <CardDescription>
                  Active products whose available stock is at or below the minimum limit.
                </CardDescription>
              </div>
              <Button asChild variant="outline" size="sm">
                <Link to="/manager/inventory">
                  Manage Inventory
                  <ArrowRight className="h-4 w-4" />
                </Link>
              </Button>
            </CardHeader>

            <CardContent>
              {summary.low_stock_items.length === 0 ? (
                <p className="py-6 text-center text-sm text-muted-foreground">
                  No low-stock products right now.
                </p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-b text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
                        <th className="py-3 pr-4">Product</th>
                        <th className="py-3 pr-4">Category</th>
                        <th className="py-3 pr-4 text-right">Stock</th>
                        <th className="py-3 pr-4 text-right">Min Limit</th>
                        <th className="py-3 text-right">Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y">
                      {summary.low_stock_items.map((item) => (
                        <tr key={item.product_id} className="bg-amber-50/30">
                          <td className="py-3 pr-4 font-medium">
                            <Link
                              to="/manager/inventory"
                              className="hover:text-primary hover:underline"
                            >
                              {item.product_name}
                            </Link>
                          </td>
                          <td className="py-3 pr-4 text-muted-foreground">
                            {item.category_name}
                          </td>
                          <td className="py-3 pr-4 text-right font-semibold text-amber-700 tabular-nums">
                            {item.sellable_quantity}
                          </td>
                          <td className="py-3 pr-4 text-right text-muted-foreground tabular-nums">
                            {item.min_stock}
                          </td>
                          <td className="py-3 text-right">
                            <Badge variant="warning">LOW STOCK</Badge>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </CardContent>
          </Card>
        </>
      ) : null}
    </div>
  );
}
