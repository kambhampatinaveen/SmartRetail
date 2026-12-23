import { api } from "@/lib/api";

export interface FestivalStockProductRow {
  product_id: number;
  product_name: string;
  category_id: number;
  category_name: string;
  units_sold_last_year: number;
  normal_units_equiv: number;
  demand_increase_pct: number;
  expected_demand: number;
  current_stock: number;
  min_stock: number;
  units_to_restock: number;
  is_tagged: boolean;
}

export interface FestivalStockAlertResult {
  festival_id: number;
  festival_name: string;
  festival_date: string;
  last_year_date: string | null;
  days_until: number;
  has_past_data: boolean;
  status_text: string;
  alert_message: string;
  llm_provider_used: string;
  window_start: string | null;
  window_end: string | null;
  products: FestivalStockProductRow[];
  tagged_product_ids: number[];
  tagged_category_ids: number[];
}

export interface CalendarFestival {
  id: number;
  name: string;
  festival_date: string;
  last_year_date: string | null;
  explicit_last_year_date: string | null;
  year: number;
  is_active: boolean;
  is_approximate: boolean;
  notes: string | null;
  days_until: number;
  product_ids: number[];
  category_ids: number[];
  product_names: string[];
  category_names: string[];
}

export interface CalendarFestivalPayload {
  name: string;
  festival_date: string;
  last_year_date?: string | null;
  is_active?: boolean;
  notes?: string | null;
  product_ids: number[];
  category_ids: number[];
}

export async function fetchActiveFestivalAlerts(
  withinDays = 10,
  refresh = false
): Promise<FestivalStockAlertResult[]> {
  const { data } = await api.get<FestivalStockAlertResult[]>(
    "/api/manager/festival-alerts/active",
    { params: { within_days: withinDays, refresh } }
  );
  return data;
}

export async function fetchCalendarFestivals(
  includePast = false
): Promise<CalendarFestival[]> {
  const { data } = await api.get<CalendarFestival[]>(
    "/api/manager/festival-alerts/festivals",
    { params: { include_past: includePast } }
  );
  return data;
}

export async function createCalendarFestival(
  payload: CalendarFestivalPayload
): Promise<CalendarFestival> {
  const { data } = await api.post<CalendarFestival>(
    "/api/manager/festival-alerts/festivals",
    payload
  );
  return data;
}

export async function updateCalendarFestival(
  festivalId: number,
  payload: Partial<CalendarFestivalPayload>
): Promise<CalendarFestival> {
  const { data } = await api.put<CalendarFestival>(
    `/api/manager/festival-alerts/festivals/${festivalId}`,
    payload
  );
  return data;
}

export async function fetchFestivalAnalysis(
  festivalId: number
): Promise<FestivalStockAlertResult> {
  const { data } = await api.get<FestivalStockAlertResult>(
    `/api/manager/festival-alerts/festivals/${festivalId}/analysis`
  );
  return data;
}
