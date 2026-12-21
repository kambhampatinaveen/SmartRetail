import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  Bell,
  Bot,
  Calendar,
  Download,
  LineChart as LineChartIcon,
  PackageCheck,
  RefreshCw,
  Send,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { toast } from "sonner";

import { CHART_COLORS, ChartCard } from "@/components/shared/ChartCard";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  askAIChatbot,
  fetchAIForecasts,
  fetchAINotifications,
  fetchAIReorder,
  fetchAISalesCalendar,
  fetchAISummary,
  fetchVerifyCsv,
  syncAINotifications,
  type AIIntelligenceSummary,
  type AINotificationsResponse,
  type ForecastResponse,
  type ReorderResponse,
  type SalesCalendarResponse,
  type VerifyCsvResponse,
} from "@/lib/aiIntelligenceApi";
import { extractApiError } from "@/lib/api";
import { formatINR } from "@/lib/posApi";

type TabKey = "summary" | "forecasts" | "reorder" | "notifications" | "calendar" | "chat";

const TABS: Array<{ key: TabKey; label: string; icon: typeof Sparkles }> = [
  { key: "summary", label: "Summary", icon: Sparkles },
  { key: "forecasts", label: "Forecasts", icon: LineChartIcon },
  { key: "reorder", label: "Reorder Plan", icon: PackageCheck },
  { key: "notifications", label: "Notifications", icon: Bell },
  { key: "calendar", label: "Sales Calendar", icon: Calendar },
  { key: "chat", label: "Chatbot", icon: Bot },
];

const QUICK_PROMPTS = [
  "Top 5 products for next 7 days",
  "Which products need reordering?",
  "Forecast for Rice 5 kg",
  "How did Diwali perform?",
  "What is our real today's sales?",
  "Show model accuracy scores",
];

interface ChatMsg {
  role: "user" | "assistant";
  text: string;
  provider?: string;
}

