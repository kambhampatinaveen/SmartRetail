import { api } from "@/lib/api";
import type { PublicProduct } from "@/types/shop";

export type AnalyticsRange = "today" | "7d" | "30d" | "90d" | "12m" | "custom";

export function formatINR(value: number | string | null | undefined, decimals = 0): string {
  const num = typeof value === "string" ? Number(value) : Number(value ?? 0);
  if (!Number.isFinite(num)) return "₹0";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(num);
}

export function exportRowsToCsv(filename: string, rows: Array<Record<string, unknown>>): void {
  if (!rows.length) return;
  const headers = Object.keys(rows[0]);
  const lines = [
    headers.join(","),
    ...rows.map((r) =>
      headers
        .map((h) => {
          const val = String(r[h] ?? "").replace(/"/g, '""');
          return /[",\n]/.test(val) ? `"${val}"` : val;
        })
        .join(",")
    ),
  ];
  const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename.endsWith(".csv") ? filename : `${filename}.csv`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function exportChartContainerToPng(container: HTMLElement | null, filename: string): void {
  if (!container) return;
  const svg = container.querySelector("svg");
  if (!svg) return;
  const rect = svg.getBoundingClientRect();
  const width = Math.max(400, Math.round(rect.width || 600));
  const height = Math.max(240, Math.round(rect.height || 320));
  const serialized = new XMLSerializer().serializeToString(svg);
  const svgBlob = new Blob([serialized], { type: "image/svg+xml;charset=utf-8" });
  const url = URL.createObjectURL(svgBlob);
  const img = new Image();
  img.onload = () => {
    const canvas = document.createElement("canvas");
    canvas.width = width * 2;
    canvas.height = height * 2;
    const ctx = canvas.getContext("2d");
    if (ctx) {
      ctx.scale(2, 2);
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, width, height);
      ctx.drawImage(img, 0, 0, width, height);
      const pngUrl = canvas.toDataURL("image/png");
      const a = document.createElement("a");
      a.href = pngUrl;
      a.download = filename.endsWith(".png") ? filename : `${filename}.png`;
      document.body.appendChild(a);
      a.click();
      a.remove();
    }
    URL.revokeObjectURL(url);
  };
  img.src = url;
}

export interface AnalyticsSummary {
  date_from: string;
  date_to: string;
  timezone: string;
  includes_demo: boolean;
  total_sales: number;
  total_refunds: number;
  orders_count: number;
  items_sold: number;
  avg_bill_value: number;
  gross_profit: number;
  store_sales: number;
  store_bills: number;
  online_sales: number;
  online_orders: number;
  change_pct: {
    total_sales: number | null;
    orders_count: number | null;
    items_sold: number | null;
    gross_profit: number | null;
  };
}

export interface SalesTrendResponse {
  date_from: string;
  date_to: string;
  granularity: "day" | "week" | "month";
  points: Array<{
    bucket: string;
    label: string;
    store: number;
    online: number;
    total: number;
    count: number;
  }>;
}

export interface ProductAnalyticsItem {
  product_id: number;
  product_name: string;
  category_name: string;
  units: number;
  revenue: number;
  profit: number;
}

export interface CategoryShareResponse {
  total_revenue: number;
  items: Array<{
    category_id: number;
    category_name: string;
    units: number;
    revenue: number;
    share_pct: number;
  }>;
}

export interface SalesByHourResponse {
  items: Array<{ hour: number; label: string; sales: number; count: number }>;
}

export interface SalesByWeekdayResponse {
  items: Array<{ weekday: number; label: string; sales: number; count: number }>;
}

export interface PaymentSplitResponse {
  total_sales?: number;
  items: Array<{ method: string; sales: number; count: number; share_pct: number }>;
}

export interface InventoryHealthResponse {
  counts: { in_stock: number; low_stock: number; out_of_stock: number; past: number };
  total_active: number;
  closest_to_limit: Array<{
    product_id: number;
    product_name: string;
    category_name: string;
    sellable_quantity: number;
    min_stock: number;
    gap: number;
    stock_status: "in_stock" | "low_stock" | "out_of_stock";
  }>;
}

export interface MonthlySeasonalityResponse {
  date_from: string;
  date_to: string;
  months: number;
  by_month: Array<{ month: string; units: number; revenue: number }>;
  by_category: Array<{
    category_id: number;
    category_name: string;
    total_units: number;
    total_revenue: number;
    indices: Record<string, number>;
    strongest_months: number[];
    weakest_months: number[];
  }>;
  heatmap: Array<{
    category_id: number;
    category_name: string;
    month: number;
    avg_units: number;
    seasonal_index: number;
  }>;
  top_products: Array<{
    product_id: number;
    product_name: string;
    total_units: number;
    series: Array<{ month: string; units: number; revenue: number }>;
  }>;
}

type RangeParams = {
  range?: AnalyticsRange;
  from?: string;
  to?: string;
  include_demo?: boolean;
  limit?: number;
};

export async function fetchAnalyticsSummary(params: RangeParams): Promise<AnalyticsSummary> {
  const { data } = await api.get<AnalyticsSummary>("/api/manager/analytics/summary", { params });
  return data;
}

export async function fetchSalesTrend(params: RangeParams): Promise<SalesTrendResponse> {
  const { data } = await api.get<SalesTrendResponse>("/api/manager/analytics/sales-trend", { params });
  return data;
}

export async function fetchTopProducts(params: RangeParams): Promise<{ items: ProductAnalyticsItem[] }> {
  const { data } = await api.get<{ items: ProductAnalyticsItem[] }>("/api/manager/analytics/top-products", { params });
  return data;
}

export async function fetchCategoryShare(params: RangeParams): Promise<CategoryShareResponse> {
  const { data } = await api.get<CategoryShareResponse>("/api/manager/analytics/category-share", { params });
  return data;
}

export async function fetchSalesByHour(params: RangeParams): Promise<SalesByHourResponse> {
  const { data } = await api.get<SalesByHourResponse>("/api/manager/analytics/sales-by-hour", { params });
  return data;
}

export async function fetchSalesByWeekday(params: RangeParams): Promise<SalesByWeekdayResponse> {
  const { data } = await api.get<SalesByWeekdayResponse>("/api/manager/analytics/sales-by-weekday", { params });
  return data;
}

export async function fetchPaymentSplit(params: RangeParams): Promise<PaymentSplitResponse> {
  const { data } = await api.get<PaymentSplitResponse>("/api/manager/analytics/payment-method-split", { params });
  return data;
}

export async function fetchInventoryHealth(include_demo = false): Promise<InventoryHealthResponse> {
  const { data } = await api.get<InventoryHealthResponse>("/api/manager/analytics/inventory-health", {
    params: { include_demo },
  });
  return data;
}

export async function fetchMonthlySeasonality(months = 24, include_demo = false): Promise<MonthlySeasonalityResponse> {
  const { data } = await api.get<MonthlySeasonalityResponse>("/api/manager/analytics/monthly-seasonality", {
    params: { months, include_demo },
  });
  return data;
}

// --- AI Insights ---
export interface LLMStatus {
  provider: string;
  configured: boolean;
  model: string | null;
  label: string;
}

export interface AgentRunItem {
  id: number;
  agent_key: string;
  trigger: "SCHEDULE" | "MANUAL" | "EVENT";
  status: "RUNNING" | "SUCCESS" | "FAILED" | "SKIPPED";
  started_at: string;
  finished_at: string | null;
  duration_ms: number | null;
  params_json: Record<string, unknown>;
  summary: string | null;
  error: string | null;
}

export interface AgentInfo {
  agent_key: string;
  display_name: string;
  description: string;
  enabled: boolean;
  schedule_config: Record<string, unknown>;
  params_json: Record<string, unknown>;
  default_params: Record<string, unknown>;
  last_run: AgentRunItem | null;
}

export interface AIRecommendationItem {
  id: number;
  report_id: number | null;
  agent_key: string;
  product_id: number | null;
  product_name: string | null;
  category_id: number | null;
  category_name: string | null;
  festival_id: number | null;
  festival_name: string | null;
  type: "STOCK_UP" | "WATCH" | "REDUCE" | "FESTIVAL_STOCK" | "INFO";
  title: string | null;
  suggested_quantity: number | null;
  current_stock: number | null;
  reason_text: string;
  evidence_json: Record<string, unknown>;
  confidence: "HIGH" | "MEDIUM" | "LOW";
  status: "NEW" | "ACCEPTED" | "DISMISSED";
  decided_by: number | null;
  decided_at: string | null;
  dismiss_reason: string | null;
  due_date: string | null;
  plan_done: boolean;
  plan_done_at: string | null;
  created_at: string | null;
}

export interface AIReportItem {
  id: number;
  agent_key: string;
  title: string;
  report_type: string;
  summary: string;
  narrative: string;
  facts_json: Record<string, unknown>;
  llm_provider_used: string;
  confidence: "HIGH" | "MEDIUM" | "LOW";
  includes_demo: boolean;
  period_start: string | null;
  period_end: string | null;
  created_at: string | null;
  recommendations?: AIRecommendationItem[];
}

export interface FestivalItem {
  id: number;
  name: string;
  region: string;
  start_date: string;
  end_date: string;
  festival_date: string;
  prep_window_days: number;
  year: number;
  is_active: boolean;
  source: string;
  is_approximate: boolean;
  notes: string | null;
  days_until?: number;
}

export interface FestivalTagItem {
  id: number;
  product_id: number | null;
  product_name: string | null;
  category_id: number | null;
  category_name: string | null;
  festival_id: number | null;
  festival_name: string;
  source: "MANAGER" | "AGENT_LEARNED";
}

export interface AIOverviewResponse {
  llm_status: LLMStatus;
  is_production: boolean;
  includes_demo: boolean;
  best_seller: { product_id: number; product_name: string; units: number; revenue: number } | null;
  top_stock_up: { product_id: number; product_name: string; suggested_quantity: number; days_of_cover: number | null } | null;
  next_festival: { id: number; name: string; festival_date: string; days_until: number; items_to_plan: number } | null;
  latest_weekly_report_id: number | null;
  latest_weekly_report_at: string | null;
}

export async function fetchAIOverview(include_demo = false): Promise<AIOverviewResponse> {
  const { data } = await api.get<AIOverviewResponse>("/api/manager/ai/overview", { params: { include_demo } });
  return data;
}

export async function fetchAgentsState(): Promise<{
  llm_status: LLMStatus;
  timezone: string;
  is_production: boolean;
  agents: AgentInfo[];
  recent_runs: AgentRunItem[];
}> {
  const { data } = await api.get("/api/manager/ai/agents");
  return data;
}

export async function updateAgentSetting(
  agentKey: string,
  payload: { enabled?: boolean; schedule_config?: Record<string, unknown>; params_json?: Record<string, unknown> }
): Promise<void> {
  await api.put(`/api/manager/ai/agents/${agentKey}`, payload);
}

export async function runAgentNow(agentKey: string, include_demo = false): Promise<{
  run_id: number;
  status: string;
  summary: string;
  error: string | null;
  report_id?: number;
}> {
  const { data } = await api.post(`/api/manager/ai/agents/${agentKey}/run`, { include_demo });
  return data;
}

export async function fetchAIReports(agent_key: string, include_demo = false): Promise<AIReportItem[]> {
  const { data } = await api.get<AIReportItem[]>("/api/manager/ai/reports", {
    params: { agent_key, include_demo, limit: 20 },
  });
  return data;
}

export async function fetchAIReportDetail(reportId: number): Promise<AIReportItem> {
  const { data } = await api.get<AIReportItem>(`/api/manager/ai/reports/${reportId}`);
  return data;
}

export async function fetchAIRecommendations(params: {
  agent_key?: string;
  festival_id?: number;
  status?: string;
}): Promise<AIRecommendationItem[]> {
  const { data } = await api.get<AIRecommendationItem[]>("/api/manager/ai/recommendations", { params });
  return data;
}

export async function acceptRecommendation(id: number): Promise<AIRecommendationItem> {
  const { data } = await api.post<AIRecommendationItem>(`/api/manager/ai/recommendations/${id}/accept`);
  return data;
}

export async function dismissRecommendation(id: number, reason?: string): Promise<AIRecommendationItem> {
  const { data } = await api.post<AIRecommendationItem>(`/api/manager/ai/recommendations/${id}/dismiss`, { reason });
  return data;
}

export async function toggleStockPlanDone(id: number, done: boolean): Promise<AIRecommendationItem> {
  const { data } = await api.patch<AIRecommendationItem>(`/api/manager/ai/recommendations/${id}/plan-done`, { done });
  return data;
}

export async function fetchStockPlan(): Promise<AIRecommendationItem[]> {
  const { data } = await api.get<AIRecommendationItem[]>("/api/manager/ai/stock-plan");
  return data;
}

export async function fetchFestivals(upcoming_only = false): Promise<FestivalItem[]> {
  const { data } = await api.get<FestivalItem[]>("/api/manager/ai/festivals", { params: { upcoming_only } });
  return data;
}

export async function createFestival(payload: {
  name: string;
  region: string;
  festival_date: string;
  prep_window_days: number;
  notes?: string;
}): Promise<FestivalItem> {
  const { data } = await api.post<FestivalItem>("/api/manager/ai/festivals", payload);
  return data;
}

export async function updateFestival(
  id: number,
  payload: Partial<{
    name: string;
    region: string;
    festival_date: string;
    prep_window_days: number;
    is_active: boolean;
    notes: string;
  }>
): Promise<FestivalItem> {
  const { data } = await api.put<FestivalItem>(`/api/manager/ai/festivals/${id}`, payload);
  return data;
}

export async function disableFestival(id: number): Promise<void> {
  await api.delete(`/api/manager/ai/festivals/${id}`);
}

export async function fetchFestivalTags(): Promise<FestivalTagItem[]> {
  const { data } = await api.get<FestivalTagItem[]>("/api/manager/ai/festival-tags");
  return data;
}

export async function createFestivalTags(payload: {
  festival_id?: number;
  festival_name: string;
  product_ids?: number[];
  category_ids?: number[];
}): Promise<{ created: number; festival_name: string }> {
  const { data } = await api.post("/api/manager/ai/festival-tags", payload);
  return data;
}

export async function deleteFestivalTag(id: number): Promise<void> {
  await api.delete(`/api/manager/ai/festival-tags/${id}`);
}

// --- Customer Insights & Public Storefront Rows ---
export interface CustomerAnalyticsResponse {
  total_orders: number;
  total_spent: number;
  monthly_spending: Array<{ month: string; label: string; spending: number; orders: number }>;
  category_spending: Array<{ category_name: string; amount: number; share_pct: number }>;
  most_bought: Array<{
    product_id: number;
    product_name: string;
    category_name: string;
    image_url: string | null;
    price: string;
    unit: string;
    times_bought: number;
    in_stock: boolean;
  }>;
  status_counts: Record<string, number>;
  since: string;
}

export async function fetchMyCustomerAnalytics(): Promise<CustomerAnalyticsResponse> {
  const { data } = await api.get<CustomerAnalyticsResponse>("/api/store/me/analytics");
  return data;
}

export async function fetchPopularThisWeek(): Promise<{ enabled: boolean; items: PublicProduct[] }> {
  const { data } = await api.get<{ enabled: boolean; items: PublicProduct[] }>("/api/store/popular-this-week");
  return data;
}

export async function fetchFestivalPicks(): Promise<{
  enabled: boolean;
  festival_name: string | null;
  items: PublicProduct[];
}> {
  const { data } = await api.get<{
    enabled: boolean;
    festival_name: string | null;
    items: PublicProduct[];
  }>("/api/store/festival-picks");
  return data;
}
