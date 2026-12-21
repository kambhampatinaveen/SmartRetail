import { Fragment, useCallback, useEffect, useState } from "react";
import {
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  Download,
  IndianRupee,
  Receipt,
  RotateCcw,
  Search,
  ShoppingBag,
  Store,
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
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useLiveEventListener } from "@/hooks/useLiveEvents";
import {
  fetchPaymentSplit,
  fetchSalesTrend,
  fetchTopProducts,
  formatINR,
  type PaymentSplitResponse,
  type ProductAnalyticsItem,
  type SalesTrendResponse,
} from "@/lib/analyticsApi";
import { extractApiError } from "@/lib/api";
import {
  downloadSalesHistoryCsv,
  fetchSalesHistory,
  formatCurrency,
} from "@/lib/managerApi";
import type { SalesHistoryResponse } from "@/types/manager";

function todayIsoIST(): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

function shiftDate(iso: string, deltaDays: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d + deltaDays));
  return dt.toISOString().slice(0, 10);
}

type QuickPreset = "today" | "yesterday" | "last7" | "month" | "custom";

export function SalesHistoryPage() {
  const today = todayIsoIST();
  const [preset, setPreset] = useState<QuickPreset>("today");
  const [fromDate, setFromDate] = useState(today);
  const [toDate, setToDate] = useState(today);
  const [draftFrom, setDraftFrom] = useState(today);
  const [draftTo, setDraftTo] = useState(today);
  const [singleDate, setSingleDate] = useState(today);

  const [channel, setChannel] = useState<"all" | "store" | "online">("all");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);

  const [data, setData] = useState<SalesHistoryResponse | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [exporting, setExporting] = useState(false);
  const [trend, setTrend] = useState<SalesTrendResponse | null>(null);
  const [paySplit, setPaySplit] = useState<PaymentSplitResponse | null>(null);
  const [chartTop, setChartTop] = useState<ProductAnalyticsItem[]>([]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [res, tr, ps, tp] = await Promise.all([
        fetchSalesHistory({
          from: fromDate,
          to: toDate,
          channel,
          search: search.trim() || undefined,
          page,
          page_size: 20,
        }),
        fetchSalesTrend({ range: "custom", from: fromDate, to: toDate }).catch(() => null),
        fetchPaymentSplit({ range: "custom", from: fromDate, to: toDate }).catch(() => null),
        fetchTopProducts({ range: "custom", from: fromDate, to: toDate, limit: 6 }).catch(() => null),
      ]);
      setData(res);
      setTrend(tr);
      setPaySplit(ps);
      setChartTop(tp?.items ?? []);
    } catch (err) {
      toast.error(extractApiError(err, "Failed to load sales history."));
    } finally {
      setLoading(false);
    }
  }, [fromDate, toDate, channel, search, page]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void load();
    }, 200);
    return () => window.clearTimeout(timer);
  }, [load]);

  useLiveEventListener(
    useCallback(() => {
      void load();
    }, [load])
  );

  const applyRange = (nextFrom: string, nextTo: string, nextPreset: QuickPreset) => {
    if (!nextFrom || !nextTo) {
      toast.error("Please choose both From and To dates.");
      return;
    }
    if (nextFrom > nextTo) {
      toast.error("'From' date cannot be after 'To' date.");
      return;
    }
    if (nextFrom > today || nextTo > today) {
      toast.error("Dates cannot be in the future.");
      return;
    }
    setPreset(nextPreset);
    setFromDate(nextFrom);
    setToDate(nextTo);
    setDraftFrom(nextFrom);
    setDraftTo(nextTo);
    setPage(1);
    setExpandedId(null);
  };

  const selectPreset = (next: Exclude<QuickPreset, "custom">) => {
    if (next === "today") applyRange(today, today, "today");
    else if (next === "yesterday") {
      const y = shiftDate(today, -1);
      applyRange(y, y, "yesterday");
    } else if (next === "last7") {
      applyRange(shiftDate(today, -6), today, "last7");
    } else if (next === "month") {
      applyRange(`${today.slice(0, 7)}-01`, today, "month");
    }
  };

  const handleExport = async () => {
    setExporting(true);
    try {
      await downloadSalesHistoryCsv({
        from: fromDate,
        to: toDate,
        channel,
        search: search.trim() || undefined,
      });
    } catch (err) {
      toast.error(extractApiError(err, "CSV export failed."));
    } finally {
      setExporting(false);
    }
  };

  const summary = data?.summary;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Sales History</h1>
          <p className="text-sm text-muted-foreground">
            Daily in-store (POS) and confirmed online sales with refunds subtracted (
            {summary?.timezone ?? "Asia/Kolkata"}).
          </p>
        </div>
        <Button
          variant="outline"
          size="sm"
          disabled={exporting || !data}
          onClick={() => void handleExport()}
        >
          <Download className="h-4 w-4" />
          {exporting ? "Exporting..." : "Export CSV"}
        </Button>
      </div>

      {/* Date controls */}
      <Card>
        <CardContent className="p-4 space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            {(
              [
                ["today", "TODAY"],
                ["yesterday", "YESTERDAY"],
                ["last7", "LAST 7 DAYS"],
                ["month", "THIS MONTH"],
              ] as const
            ).map(([key, label]) => (
              <Button
                key={key}
                size="sm"
                variant={preset === key ? "default" : "outline"}
                onClick={() => selectPreset(key)}
              >
                {label}
              </Button>
            ))}
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-12 items-end">
            <div className="lg:col-span-3 space-y-1">
              <label className="text-xs font-medium text-muted-foreground">
                Single Date
              </label>
              <Input
                type="date"
                max={today}
                value={singleDate}
                onChange={(e) => {
                  const val = e.target.value;
                  setSingleDate(val);
                  if (val) applyRange(val, val, "custom");
                }}
              />
            </div>

            <div className="lg:col-span-3 space-y-1">
              <label className="text-xs font-medium text-muted-foreground">From</label>
              <Input
                type="date"
                max={today}
                value={draftFrom}
                onChange={(e) => setDraftFrom(e.target.value)}
              />
            </div>

            <div className="lg:col-span-3 space-y-1">
              <label className="text-xs font-medium text-muted-foreground">To</label>
              <Input
                type="date"
                max={today}
                value={draftTo}
                onChange={(e) => setDraftTo(e.target.value)}
              />
            </div>

            <div className="lg:col-span-3">
              <Button
                className="w-full"
                onClick={() => applyRange(draftFrom, draftTo, "custom")}
              >
                Apply Date Range
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Summary KPI cards */}
      {summary && (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
          <Card>
            <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
              <CardTitle className="text-sm font-medium text-muted-foreground">
                Total Sales
              </CardTitle>
              <IndianRupee className="h-4 w-4 text-muted-foreground" />
            </CardHeader>
            <CardContent>
              <div className="text-2xl font-bold tabular-nums">
                {formatCurrency(summary.total_sales_amount)}
              </div>
              <p className="text-xs text-muted-foreground">
                {summary.total_items_sold} items sold
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
              <CardTitle className="text-sm font-medium text-muted-foreground">
                Bills &amp; Orders
              </CardTitle>
              <Receipt className="h-4 w-4 text-muted-foreground" />
            </CardHeader>
            <CardContent>
              <div className="text-2xl font-bold">{summary.total_bills_and_orders}</div>
              <p className="text-xs text-muted-foreground">
                {summary.store_bills_count} store · {summary.online_orders_count} online
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
              <CardTitle className="text-sm font-medium text-muted-foreground">
                Store (POS) Sales
              </CardTitle>
              <Store className="h-4 w-4 text-muted-foreground" />
            </CardHeader>
            <CardContent>
              <div className="text-2xl font-bold tabular-nums">
                {formatCurrency(summary.store_sales_amount)}
              </div>
              <p className="text-xs text-muted-foreground">
                {summary.store_bills_count} bills
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
              <CardTitle className="text-sm font-medium text-muted-foreground">
                Online Sales
              </CardTitle>
              <ShoppingBag className="h-4 w-4 text-muted-foreground" />
            </CardHeader>
            <CardContent>
              <div className="text-2xl font-bold tabular-nums">
                {formatCurrency(summary.online_sales_amount)}
              </div>
              <p className="text-xs text-muted-foreground">
                {summary.online_orders_count} orders
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
              <CardTitle className="text-sm font-medium text-muted-foreground">
                Refunds
              </CardTitle>
              <RotateCcw className="h-4 w-4 text-muted-foreground" />
            </CardHeader>
            <CardContent>
              <div className="text-2xl font-bold tabular-nums">
                {formatCurrency(summary.refunds_amount)}
              </div>
              <p className="text-xs text-muted-foreground">Subtracted from totals</p>
            </CardContent>
          </Card>
        </div>
      )}

      {/* Charts following selected date range */}
      {summary && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <ChartCard
            className="lg:col-span-5"
            title="Trend (Store vs Online)"
            loading={loading}
            empty={!trend || trend.points.every((p) => p.total === 0)}
            pngFilename="sales-history-trend"
            csvFilename="sales-history-trend"
            csvRows={trend?.points as unknown as Array<Record<string, unknown>>}
          >
            <div className="h-48">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={trend?.points ?? []}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="label" tick={{ fontSize: 10 }} />
                  <YAxis tick={{ fontSize: 10 }} tickFormatter={(v) => `₹${v >= 1000 ? `${Math.round(v / 1000)}k` : v}`} />
                  <Tooltip formatter={(val) => formatINR(Number(val))} />
                  <Area type="monotone" dataKey="store" name="Store" stackId="1" stroke={CHART_COLORS.accent} fill={CHART_COLORS.accent} fillOpacity={0.25} />
                  <Area type="monotone" dataKey="online" name="Online" stackId="1" stroke={CHART_COLORS.slate} fill={CHART_COLORS.slate} fillOpacity={0.18} />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          </ChartCard>

          <ChartCard
            className="lg:col-span-3"
            title="Channel Split"
            description="Click slice to filter"
            loading={loading}
            empty={Number(summary.total_sales_amount) <= 0}
            pngFilename="channel-split"
          >
            <div className="h-48">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={[
                      { name: "Store", key: "store", value: Number(summary.store_sales_amount) },
                      { name: "Online", key: "online", value: Number(summary.online_sales_amount) },
                    ].filter((d) => d.value > 0)}
                    dataKey="value"
                    nameKey="name"
                    innerRadius={40}
                    outerRadius={66}
                    onClick={(entry) => {
                      const next = entry?.key as "store" | "online" | undefined;
                      if (next) {
                        setChannel(channel === next ? "all" : next);
                        setPage(1);
                      }
                    }}
                    className="cursor-pointer"
                  >
                    <Cell fill={CHART_COLORS.accent} />
                    <Cell fill={CHART_COLORS.slate} />
                  </Pie>
                  <Tooltip formatter={(val) => formatINR(Number(val))} />
                  <Legend wrapperStyle={{ fontSize: 11 }} />
                </PieChart>
              </ResponsiveContainer>
            </div>
          </ChartCard>

          <ChartCard
            className="lg:col-span-4"
            title="Payment Methods"
            loading={loading}
            empty={!paySplit || paySplit.items.length === 0}
            pngFilename="payment-methods"
          >
            <div className="h-48">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={paySplit?.items ?? []}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="method" tick={{ fontSize: 10 }} />
                  <YAxis tick={{ fontSize: 10 }} tickFormatter={(v) => `₹${v >= 1000 ? `${Math.round(v / 1000)}k` : v}`} />
                  <Tooltip formatter={(val) => formatINR(Number(val))} />
                  <Bar dataKey="sales" fill={CHART_COLORS.slate} radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </ChartCard>

          {chartTop.length > 0 && (
            <ChartCard
              className="lg:col-span-12"
              title="Top Products in Selected Range"
              loading={loading}
              empty={chartTop.length === 0}
              csvFilename="sales-history-top-products"
              csvRows={chartTop as unknown as Array<Record<string, unknown>>}
              pngFilename="sales-history-top-products"
            >
              <div className="h-44">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={chartTop}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="product_name" tick={{ fontSize: 10 }} />
                    <YAxis tick={{ fontSize: 10 }} />
                    <Tooltip formatter={(val) => formatINR(Number(val))} />
                    <Bar dataKey="revenue" name="Revenue" fill={CHART_COLORS.accent} radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </ChartCard>
          )}
        </div>
      )}

      {/* Filters */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        <div className="relative flex-1 max-w-md">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            placeholder="Search by invoice or order number..."
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            className="pl-9"
          />
        </div>
        <div className="flex items-center gap-1.5">
          {(
            [
              ["all", "All"],
              ["store", "Store"],
              ["online", "Online"],
            ] as const
          ).map(([val, label]) => (
            <Button
              key={val}
              size="sm"
              variant={channel === val ? "default" : "outline"}
              onClick={() => {
                setChannel(val);
                setPage(1);
              }}
            >
              {label}
            </Button>
          ))}
        </div>
      </div>

      {/* Main grid: Table + Top Selling Products */}
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12 items-start">
        <Card className="xl:col-span-9">
          <CardContent className="p-0">
            {loading ? (
              <p className="p-8 text-center text-sm text-muted-foreground">
                Loading sales history...
              </p>
            ) : !data || data.items.length === 0 ? (
              <p className="p-10 text-center text-sm text-muted-foreground">
                No completed sales or confirmed online orders for this period.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b bg-muted/40 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
                      <th className="w-8 px-3 py-3" />
                      <th className="px-3 py-3">Date &amp; Time</th>
                      <th className="px-3 py-3">Invoice / Order</th>
                      <th className="px-3 py-3">Channel</th>
                      <th className="px-3 py-3">Cashier / Customer</th>
                      <th className="px-3 py-3 text-right">Items</th>
                      <th className="px-3 py-3">Payment</th>
                      <th className="px-4 py-3 text-right">Total</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y">
                    {data.items.map((row) => {
                      const isOpen = expandedId === row.id;
                      return (
                        <Fragment key={row.id}>
                          <tr
                            onClick={() => setExpandedId(isOpen ? null : row.id)}
                            className="cursor-pointer hover:bg-muted/30"
                          >
                            <td className="px-3 py-3 text-muted-foreground">
                              {isOpen ? (
                                <ChevronUp className="h-4 w-4" />
                              ) : (
                                <ChevronDown className="h-4 w-4" />
                              )}
                            </td>
                            <td className="px-3 py-3 whitespace-nowrap text-xs">
                              {new Date(row.sold_at).toLocaleString("en-IN", {
                                timeZone: "Asia/Kolkata",
                                day: "2-digit",
                                month: "short",
                                year: "numeric",
                                hour: "2-digit",
                                minute: "2-digit",
                              })}
                            </td>
                            <td className="px-3 py-3 font-mono text-xs font-medium">
                              {row.reference_number}
                            </td>
                            <td className="px-3 py-3">
                              <Badge
                                variant={row.channel === "STORE" ? "secondary" : "default"}
                              >
                                {row.channel}
                              </Badge>
                            </td>
                            <td className="px-3 py-3">{row.party_name}</td>
                            <td className="px-3 py-3 text-right tabular-nums">
                              {row.item_count}
                            </td>
                            <td className="px-3 py-3 text-xs text-muted-foreground">
                              {row.payment_method}
                            </td>
                            <td className="px-4 py-3 text-right font-semibold tabular-nums">
                              <div>{formatCurrency(row.net_total)}</div>
                              {Number(row.refund_amount) > 0 && (
                                <div className="text-[11px] font-normal text-destructive">
                                  -{formatCurrency(row.refund_amount)} refund
                                </div>
                              )}
                            </td>
                          </tr>
                          {isOpen && (
                            <tr className="bg-muted/20">
                              <td colSpan={8} className="px-6 py-4">
                                <div className="overflow-x-auto">
                                  <table className="w-full text-xs">
                                    <thead>
                                      <tr className="border-b text-left text-muted-foreground">
                                        <th className="py-1.5 pr-4">Product</th>
                                        <th className="py-1.5 pr-4 text-right">Qty</th>
                                        <th className="py-1.5 pr-4 text-right">Unit Price</th>
                                        <th className="py-1.5 text-right">Line Total</th>
                                      </tr>
                                    </thead>
                                    <tbody className="divide-y divide-border/50">
                                      {row.items.map((line, idx) => (
                                        <tr key={idx}>
                                          <td className="py-1.5 pr-4 font-medium">
                                            {line.product_name}
                                            {line.returned_quantity > 0 && (
                                              <span className="ml-2 text-destructive">
                                                ({line.returned_quantity} returned)
                                              </span>
                                            )}
                                          </td>
                                          <td className="py-1.5 pr-4 text-right tabular-nums">
                                            {line.quantity}
                                          </td>
                                          <td className="py-1.5 pr-4 text-right tabular-nums">
                                            {formatCurrency(line.unit_price)}
                                          </td>
                                          <td className="py-1.5 text-right tabular-nums">
                                            {formatCurrency(line.line_total)}
                                          </td>
                                        </tr>
                                      ))}
                                    </tbody>
                                  </table>
                                </div>
                              </td>
                            </tr>
                          )}
                        </Fragment>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </CardContent>
        </Card>

        {/* Top selling products */}
        <Card className="xl:col-span-3">
          <CardHeader>
            <CardTitle className="text-base">Top Selling Products</CardTitle>
          </CardHeader>
          <CardContent>
            {!data || data.top_products.length === 0 ? (
              <p className="text-sm text-muted-foreground">No sales in this period.</p>
            ) : (
              <div className="space-y-3">
                {data.top_products.map((p, idx) => (
                  <div
                    key={p.product_id}
                    className="flex items-start justify-between gap-2 text-sm border-b last:border-b-0 pb-2 last:pb-0"
                  >
                    <div className="min-w-0">
                      <p className="font-medium truncate">
                        {idx + 1}. {p.product_name}
                      </p>
                      <p className="text-xs text-muted-foreground">
                        {p.quantity_sold} sold
                      </p>
                    </div>
                    <span className="shrink-0 font-semibold tabular-nums text-xs">
                      {formatCurrency(p.revenue)}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      {data && data.total_pages > 1 && (
        <div className="flex items-center justify-between text-sm text-muted-foreground">
          <span>
            Page {page} of {data.total_pages} ({data.total} records)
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
              disabled={page >= data.total_pages}
              onClick={() => setPage((p) => p + 1)}
            >
              Next
              <ChevronRight className="h-4 w-4" />
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
