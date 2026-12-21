import { api } from "@/lib/api";

export interface AIIntelligenceSummary {
  label: string;
  analysis_as_of: string;
  model_scores: {
    mae: number;
    rmse: number;
    wape: number;
    wape_display: string;
  };
  llm_status: {
    provider: string;
    configured: boolean;
    model: string | null;
    label: string;
  };
  history_stats: {
    date_from: string;
    date_to: string;
    days: number;
    products: number;
    total_units_sold: number;
  };
  forecast_stats: {
    next_7_days_units: number;
    next_30_days_units: number;
    forecast_start: string;
    forecast_end: string;
  };
  reorder_needed_count: number;
  alerts_count: number;
  alerts: Array<{
    key: string;
    severity: "critical" | "warning" | "info";
    type: string;
    title: string;
    message: string;
    product_code: string;
    suggested_qty: number | null;
  }>;
  top_forecast_7d: Array<{
    product_id: string;
    product_name: string;
    category: string;
    predicted_units_7d: number;
  }>;
  real_today_sales: {
    date: string;
    total_amount: number;
    bills_and_orders: number;
    items_sold: number;
  };
}

export interface ForecastResponse {
  label: string;
  analysis_as_of: string;
  days: number;
  selected_product: string;
  total_predicted_units: number;
  avg_daily_predicted: number;
  products: Array<{ product_id: string; product_name: string; category: string }>;
  chart: Array<{ date: string; actual: number | null; predicted: number | null }>;
  rows: Array<{
    date: string;
    product_id: string;
    product_name: string;
    category: string;
    supplier_lead_time_days: number;
    predicted_units_sold: number;
  }>;
}

export interface ReorderItem {
  product_code: string;
  db_product_id: number | null;
  product_name: string;
  category: string;
  supplier_lead_time_days: number;
  avg_daily_forecast: number;
  demand_during_lead_time: number;
  safety_stock: number;
  current_stock: number;
  days_of_cover: number;
  suggested_reorder_qty: number;
  priority: "HIGH" | "MEDIUM" | "OK";
  reason: string;
}

export interface ReorderResponse {
  label: string;
  analysis_as_of: string;
  safety_buffer_pct: number;
  formula: string;
  needs_reorder_count: number;
  total_products: number;
  items: ReorderItem[];
}

export interface AINotificationItem {
  id: number;
  title: string;
  message: string;
  severity: string;
  alert_type: string;
  is_read: boolean;
  is_resolved: boolean;
  created_at: string | null;
}

export interface AINotificationsResponse {
  label: string;
  created?: number | null;
  total: number;
  unread_count: number;
  items: AINotificationItem[];
}

export interface SalesCalendarEvent {
  festival_name: string;
  total_units_2023_2025: number;
  observed_days: number;
  avg_daily_units: number;
  baseline_daily_units: number;
  uplift_multiplier: number;
  observed_windows: Array<{
    year: number;
    start_date: string;
    end_date: string;
    days: number;
    units_sold: number;
  }>;
  top_products: Array<{
    product_id: string;
    product_name: string;
    category: string;
    units_sold: number;
  }>;
}

export interface SalesCalendarResponse {
  label: string;
  analysis_as_of: string;
  note: string;
  baseline_daily_store_units: number;
  events: SalesCalendarEvent[];
}

export interface ChatResponse {
  question: string;
  answer: string;
  provider_used: string;
  label: string;
  analysis_as_of: string;
}

export interface VerifyCsvResponse {
  available: boolean;
  total_rows?: number;
  within_0_01?: number;
  max_abs_diff?: number;
  mean_abs_diff?: number;
  passed?: boolean;
}

const BASE = "/api/manager/ai-intelligence";

export async function fetchAISummary(): Promise<AIIntelligenceSummary> {
  const { data } = await api.get<AIIntelligenceSummary>(`${BASE}/summary`);
  return data;
}

export async function fetchAIForecasts(days: 7 | 30, productId = "ALL"): Promise<ForecastResponse> {
  const { data } = await api.get<ForecastResponse>(`${BASE}/forecasts`, {
    params: { days, product_id: productId },
  });
  return data;
}

export async function fetchAIReorder(safetyPct = 25): Promise<ReorderResponse> {
  const { data } = await api.get<ReorderResponse>(`${BASE}/reorder`, {
    params: { safety_pct: safetyPct },
  });
  return data;
}

export async function fetchAINotifications(): Promise<AINotificationsResponse> {
  const { data } = await api.get<AINotificationsResponse>(`${BASE}/notifications`);
  return data;
}

export async function syncAINotifications(): Promise<AINotificationsResponse> {
  const { data } = await api.post<AINotificationsResponse>(`${BASE}/notifications/sync`);
  return data;
}

export async function fetchAISalesCalendar(): Promise<SalesCalendarResponse> {
  const { data } = await api.get<SalesCalendarResponse>(`${BASE}/sales-calendar`);
  return data;
}

export async function askAIChatbot(question: string): Promise<ChatResponse> {
  const { data } = await api.post<ChatResponse>(`${BASE}/chat`, { question });
  return data;
}

export async function fetchVerifyCsv(): Promise<VerifyCsvResponse> {
  const { data } = await api.get<VerifyCsvResponse>(`${BASE}/verify-csv`);
  return data;
}
