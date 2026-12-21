import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  Archive,
  ArrowRight,
  CalendarClock,
  IndianRupee,
  Package,
  PackageX,
  RefreshCw,
  Sparkles,
  TrendingUp,
} from "lucide-react";
import {
  Area,
  AreaChart,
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
import {
  fetchAIOverview,
  fetchCategoryShare,
  fetchInventoryHealth,
  fetchSalesByHour,
  fetchSalesByWeekday,
  fetchSalesTrend,
  fetchTopProducts,
  formatINR,
  type AIOverviewResponse,
  type AnalyticsRange,
  type CategoryShareResponse,
  type InventoryHealthResponse,
  type ProductAnalyticsItem,
  type SalesByHourResponse,
  type SalesByWeekdayResponse,
  type SalesTrendResponse,
} from "@/lib/analyticsApi";
import { extractApiError } from "@/lib/api";
import { fetchDashboardSummary, formatCurrency } from "@/lib/managerApi";
import type { DashboardSummary } from "@/types/manager";

export function ManagerDashboardPage() {
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [aiOverview, setAiOverview] = useState<AIOverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [chartRange, setChartRange] = useState<AnalyticsRange>("30d");
  const [chartsLoading, setChartsLoading] = useState(true);
  const [trend, setTrend] = useState<SalesTrendResponse | null>(null);
  const [weekday, setWeekday] = useState<SalesByWeekdayResponse | null>(null);
  const [catShare, setCatShare] = useState<CategoryShareResponse | null>(null);
  const [topProds, setTopProds] = useState<ProductAnalyticsItem[]>([]);
  const [hourly, setHourly] = useState<SalesByHourResponse | null>(null);
  const [invHealth, setInvHealth] = useState<InventoryHealthResponse | null>(null);
  const debounceRef = useRef<number | null>(null);

  const loadSummary = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [data, ai] = await Promise.all([
        fetchDashboardSummary(),
        fetchAIOverview(false).catch(() => null),
      ]);
      setSummary(data);
      if (ai) setAiOverview(ai);
    } catch (err) {
      const msg = extractApiError(err, "Failed to load dashboard summary.");
      setError(msg);
      toast.error(msg);
    } finally {
      setLoading(false);
    }
  }, []);

  const loadCharts = useCallback(async () => {
    setChartsLoading(true);
    try {
      const [tr, wd, cs, tp, hr, ih] = await Promise.all([
        fetchSalesTrend({ range: chartRange }),
        fetchSalesByWeekday({ range: "7d" }),
        fetchCategoryShare({ range: chartRange }),
        fetchTopProducts({ range: chartRange, limit: 5 }),
        fetchSalesByHour({ range: chartRange }),
        fetchInventoryHealth(false),
      ]);
      setTrend(tr);
      setWeekday(wd);
      setCatShare(cs);
      setTopProds(tp.items);
      setHourly(hr);
      setInvHealth(ih);
    } catch {
      // Non-fatal: keep cards visible even if analytics fail
    } finally {
      setChartsLoading(false);
    }
  }, [chartRange]);

  useEffect(() => {
    void loadSummary();
  }, [loadSummary]);

  useEffect(() => {
    void loadCharts();
  }, [loadCharts]);

  useLiveEventListener(
    useCallback(() => {
      if (debounceRef.current) window.clearTimeout(debounceRef.current);
      debounceRef.current = window.setTimeout(() => {
        void loadSummary();
        void loadCharts();
      }, 600);
    }, [loadSummary, loadCharts])
  );

  const stockDonutData = invHealth
    ? [
        { name: "In Stock", value: invHealth.counts.in_stock, color: CHART_COLORS.success },
        { name: "Low Stock", value: invHealth.counts.low_stock, color: CHART_COLORS.warning },
        { name: "Out of Stock", value: invHealth.counts.out_of_stock, color: CHART_COLORS.danger },
        { name: "Past", value: invHealth.counts.past, color: CHART_COLORS.muted },
      ].filter((d) => d.value > 0)
    : [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Dashboard</h1>
          <p className="text-sm text-muted-foreground">
            Live store catalog, stock alerts, AI insights, and sales analytics.
          </p>
        </div>
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            void loadSummary();
            void loadCharts();
          }}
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
                    summary.low_stock_count > 0 ? "text-amber-600" : "text-muted-foreground"
                  }`}
                />
              </CardHeader>
              <CardContent>
                <div className="text-2xl font-bold">{summary.low_stock_count}</div>
                <Link to="/manager/inventory" className="text-xs text-amber-700 hover:underline">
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
                    summary.out_of_stock_count > 0 ? "text-red-600" : "text-muted-foreground"
                  }`}
                />
              </CardHeader>
              <CardContent>
                <div className="text-2xl font-bold">{summary.out_of_stock_count}</div>
                <Link to="/manager/inventory" className="text-xs text-red-700 hover:underline">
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

          {/* 3 AI Insight Cards */}
          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            <Link to="/manager/ai-insights?tab=weekly" className="group">
              <Card className="h-full transition-colors hover:border-primary/50">
                <CardHeader className="flex flex-row items-center justify-between pb-1">
                  <CardTitle className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                    Best Seller This Week
                  </CardTitle>
                  <TrendingUp className="h-4 w-4 text-[#2f63ff]" />
                </CardHeader>
                <CardContent>
                  <p className="text-base font-semibold truncate">
                    {aiOverview?.best_seller
                      ? aiOverview.best_seller.product_name
                      : "Waiting for weekly data"}
                  </p>
                  <p className="text-xs text-muted-foreground mt-0.5">
                    {aiOverview?.best_seller
                      ? `${aiOverview.best_seller.units} units · ${formatINR(aiOverview.best_seller.revenue)}`
                      : "Open Weekly Report →"}
                  </p>
                </CardContent>
              </Card>
            </Link>

            <Link to="/manager/ai-insights?tab=weekly" className="group">
              <Card className="h-full transition-colors hover:border-primary/50">
                <CardHeader className="flex flex-row items-center justify-between pb-1">
                  <CardTitle className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                    Top Stock-Up Suggestion
                  </CardTitle>
                  <Sparkles className="h-4 w-4 text-amber-600" />
                </CardHeader>
                <CardContent>
                  <p className="text-base font-semibold truncate">
                    {aiOverview?.top_stock_up
                      ? `${aiOverview.top_stock_up.product_name} (+${aiOverview.top_stock_up.suggested_quantity})`
                      : "Stock cover looks healthy"}
                  </p>
                  <p className="text-xs text-muted-foreground mt-0.5">
                    {aiOverview?.top_stock_up && aiOverview.top_stock_up.days_of_cover !== null
                      ? `~${aiOverview.top_stock_up.days_of_cover} days of cover left`
                      : "Advisory only — Review in AI Insights →"}
                  </p>
                </CardContent>
              </Card>
            </Link>

            <Link to="/manager/ai-insights?tab=festivals" className="group">
              <Card className="h-full transition-colors hover:border-primary/50">
                <CardHeader className="flex flex-row items-center justify-between pb-1">
                  <CardTitle className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                    Next Festival Countdown
                  </CardTitle>
                  <CalendarClock className="h-4 w-4 text-[#2f63ff]" />
                </CardHeader>
                <CardContent>
                  <p className="text-base font-semibold truncate">
                    {aiOverview?.next_festival
                      ? `${aiOverview.next_festival.name} · in ${aiOverview.next_festival.days_until}d`
                      : "No upcoming festival"}
                  </p>
                  <p className="text-xs text-muted-foreground mt-0.5">
                    {aiOverview?.next_festival
                      ? `${aiOverview.next_festival.items_to_plan} product(s) to plan`
                      : "Manage calendar in AI Insights →"}
                  </p>
                </CardContent>
              </Card>
            </Link>
          </div>

          {/* Analytics Charts Section */}
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-lg font-semibold tracking-tight">Store Analytics</h2>
                <p className="text-xs text-muted-foreground">
                  Excludes demo rows · Asia/Kolkata timezone · Live updated
                </p>
              </div>
              <div className="flex items-center gap-1.5">
                {(
                  [
                    ["7d", "7 days"],
                    ["30d", "30 days"],
                    ["90d", "90 days"],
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

            <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
              <ChartCard
                className="lg:col-span-8"
                title="Sales Trend (Store vs Online)"
                loading={chartsLoading}
                empty={!trend || trend.points.every((p) => p.total === 0)}
                csvFilename={`sales-trend-${chartRange}`}
                csvRows={trend?.points as unknown as Array<Record<string, unknown>>}
                pngFilename={`sales-trend-${chartRange}`}
              >
                <div className="h-60">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={trend?.points ?? []}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                      <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => `₹${v >= 1000 ? `${Math.round(v / 1000)}k` : v}`} />
                      <Tooltip formatter={(val) => formatINR(Number(val))} />
                      <Legend wrapperStyle={{ fontSize: 12 }} />
                      <Area
                        type="monotone"
                        dataKey="store"
                        name="Store (POS)"
                        stackId="1"
                        stroke={CHART_COLORS.accent}
                        fill={CHART_COLORS.accent}
                        fillOpacity={0.22}
                      />
                      <Area
                        type="monotone"
                        dataKey="online"
                        name="Online"
                        stackId="1"
                        stroke={CHART_COLORS.slate}
                        fill={CHART_COLORS.slate}
                        fillOpacity={0.18}
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              </ChartCard>

              <ChartCard
                className="lg:col-span-4"
                title="Stock Health"
                loading={chartsLoading}
                empty={stockDonutData.length === 0}
                emptyText="No products yet"
                pngFilename="stock-health"
              >
                <div className="h-60">
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart>
                      <Pie
                        data={stockDonutData}
                        dataKey="value"
                        nameKey="name"
                        innerRadius={52}
                        outerRadius={80}
                        paddingAngle={2}
                      >
                        {stockDonutData.map((entry, idx) => (
                          <Cell key={idx} fill={entry.color} />
                        ))}
                      </Pie>
                      <Tooltip />
                      <Legend wrapperStyle={{ fontSize: 11 }} />
                    </PieChart>
                  </ResponsiveContainer>
                </div>
              </ChartCard>

              <ChartCard
                className="lg:col-span-6"
                title="This Week by Day"
                loading={chartsLoading}
                empty={!weekday || weekday.items.every((i) => i.sales === 0)}
                csvFilename="sales-by-weekday"
                csvRows={weekday?.items as unknown as Array<Record<string, unknown>>}
                pngFilename="sales-by-weekday"
              >
                <div className="h-56">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={weekday?.items ?? []}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                      <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => `₹${v >= 1000 ? `${Math.round(v / 1000)}k` : v}`} />
                      <Tooltip formatter={(val) => formatINR(Number(val))} />
                      <Bar dataKey="sales" name="Sales" fill={CHART_COLORS.accent} radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </ChartCard>

              <ChartCard
                className="lg:col-span-6"
                title="Category Share"
                loading={chartsLoading}
                empty={!catShare || catShare.items.length === 0}
                csvFilename={`category-share-${chartRange}`}
                csvRows={catShare?.items as unknown as Array<Record<string, unknown>>}
                pngFilename={`category-share-${chartRange}`}
              >
                <div className="h-56">
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart>
                      <Pie
                        data={catShare?.items ?? []}
                        dataKey="revenue"
                        nameKey="category_name"
                        innerRadius={48}
                        outerRadius={78}
                        paddingAngle={2}
                      >
                        {(catShare?.items ?? []).map((_, idx) => (
                          <Cell
                            key={idx}
                            fill={CHART_COLORS.palette[idx % CHART_COLORS.palette.length]}
                          />
                        ))}
                      </Pie>
                      <Tooltip formatter={(val) => formatINR(Number(val))} />
                      <Legend wrapperStyle={{ fontSize: 11 }} />
                    </PieChart>
                  </ResponsiveContainer>
                </div>
              </ChartCard>

              <ChartCard
                className="lg:col-span-6"
                title="Top 5 Products"
                loading={chartsLoading}
                empty={topProds.length === 0}
                csvFilename={`top-products-${chartRange}`}
                csvRows={topProds as unknown as Array<Record<string, unknown>>}
                pngFilename={`top-products-${chartRange}`}
              >
                <div className="h-56">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={topProds} layout="vertical" margin={{ left: 20 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis type="number" tick={{ fontSize: 11 }} tickFormatter={(v) => `₹${v >= 1000 ? `${Math.round(v / 1000)}k` : v}`} />
                      <YAxis
                        type="category"
                        dataKey="product_name"
                        width={110}
                        tick={{ fontSize: 11 }}
                      />
                      <Tooltip formatter={(val) => formatINR(Number(val))} />
                      <Bar dataKey="revenue" name="Revenue" fill={CHART_COLORS.slate} radius={[0, 4, 4, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </ChartCard>

              <ChartCard
                className="lg:col-span-6"
                title="Sales by Hour"
                loading={chartsLoading}
                empty={!hourly || hourly.items.every((h) => h.sales === 0)}
                csvFilename={`sales-by-hour-${chartRange}`}
                csvRows={hourly?.items as unknown as Array<Record<string, unknown>>}
                pngFilename={`sales-by-hour-${chartRange}`}
              >
                <div className="h-56">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={(hourly?.items ?? []).filter((h) => h.hour >= 6 && h.hour <= 22)}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="label" tick={{ fontSize: 10 }} />
                      <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => `₹${v >= 1000 ? `${Math.round(v / 1000)}k` : v}`} />
                      <Tooltip formatter={(val) => formatINR(Number(val))} />
                      <Bar dataKey="sales" name="Sales" fill={CHART_COLORS.accentSoft} radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </ChartCard>
            </div>
          </div>

          {/* Existing Low-Stock Products table */}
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
                            <Link to="/manager/inventory" className="hover:text-primary hover:underline">
                              {item.product_name}
                            </Link>
                          </td>
                          <td className="py-3 pr-4 text-muted-foreground">{item.category_name}</td>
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