export function AIInsightsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const initialTab = (searchParams.get("tab") as TabKey) || "summary";
  const [tab, setTab] = useState<TabKey>(
    TABS.some((t) => t.key === initialTab) ? initialTab : "summary"
  );

  // Summary + verification
  const [summary, setSummary] = useState<AIIntelligenceSummary | null>(null);
  const [verify, setVerify] = useState<VerifyCsvResponse | null>(null);
  const [summaryLoading, setSummaryLoading] = useState(false);

  // Forecasts
  const [fcDays, setFcDays] = useState<7 | 30>(30);
  const [fcProduct, setFcProduct] = useState<string>("ALL");
  const [forecasts, setForecasts] = useState<ForecastResponse | null>(null);
  const [fcLoading, setFcLoading] = useState(false);

  // Reorder
  const [safetyPct, setSafetyPct] = useState<number>(25);
  const [reorder, setReorder] = useState<ReorderResponse | null>(null);
  const [reorderLoading, setReorderLoading] = useState(false);

  // Notifications
  const [notifs, setNotifs] = useState<AINotificationsResponse | null>(null);
  const [syncingNotifs, setSyncingNotifs] = useState(false);

  // Calendar
  const [calendar, setCalendar] = useState<SalesCalendarResponse | null>(null);
  const [calLoading, setCalLoading] = useState(false);

  // Chatbot
  const [messages, setMessages] = useState<ChatMsg[]>([
    {
      role: "assistant",
      text: "Ask me about forecasted demand, reorder quantities, past festival sales, model accuracy, or real today's sales. I answer strictly from database and forecast data.",
      provider: "system",
    },
  ]);
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);

  const switchTab = (next: TabKey) => {
    setTab(next);
    const sp = new URLSearchParams(searchParams);
    sp.set("tab", next);
    setSearchParams(sp, { replace: true });
  };

  const loadSummary = useCallback(async () => {
    setSummaryLoading(true);
    try {
      const [s, v] = await Promise.all([
        fetchAISummary(),
        fetchVerifyCsv().catch(() => null),
      ]);
      setSummary(s);
      if (v) setVerify(v);
    } catch (err) {
      toast.error(extractApiError(err, "Could not load AI Intelligence summary."));
    } finally {
      setSummaryLoading(false);
    }
  }, []);

  const loadForecasts = useCallback(async () => {
    setFcLoading(true);
    try {
      setForecasts(await fetchAIForecasts(fcDays, fcProduct));
    } catch (err) {
      toast.error(extractApiError(err, "Could not load forecasts."));
    } finally {
      setFcLoading(false);
    }
  }, [fcDays, fcProduct]);

  const loadReorder = useCallback(async () => {
    setReorderLoading(true);
    try {
      setReorder(await fetchAIReorder(safetyPct));
    } catch (err) {
      toast.error(extractApiError(err, "Could not compute reorder plan."));
    } finally {
      setReorderLoading(false);
    }
  }, [safetyPct]);

  const loadNotifications = useCallback(async () => {
    try {
      setNotifs(await fetchAINotifications());
    } catch (err) {
      toast.error(extractApiError(err, "Could not load AI notifications."));
    }
  }, []);

  const loadCalendar = useCallback(async () => {
    setCalLoading(true);
    try {
      setCalendar(await fetchAISalesCalendar());
    } catch (err) {
      toast.error(extractApiError(err, "Could not load festival sales calendar."));
    } finally {
      setCalLoading(false);
    }
  }, []);

  useEffect(() => {
    if (tab === "summary") void loadSummary();
    else if (tab === "forecasts") void loadForecasts();
    else if (tab === "reorder") void loadReorder();
    else if (tab === "notifications") void loadNotifications();
    else if (tab === "calendar") void loadCalendar();
  }, [tab, loadSummary, loadForecasts, loadReorder, loadNotifications, loadCalendar]);

  const handleSyncNotifications = async () => {
    setSyncingNotifs(true);
    try {
      const res = await syncAINotifications();
      setNotifs(res);
      toast.success(
        res.created && res.created > 0
          ? `Added ${res.created} new alert(s) to manager notifications.`
          : "All AI alerts are already synced (no duplicates added)."
      );
    } catch (err) {
      toast.error(extractApiError(err, "Failed to sync notifications."));
    } finally {
      setSyncingNotifs(false);
    }
  };

  const exportForecastCsv = () => {
    if (!forecasts || forecasts.rows.length === 0) return;
    const header = "date,product_id,product_name,category,predicted_units_sold\n";
    const body = forecasts.rows
      .map(
        (r) =>
          `${r.date},${r.product_id},"${r.product_name.replace(/"/g, '""')}","${r.category}",${r.predicted_units_sold}`
      )
      .join("\n");
    const blob = new Blob([header + body], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `ai-forecast-${forecasts.days}d-${forecasts.selected_product}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const sendQuestion = async (text: string) => {
    const clean = text.trim();
    if (clean.length < 2) return;
    setMessages((prev) => [...prev, { role: "user", text: clean }]);
    setQuestion("");
    setAsking(true);
    try {
      const res = await askAIChatbot(clean);
      setMessages((prev) => [
        ...prev,
        { role: "assistant", text: res.answer, provider: res.provider_used },
      ]);
    } catch (err) {
      toast.error(extractApiError(err, "Chatbot request failed."));
    } finally {
      setAsking(false);
    }
  };

  const handleChatSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    void sendQuestion(question);
  };

  return (
    <div className="space-y-6">
      {/* Header & Mandatory Sample Data Safety Banner */}
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <Sparkles className="h-5 w-5 text-primary" />
              <h1 className="text-2xl font-bold tracking-tight">AI Intelligence</h1>
              <Badge variant="warning">Demo based on sample data</Badge>
            </div>
            <p className="text-sm text-muted-foreground">
              Pre-trained XGBoost demand forecasting · Analysis as of{" "}
              <span className="font-mono font-medium">
                {summary?.analysis_as_of ?? "2025-12-31"}
              </span>{" "}
              · Advisory only (never orders or changes stock automatically).
            </p>
          </div>
          <Badge variant="outline" className="gap-1.5">
            <ShieldCheck className="h-3.5 w-3.5" />
            Manager Only
          </Badge>
        </div>

        <div className="flex flex-wrap gap-1.5 border-b pb-3">
          {TABS.map(({ key, label, icon: Icon }) => (
            <Button
              key={key}
              variant={tab === key ? "default" : "outline"}
              size="sm"
              onClick={() => switchTab(key)}
              className="gap-1.5"
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </Button>
          ))}
        </div>
      </div>

      {/* TAB 1: SUMMARY */}
      {tab === "summary" && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Card>
              <CardHeader className="pb-2">
                <CardDescription>Model MAE</CardDescription>
                <CardTitle className="text-3xl font-mono">
                  {summary?.model_scores.mae ?? 3.99}
                </CardTitle>
              </CardHeader>
              <CardContent className="text-xs text-muted-foreground">
                Mean Absolute Error (units/day)
              </CardContent>
            </Card>
            <Card>
              <CardHeader className="pb-2">
                <CardDescription>Model RMSE</CardDescription>
                <CardTitle className="text-3xl font-mono">
                  {summary?.model_scores.rmse ?? 5.77}
                </CardTitle>
              </CardHeader>
              <CardContent className="text-xs text-muted-foreground">
                Root Mean Squared Error
              </CardContent>
            </Card>
            <Card>
              <CardHeader className="pb-2">
                <CardDescription>Model WAPE</CardDescription>
                <CardTitle className="text-3xl font-mono">
                  {summary?.model_scores.wape_display ?? "18.81%"}
                </CardTitle>
              </CardHeader>
              <CardContent className="text-xs text-muted-foreground">
                Weighted Absolute Percentage Error
              </CardContent>
            </Card>
            <Card>
              <CardHeader className="pb-2">
                <CardDescription>CSV Verification</CardDescription>
                <CardTitle className="text-2xl font-mono">
                  {verify?.available
                    ? verify.passed
                      ? `${verify.within_0_01}/${verify.total_rows} Match`
                      : `Diff ${verify.max_abs_diff}`
                    : "Pending"}
                </CardTitle>
              </CardHeader>
              <CardContent className="text-xs text-muted-foreground">
                {verify?.available
                  ? `Max diff vs CSV: ${verify.max_abs_diff} (target ≤ 0.01)`
                  : "Comparing model vs reference CSV"}
              </CardContent>
            </Card>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Card>
              <CardHeader className="pb-2">
                <CardDescription>Sample History (2023–2025)</CardDescription>
                <CardTitle className="text-2xl font-mono">
                  {summary ? summary.history_stats.total_units_sold.toLocaleString("en-IN") : "—"}
                </CardTitle>
              </CardHeader>
              <CardContent className="text-xs text-muted-foreground">
                {summary ? `${summary.history_stats.products} products · ${summary.history_stats.days} days` : "Loading..."}
              </CardContent>
            </Card>
            <Card>
              <CardHeader className="pb-2">
                <CardDescription>Next 7 Days Forecast</CardDescription>
                <CardTitle className="text-2xl font-mono">
                  {summary ? Math.round(summary.forecast_stats.next_7_days_units).toLocaleString("en-IN") : "—"}
                </CardTitle>
              </CardHeader>
              <CardContent className="text-xs text-muted-foreground">
                Units predicted (starting 2026-01-01)
              </CardContent>
            </Card>
            <Card>
              <CardHeader className="pb-2">
                <CardDescription>Reorder Suggestions</CardDescription>
                <CardTitle className="text-2xl font-mono">
                  {summary?.reorder_needed_count ?? "—"}
                </CardTitle>
              </CardHeader>
              <CardContent className="text-xs text-muted-foreground">
                Products below lead-time + safety target
              </CardContent>
            </Card>
            <Card>
              <CardHeader className="pb-2">
                <CardDescription>Real Today's Sales (Excl. Demo)</CardDescription>
                <CardTitle className="text-2xl font-mono">
                  {summary ? formatINR(summary.real_today_sales.total_amount) : "—"}
                </CardTitle>
              </CardHeader>
              <CardContent className="text-xs text-muted-foreground">
                {summary
                  ? `${summary.real_today_sales.bills_and_orders} real bill(s)/order(s) on ${summary.real_today_sales.date}`
                  : "Loading..."}
              </CardContent>
            </Card>
          </div>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            <div className="lg:col-span-7">
              <ChartCard
                title="Top Forecasted Products (Next 7 Days)"
                description="Demo based on sample data · units sold starting 2026-01-01"
                loading={summaryLoading}
              >
                <div className="h-72 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={summary?.top_forecast_7d ?? []}
                      layout="vertical"
                      margin={{ left: 20, right: 20 }}
                    >
                      <CartesianGrid strokeDasharray="3 3" opacity={0.3} />
                      <XAxis type="number" />
                      <YAxis
                        type="category"
                        dataKey="product_name"
                        width={140}
                        tick={{ fontSize: 11 }}
                      />
                      <Tooltip />
                      <Bar dataKey="predicted_units_7d" name="7d Forecast Units" fill={CHART_COLORS.accent} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </ChartCard>
            </div>

            <div className="lg:col-span-5">
              <Card className="h-full">
                <CardHeader className="flex flex-row items-center justify-between pb-3">
                  <div>
                    <CardTitle className="text-base">Key AI Alerts</CardTitle>
                    <CardDescription>
                      {summary ? `${summary.alerts_count} alert(s) as of ${summary.analysis_as_of}` : "Loading..."}
                    </CardDescription>
                  </div>
                  <Button variant="outline" size="sm" onClick={() => void loadSummary()}>
                    <RefreshCw className={`h-3.5 w-3.5 ${summaryLoading ? "animate-spin" : ""}`} />
                  </Button>
                </CardHeader>
                <CardContent className="space-y-2.5 max-h-72 overflow-y-auto">
                  {(summary?.alerts ?? []).length === 0 ? (
                    <p className="text-sm text-muted-foreground">No alerts at this time.</p>
                  ) : (
                    (summary?.alerts ?? []).map((a) => (
                      <div key={a.key} className="rounded-lg border p-3 space-y-1 text-sm">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-medium flex items-center gap-1.5">
                            <AlertTriangle className="h-3.5 w-3.5 text-amber-500 shrink-0" />
                            {a.title}
                          </span>
                          <Badge
                            variant={
                              a.severity === "critical"
                                ? "destructive"
                                : a.severity === "warning"
                                  ? "warning"
                                  : "secondary"
                            }
                          >
                            {a.severity}
                          </Badge>
                        </div>
                        <p className="text-xs text-muted-foreground">{a.message}</p>
                      </div>
                    ))
                  )}
                </CardContent>
              </Card>
            </div>
          </div>
        </div>
      )}

      {/* TAB 2: FORECASTS */}
      {tab === "forecasts" && (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <Button
                size="sm"
                variant={fcDays === 7 ? "default" : "outline"}
                onClick={() => setFcDays(7)}
              >
                7-Day Forecast
              </Button>
              <Button
                size="sm"
                variant={fcDays === 30 ? "default" : "outline"}
                onClick={() => setFcDays(30)}
              >
                30-Day Forecast
              </Button>
              <select
                value={fcProduct}
                onChange={(e) => setFcProduct(e.target.value)}
                className="h-9 rounded-md border bg-background px-3 text-sm"
              >
                <option value="ALL">All 30 Products</option>
                {(forecasts?.products ?? []).map((p) => (
                  <option key={p.product_id} value={p.product_id}>
                    {p.product_id} — {p.product_name}
                  </option>
                ))}
              </select>
            </div>
            <Button variant="outline" size="sm" onClick={exportForecastCsv}>
              <Download className="h-3.5 w-3.5 mr-1.5" />
              Export CSV
            </Button>
          </div>

          <ChartCard
            title={`Historical (Last 30d) & ${fcDays}-Day Forecast — ${fcProduct === "ALL" ? "All 30 Products" : fcProduct}`}
            description={`Total forecasted: ${forecasts?.total_predicted_units.toLocaleString("en-IN") ?? "—"} units · Avg/day: ${forecasts?.avg_daily_predicted ?? "—"}`}
            loading={fcLoading}
          >
            <div className="h-80 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={forecasts?.chart ?? []}>
                  <CartesianGrid strokeDasharray="3 3" opacity={0.3} />
                  <XAxis dataKey="date" tick={{ fontSize: 10 }} minTickGap={24} />
                  <YAxis />
                  <Tooltip />
                  <Legend />
                  <Line
                    type="monotone"
                    dataKey="actual"
                    name="Actual (2025)"
                    stroke="#64748b"
                    strokeWidth={2}
                    dot={false}
                    connectNulls={false}
                  />
                  <Line
                    type="monotone"
                    dataKey="predicted"
                    name="Forecast (2026)"
                    stroke={CHART_COLORS.accent}
                    strokeWidth={2.5}
                    dot={false}
                    connectNulls={false}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </ChartCard>

          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-base">Forecast Table ({forecasts?.rows.length ?? 0} rows)</CardTitle>
              <CardDescription>Demo based on sample data · starting 2026-01-01</CardDescription>
            </CardHeader>
            <CardContent>
              <div className="max-h-96 overflow-auto rounded-md border">
                <table className="w-full text-sm">
                  <thead className="sticky top-0 bg-muted/80 backdrop-blur-sm">
                    <tr className="text-left text-xs uppercase text-muted-foreground">
                      <th className="px-3 py-2">Date</th>
                      <th className="px-3 py-2">Code</th>
                      <th className="px-3 py-2">Product</th>
                      <th className="px-3 py-2">Category</th>
                      <th className="px-3 py-2 text-right">Predicted Units</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y">
                    {(forecasts?.rows ?? []).slice(0, 300).map((r) => (
                      <tr key={`${r.date}-${r.product_id}`}>
                        <td className="px-3 py-1.5 font-mono text-xs">{r.date}</td>
                        <td className="px-3 py-1.5 font-mono text-xs">{r.product_id}</td>
                        <td className="px-3 py-1.5">{r.product_name}</td>
                        <td className="px-3 py-1.5 text-muted-foreground">{r.category}</td>
                        <td className="px-3 py-1.5 text-right font-mono font-medium">
                          {r.predicted_units_sold.toFixed(2)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {(forecasts?.rows.length ?? 0) > 300 && (
                <p className="mt-2 text-xs text-muted-foreground">
                  Showing first 300 of {forecasts?.rows.length} rows. Use the product filter or Export CSV for all rows.
                </p>
              )}
            </CardContent>
          </Card>
        </div>
      )}

      {/* TAB 3: REORDER PLAN */}
      {tab === "reorder" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <p className="text-sm font-medium">
                Formula: <code className="rounded bg-muted px-1.5 py-0.5 text-xs">{reorder?.formula ?? "max(0, ceil(demand_during_lead_time + safety_stock - current_stock))"}</code>
              </p>
              <p className="text-xs text-muted-foreground">
                Advisory only — never orders or changes stock automatically.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <label htmlFor="safety-pct" className="text-xs text-muted-foreground">
                Safety buffer %
              </label>
              <Input
                id="safety-pct"
                type="number"
                min={0}
                max={100}
                value={safetyPct}
                onChange={(e) => setSafetyPct(Math.max(0, Math.min(100, Number(e.target.value) || 0)))}
                className="w-20 h-8"
              />
              <Button size="sm" variant="outline" onClick={() => void loadReorder()} disabled={reorderLoading}>
                Recalculate
              </Button>
            </div>
          </div>

          <Card>
            <CardContent className="p-0">
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b bg-muted/40 text-left text-xs uppercase text-muted-foreground">
                      <th className="px-3 py-2.5">Product</th>
                      <th className="px-3 py-2.5 text-center">Lead (d)</th>
                      <th className="px-3 py-2.5 text-right">Lead Demand</th>
                      <th className="px-3 py-2.5 text-right">Safety</th>
                      <th className="px-3 py-2.5 text-right">Stock</th>
                      <th className="px-3 py-2.5 text-right">Reorder Qty</th>
                      <th className="px-3 py-2.5">Priority</th>
                      <th className="px-3 py-2.5">Reason</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y">
                    {(reorder?.items ?? []).map((it) => (
                      <tr key={it.product_code}>
                        <td className="px-3 py-2.5">
                          <p className="font-medium">{it.product_name}</p>
                          <p className="text-xs text-muted-foreground font-mono">
                            {it.product_code} · {it.category}
                          </p>
                        </td>
                        <td className="px-3 py-2.5 text-center font-mono">{it.supplier_lead_time_days}</td>
                        <td className="px-3 py-2.5 text-right font-mono">{it.demand_during_lead_time.toFixed(1)}</td>
                        <td className="px-3 py-2.5 text-right font-mono">{it.safety_stock}</td>
                        <td className="px-3 py-2.5 text-right font-mono">{it.current_stock}</td>
                        <td className="px-3 py-2.5 text-right font-mono font-bold text-primary">
                          {it.suggested_reorder_qty}
                        </td>
                        <td className="px-3 py-2.5">
                          <Badge
                            variant={
                              it.priority === "HIGH"
                                ? "destructive"
                                : it.priority === "MEDIUM"
                                  ? "warning"
                                  : "secondary"
                            }
                          >
                            {it.priority}
                          </Badge>
                        </td>
                        <td className="px-3 py-2.5 text-xs text-muted-foreground max-w-xs">{it.reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </CardContent>
          </Card>
        </div>
      )}

      {/* TAB 4: NOTIFICATIONS (DEDUPLICATED) */}
      {tab === "notifications" && (
        <Card>
          <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>AI Intelligence Notifications</CardTitle>
              <CardDescription>
                Stored in existing manager alerts table without duplicates.
              </CardDescription>
            </div>
            <Button size="sm" onClick={() => void handleSyncNotifications()} disabled={syncingNotifs}>
              <RefreshCw className={`h-3.5 w-3.5 mr-1.5 ${syncingNotifs ? "animate-spin" : ""}`} />
              Sync Alerts (No Duplicates)
            </Button>
          </CardHeader>
          <CardContent className="space-y-3">
            {(notifs?.items ?? []).length === 0 ? (
              <p className="py-8 text-center text-sm text-muted-foreground">
                No AI Intelligence notifications saved yet. Click "Sync Alerts" to generate them once.
              </p>
            ) : (
              (notifs?.items ?? []).map((n) => (
                <div key={n.id} className="rounded-lg border p-3.5 space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <p className="font-medium text-sm">{n.title}</p>
                    <Badge variant={n.severity === "critical" ? "destructive" : n.severity === "warning" ? "warning" : "secondary"}>
                      {n.severity}
                    </Badge>
                  </div>
                  <p className="text-xs text-muted-foreground">{n.message}</p>
                  {n.created_at && (
                    <p className="text-[11px] text-muted-foreground font-mono">
                      {new Date(n.created_at).toLocaleString("en-IN")}
                    </p>
                  )}
                </div>
              ))
            )}
          </CardContent>
        </Card>
      )}

      {/* TAB 5: SALES CALENDAR */}
      {tab === "calendar" && (
        <div className="space-y-4">
          <p className="text-sm text-muted-foreground">
            {calendar?.note ?? "Observed strictly from 2023–2025 past sales. Future festival dates are never guessed."}
            {calendar && ` Baseline normal day: ${calendar.baseline_daily_store_units} units/day.`}
          </p>
          {calLoading ? (
            <p className="py-10 text-center text-sm text-muted-foreground">Loading calendar...</p>
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
              {(calendar?.events ?? []).map((ev) => (
                <Card key={ev.festival_name}>
                  <CardHeader className="pb-2">
                    <div className="flex items-center justify-between gap-2">
                      <CardTitle className="text-base">{ev.festival_name}</CardTitle>
                      <Badge variant={ev.uplift_multiplier >= 1.2 ? "default" : "secondary"}>
                        {ev.uplift_multiplier}x baseline
                      </Badge>
                    </div>
                    <CardDescription>
                      Avg {ev.avg_daily_units} units/day · {ev.observed_days} observed days
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-3 text-xs">
                    <div className="space-y-1">
                      <p className="font-semibold text-muted-foreground uppercase text-[10px]">
                        Past Observed Windows (Not Future Estimates)
                      </p>
                      {ev.observed_windows.map((w) => (
                        <div key={w.year} className="flex justify-between font-mono">
                          <span>{w.year}: {w.start_date} → {w.end_date}</span>
                          <span>{w.units_sold.toLocaleString("en-IN")} u</span>
                        </div>
                      ))}
                    </div>
                    <div className="border-t pt-2 space-y-1">
                      <p className="font-semibold text-muted-foreground uppercase text-[10px]">
                        Top Products
                      </p>
                      {ev.top_products.slice(0, 3).map((tp) => (
                        <div key={tp.product_id} className="flex justify-between">
                          <span>{tp.product_name}</span>
                          <span className="font-mono">{tp.units_sold.toLocaleString("en-IN")}</span>
                        </div>
                      ))}
                    </div>
                  </CardContent>
                </Card>
              ))}
            </div>
          )}
        </div>
      )}

      {/* TAB 6: CHATBOT */}
      {tab === "chat" && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <Bot className="h-4 w-4 text-primary" />
              Sales &amp; Stock Assistant
            </CardTitle>
            <CardDescription>
              Grounded strictly in real database and forecast data · LLM status:{" "}
              {summary?.llm_status.label ?? "Configured via backend .env"}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="flex flex-wrap gap-1.5">
              {QUICK_PROMPTS.map((qp) => (
                <Button
                  key={qp}
                  variant="outline"
                  size="sm"
                  disabled={asking}
                  onClick={() => void sendQuestion(qp)}
                  className="text-xs"
                >
                  {qp}
                </Button>
              ))}
            </div>

            <div className="h-80 overflow-y-auto rounded-lg border bg-muted/20 p-4 space-y-3">
              {messages.map((m, idx) => (
                <div
                  key={idx}
                  className={`max-w-[85%] rounded-lg px-3.5 py-2.5 text-sm whitespace-pre-line ${
                    m.role === "user"
                      ? "ml-auto bg-primary text-primary-foreground"
                      : "bg-background border"
                  }`}
                >
                  <p>{m.text}</p>
                  {m.provider && m.provider !== "system" && (
                    <p className="mt-1 text-[10px] opacity-70 font-mono">
                      source: {m.provider === "template" ? "deterministic database facts" : m.provider}
                    </p>
                  )}
                </div>
              ))}
              {asking && (
                <p className="text-xs text-muted-foreground">Querying database and forecast...</p>
              )}
            </div>

            <form onSubmit={handleChatSubmit} className="flex gap-2">
              <Input
                placeholder="Ask about a product forecast, reorder qty, festival sales, or today's real sales..."
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                disabled={asking}
              />
              <Button type="submit" disabled={asking || question.trim().length < 2}>
                <Send className="h-4 w-4 mr-1.5" />
                Ask
              </Button>
            </form>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
