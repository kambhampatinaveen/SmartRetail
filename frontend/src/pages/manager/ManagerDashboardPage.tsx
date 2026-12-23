import { lazy, Suspense, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowRight,
  Clock,
  IndianRupee,
  PackageX,
  RefreshCw,
} from "lucide-react";

import { FestivalStockAlertBanner } from "@/components/manager/FestivalStockAlert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { fetchSalesTrend, fetchTopProducts } from "@/lib/analyticsApi";
import { api, extractApiError } from "@/lib/api";
import { fetchActiveFestivalAlerts } from "@/lib/festivalAlertsApi";
import { formatCurrency } from "@/lib/managerApi";
import type { DashboardSummary } from "@/types/manager";

// Lazy-load Recharts chunk so summary cards and alerts render immediately
const DashboardCharts = lazy(() => import("@/components/manager/DashboardCharts"));

type DashboardChartRange = "7d" | "30d";

async function fetchSummary(refresh = false): Promise<DashboardSummary> {
  const { data } = await api.get<DashboardSummary>("/api/manager/dashboard/summary", {
    params: refresh ? { refresh: true } : undefined,
  });
  return data;
}

export function ManagerDashboardPage() {
  const qc = useQueryClient();
  const [chartRange, setChartRange] = useState<DashboardChartRange>("30d");
  const [isRefreshing, setIsRefreshing] = useState(false);

  // Each dashboard section loads independently with TanStack Query caching
  const summaryQuery = useQuery({
    queryKey: ["dashboard", "summary"],
    queryFn: () => fetchSummary(false),
    staleTime: 60_000,
  });

  const festivalQuery = useQuery({
    queryKey: ["dashboard", "festival-alerts"],
    queryFn: () => fetchActiveFestivalAlerts(10, false),
    staleTime: 5 * 60_000,
  });

  const trendQuery = useQuery({
    queryKey: ["dashboard", "charts", "trend", chartRange],
    queryFn: () => fetchSalesTrend({ range: chartRange }),
    staleTime: 60_000,
  });

  const topProdsQuery = useQuery({
    queryKey: ["dashboard", "charts", "top", chartRange],
    queryFn: () => fetchTopProducts({ range: chartRange, limit: 5 }),
    staleTime: 60_000,
  });

  const handleRefresh = async () => {
    setIsRefreshing(true);
    try {
      const [freshSummary, freshAlerts] = await Promise.all([
        fetchSummary(true),
        fetchActiveFestivalAlerts(10, true),
        qc.invalidateQueries({ queryKey: ["dashboard", "charts"] }),
      ]);
      qc.setQueryData(["dashboard", "summary"], freshSummary);
      qc.setQueryData(["dashboard", "festival-alerts"], freshAlerts);
    } finally {
      setIsRefreshing(false);
    }
  };

  const summary = summaryQuery.data;
  const error = summaryQuery.isError
    ? extractApiError(summaryQuery.error, "Failed to load dashboard summary.")
    : null;
  const loading = summaryQuery.isLoading && !summary;
  const chartsLoading = trendQuery.isLoading || topProdsQuery.isLoading;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[var(--kv-hairline)] pb-4">
        <div>
          <p className="kv-mono text-[10px] text-[var(--kv-cobalt)]">
            Live Store Overview
          </p>
          <h1 className="kv-display kv-glitch text-4xl text-[var(--kv-ink)]">
            Dashboard
          </h1>
        </div>
        <Button
          variant="outline"
          size="sm"
          onClick={() => void handleRefresh()}
          disabled={isRefreshing || loading}
        >
          <RefreshCw
            className={`h-3.5 w-3.5 ${isRefreshing || summaryQuery.isFetching ? "animate-spin" : ""}`}
          />
          Refresh
        </Button>
      </div>

      {/* Festival Stock Alert (cached daily; shown independently when <= 10 days away) */}
      {festivalQuery.data && festivalQuery.data.length > 0 && (
        <FestivalStockAlertBanner alerts={festivalQuery.data} />
      )}

      {error && (
        <div
          role="alert"
          className="border border-red-300 bg-red-50 p-4 text-sm text-red-700"
        >
          {error}
        </div>
      )}

      {/* 4 Summary Cards */}
      {loading ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <Card key={i} className="h-28 animate-pulse bg-[var(--kv-wash)]/40" />
          ))}
        </div>
      ) : summary ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <Card className="hover:border-[var(--kv-cobalt)]">
            <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
              <CardTitle className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
                Today&apos;s Sales
              </CardTitle>
              <IndianRupee className="h-4 w-4 text-[var(--kv-cobalt)]" />
            </CardHeader>
            <CardContent>
              <div className="kv-display text-3xl text-[var(--kv-ink)] kv-money">
                {formatCurrency(summary.sales_today)}
              </div>
              <Link
                to="/manager/sales-history"
                className="kv-mono text-[10px] text-[var(--kv-cobalt)] hover:underline"
              >
                Open Sales History →
              </Link>
            </CardContent>
          </Card>

          <Card className="hover:border-[var(--kv-cobalt)]">
            <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
              <CardTitle className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
                Pending Orders
              </CardTitle>
              <Clock className="h-4 w-4 text-[var(--kv-cobalt)]" />
            </CardHeader>
            <CardContent>
              <div className="kv-display text-3xl text-[var(--kv-ink)] kv-money">
                {summary.orders_pending}
              </div>
              <Link
                to="/manager/orders"
                className="kv-mono text-[10px] text-[var(--kv-cobalt)] hover:underline"
              >
                Manage Orders →
              </Link>
            </CardContent>
          </Card>

          <Card
            className={
              summary.low_stock_count > 0
                ? "border-amber-300 bg-amber-50/40"
                : "hover:border-[var(--kv-cobalt)]"
            }
          >
            <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
              <CardTitle className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
                Low Stock Count
              </CardTitle>
              <AlertTriangle
                className={`h-4 w-4 ${
                  summary.low_stock_count > 0
                    ? "text-amber-600"
                    : "text-[var(--kv-muted-2)]"
                }`}
              />
            </CardHeader>
            <CardContent>
              <div className="kv-display text-3xl text-[var(--kv-ink)] kv-money">
                {summary.low_stock_count}
              </div>
              <Link
                to="/manager/inventory"
                className="kv-mono text-[10px] text-amber-700 hover:underline"
              >
                Review in Inventory →
              </Link>
            </CardContent>
          </Card>

          <Card
            className={
              summary.out_of_stock_count > 0
                ? "border-red-300 bg-red-50/40"
                : "hover:border-[var(--kv-cobalt)]"
            }
          >
            <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
              <CardTitle className="kv-mono text-[10px] text-[var(--kv-muted-2)]">
                Out of Stock Count
              </CardTitle>
              <PackageX
                className={`h-4 w-4 ${
                  summary.out_of_stock_count > 0
                    ? "text-red-600"
                    : "text-[var(--kv-muted-2)]"
                }`}
              />
            </CardHeader>
            <CardContent>
              <div className="kv-display text-3xl text-[var(--kv-ink)] kv-money">
                {summary.out_of_stock_count}
              </div>
              <Link
                to="/manager/inventory"
                className="kv-mono text-[10px] text-red-700 hover:underline"
              >
                Restock Now →
              </Link>
            </CardContent>
          </Card>
        </div>
      ) : null}

      {/* 2 Lazy-Loaded Charts: Sales Trend (7/30 day filter) & Top 5 Selling Products */}
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="kv-mono text-xs font-semibold text-[var(--kv-ink)]">
              Sales Analytics
            </h2>
            <p className="text-xs text-[var(--kv-muted-2)]">
              Excludes demo rows · Asia/Kolkata timezone · Cached &amp; live updated
            </p>
          </div>
          <div className="flex items-center gap-1.5">
            {(
              [
                ["7d", "7 Days"],
                ["30d", "30 Days"],
              ] as const
            ).map(([val, label]) => (
              <Button
                key={val}
                size="sm"
                variant={chartRange === val ? "default" : "outline"}
                onClick={() => setChartRange(val)}
              >
                {label}
              </Button>
            ))}
          </div>
        </div>

        <Suspense
          fallback={
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
              <div className="lg:col-span-7 h-72 animate-pulse border border-[var(--kv-hairline)] bg-[var(--kv-wash)]/40" />
              <div className="lg:col-span-5 h-72 animate-pulse border border-[var(--kv-hairline)] bg-[var(--kv-wash)]/40" />
            </div>
          }
        >
          <DashboardCharts
            chartRange={chartRange}
            loading={chartsLoading}
            trend={trendQuery.data}
            topProds={topProdsQuery.data?.items ?? []}
          />
        </Suspense>
      </div>

      {/* Low-Stock Products Table */}
      {summary && (
        <Card>
          <CardHeader className="flex flex-wrap flex-row items-center justify-between gap-4">
            <div>
              <CardTitle className="text-base flex items-center gap-2">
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
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </Button>
          </CardHeader>

          <CardContent>
            {summary.low_stock_items.length === 0 ? (
              <p className="py-6 text-center text-sm text-[var(--kv-muted-2)]">
                No low-stock products right now.
              </p>
            ) : (
              <div className="kv-table-wrap">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-[var(--kv-hairline)] text-left kv-mono text-[10px] text-[var(--kv-muted-2)]">
                      <th className="py-3 pr-4">Product</th>
                      <th className="py-3 pr-4">Category</th>
                      <th className="py-3 pr-4 text-right">Stock</th>
                      <th className="py-3 pr-4 text-right">Min Limit</th>
                      <th className="py-3 text-right">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--kv-hairline)]">
                    {summary.low_stock_items.map((item) => (
                      <tr key={item.product_id} className="bg-amber-50/30">
                        <td className="py-3 pr-4 font-medium">
                          <Link
                            to="/manager/inventory"
                            className="hover:text-[var(--kv-cobalt)] hover:underline"
                          >
                            {item.product_name}
                          </Link>
                        </td>
                        <td className="py-3 pr-4 text-[var(--kv-muted-1)]">
                          {item.category_name}
                        </td>
                        <td className="py-3 pr-4 text-right font-semibold text-amber-700 kv-money">
                          {item.sellable_quantity}
                        </td>
                        <td className="py-3 pr-4 text-right text-[var(--kv-muted-2)] kv-money">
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
      )}
    </div>
  );
}
