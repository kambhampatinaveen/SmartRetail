import { api } from "@/lib/api";
import type { PaginatedResponse } from "@/types/manager";
import type {
  DailyHistoryData,
  EmployeeDashboardData,
  Invoice,
  POSPaymentMethod,
  POSProduct,
  ReturnSummary,
  SaleSummary,
  ScanImageResult,
} from "@/types/pos";

export function formatINR(value: string | number): string {
  const num = typeof value === "string" ? Number(value) : value;
  if (Number.isNaN(num)) return "₹0.00";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(num);
}

export async function lookupByBarcode(barcode: string): Promise<POSProduct> {
  const { data } = await api.get<POSProduct>(
    `/api/pos/products/barcode/${encodeURIComponent(barcode.trim())}`
  );
  return data;
}

export async function searchPOSProducts(query: string): Promise<POSProduct[]> {
  const { data } = await api.get<POSProduct[]>("/api/pos/products/search", {
    params: { q: query },
  });
  return data;
}

export async function submitCheckout(payload: {
  items: Array<{ product_id: number; quantity: number }>;
  payment_method: POSPaymentMethod;
  amount_received?: string;
  customer_name?: string;
  customer_phone?: string;
  idempotency_key: string;
}): Promise<Invoice> {
  const { data } = await api.post<Invoice>("/api/pos/checkout", payload, {
    headers: { "Idempotency-Key": payload.idempotency_key },
  });
  return data;
}

export async function fetchEmployeeDashboard(): Promise<EmployeeDashboardData> {
  const { data } = await api.get<EmployeeDashboardData>("/api/pos/dashboard");
  return data;
}

export async function fetchSalesHistory(params: {
  date_from?: string;
  date_to?: string;
  invoice_number?: string;
  page?: number;
  page_size?: number;
}): Promise<PaginatedResponse<SaleSummary>> {
  const { data } = await api.get<PaginatedResponse<SaleSummary>>("/api/pos/sales", {
    params,
  });
  return data;
}

export async function fetchInvoice(saleId: number): Promise<Invoice> {
  const { data } = await api.get<Invoice>(`/api/pos/sales/${saleId}/invoice`);
  return data;
}

export async function fetchInvoiceByNumber(invoiceNumber: string): Promise<Invoice> {
  const { data } = await api.get<Invoice>(
    `/api/pos/sales/by-invoice/${encodeURIComponent(invoiceNumber.trim())}`
  );
  return data;
}

export async function fetchEmployeeDailyHistory(): Promise<DailyHistoryData> {
  const { data } = await api.get<DailyHistoryData>("/api/pos/daily-history");
  return data;
}

export async function scanBarcodeImage(
  fileOrBlob: Blob | File,
  lookup = false
): Promise<ScanImageResult> {
  const formData = new FormData();
  const fileName =
    fileOrBlob instanceof File && fileOrBlob.name ? fileOrBlob.name : "frame.jpg";
  formData.append("file", fileOrBlob, fileName);
  const { data } = await api.post<ScanImageResult>("/api/pos/scan-image", formData, {
    params: lookup ? { lookup: true } : undefined,
    headers: { "Content-Type": "multipart/form-data" },
  });
  return data;
}

export async function submitReturn(
  saleId: number,
  payload: {
    items: Array<{ sale_item_id: number; quantity: number }>;
    reason: string;
  }
): Promise<ReturnSummary> {
  const { data } = await api.post<ReturnSummary>(
    `/api/pos/sales/${saleId}/return`,
    payload
  );
  return data;
}
