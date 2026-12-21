import { API_URL, api } from "@/lib/api";
import type { User } from "@/types/auth";
import type {
  CatalogImportPreviewResponse,
  CatalogImportSummaryResponse,
  CatalogProductItem,
  CatalogProductListResponse,
  CatalogShopStatus,
  Category,
  DashboardSummary,
  InventoryItem,
  InventoryListResponse,
  NotificationItem,
  NotificationListResponse,
  Product,
  ProductListResponse,
  ProductStatus,
  SalesHistoryResponse,
  Supplier,
  UnifiedBarcodeLookupResponse,
} from "@/types/manager";

export function resolveMediaUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  if (url.startsWith("http://") || url.startsWith("https://")) return url;
  return `${API_URL}${url.startsWith("/") ? "" : "/"}${url}`;
}

export function formatCurrency(value: string | number): string {
  const numeric = typeof value === "string" ? Number(value) : value;
  if (Number.isNaN(numeric)) return "₹0.00";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(numeric);
}

// Dashboard
export async function fetchDashboardSummary(): Promise<DashboardSummary> {
  const { data } = await api.get<DashboardSummary>("/api/dashboard/summary");
  return data;
}

// Categories
export async function fetchCategories(): Promise<Category[]> {
  const { data } = await api.get<Category[]>("/api/categories");
  return data;
}

export async function createCategory(payload: {
  name: string;
  description?: string;
  is_active?: boolean;
}): Promise<Category> {
  const { data } = await api.post<Category>("/api/categories", payload);
  return data;
}

export async function updateCategory(
  id: number,
  payload: { name?: string; description?: string | null; is_active?: boolean }
): Promise<Category> {
  const { data } = await api.put<Category>(`/api/categories/${id}`, payload);
  return data;
}

export async function deleteCategory(id: number): Promise<void> {
  await api.delete(`/api/categories/${id}`);
}

// Products
export async function fetchProducts(params: {
  search?: string;
  category_id?: number;
  status?: ProductStatus;
  page?: number;
  page_size?: number;
}): Promise<ProductListResponse> {
  const { data } = await api.get<ProductListResponse>("/api/products", {
    params,
  });
  return data;
}

export async function fetchProduct(id: number): Promise<Product> {
  const { data } = await api.get<Product>(`/api/products/${id}`);
  return data;
}

export async function createProduct(payload: {
  name: string;
  barcode?: string | null;
  no_barcode?: boolean;
  sku?: string;
  category_id: number;
  description?: string;
  price: string;
  purchase_price: string;
  image_url?: string | null;
  images?: Array<{ image_url: string; image_path?: string | null; position?: number }>;
  unit: string;
  min_stock: number;
  initial_stock: number;
  is_active?: boolean;
  catalog_product_id?: number | null;
  brand?: string | null;
  size_label?: string | null;
  suggested_price?: string | null;
  suggested_purchase_price?: string | null;
  lookup_source?: "catalog" | "external" | "not_found" | "none" | null;
  idempotency_key?: string;
}): Promise<Product> {
  const { data } = await api.post<Product>("/api/products", payload);
  return data;
}

// Multi-barcode linking (manager only)
export async function linkProductBarcode(
  productId: number,
  barcode: string,
  barcodeType?: string
): Promise<{ id: number; barcode: string; barcode_type: string; is_primary: boolean }> {
  const { data } = await api.post(`/api/products/${productId}/barcodes`, {
    barcode,
    barcode_type: barcodeType,
  });
  return data;
}

export async function unlinkProductBarcode(
  productId: number,
  barcodeId: number
): Promise<void> {
  await api.delete(`/api/products/${productId}/barcodes/${barcodeId}`);
}

export async function linkCatalogBarcode(
  entryId: number,
  barcode: string,
  barcodeType?: string
): Promise<{ id: number; barcode: string; barcode_type: string; is_internal: boolean }> {
  const { data } = await api.post(`/api/product-catalog/${entryId}/barcodes`, {
    barcode,
    barcode_type: barcodeType,
  });
  return data;
}

export async function unlinkCatalogBarcode(
  entryId: number,
  barcodeId: number
): Promise<void> {
  await api.delete(`/api/product-catalog/${entryId}/barcodes/${barcodeId}`);
}

export async function lookupBarcodeUnified(
  barcode: string
): Promise<UnifiedBarcodeLookupResponse> {
  const { data } = await api.get<UnifiedBarcodeLookupResponse>(
    `/api/products/lookup-barcode/${encodeURIComponent(barcode)}`
  );
  return data;
}

// Reference Product Catalog
export async function fetchCatalogProducts(params: {
  search?: string;
  category_id?: number;
  shop_status?: "all" | CatalogShopStatus;
  page?: number;
  page_size?: number;
}): Promise<CatalogProductListResponse> {
  const { data } = await api.get<CatalogProductListResponse>("/api/product-catalog", {
    params,
  });
  return data;
}

export async function updateCatalogProduct(
  id: number,
  payload: {
    name?: string;
    barcode?: string;
    brand?: string | null;
    size_label?: string | null;
    category_hint?: string | null;
    suggested_category_id?: number | null;
    image_url?: string | null;
    description?: string | null;
    suggested_price?: string | null;
    is_verified?: boolean;
    source_note?: string | null;
  }
): Promise<CatalogProductItem> {
  const { data } = await api.put<CatalogProductItem>(
    `/api/product-catalog/${id}`,
    payload
  );
  return data;
}

export async function deleteCatalogProduct(id: number): Promise<void> {
  await api.delete(`/api/product-catalog/${id}`);
}

export async function previewCatalogImport(
  file: File
): Promise<CatalogImportPreviewResponse> {
  const formData = new FormData();
  formData.append("file", file);
  const { data } = await api.post<CatalogImportPreviewResponse>(
    "/api/product-catalog/import/preview",
    formData,
    { headers: { "Content-Type": "multipart/form-data" } }
  );
  return data;
}

export async function importCatalogDataset(
  file: File,
  mapping: Record<string, string | null>,
  overwriteVerified: boolean
): Promise<CatalogImportSummaryResponse> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("mapping", JSON.stringify(mapping));
  formData.append("overwrite_verified", String(overwriteVerified));
  const { data } = await api.post<CatalogImportSummaryResponse>(
    "/api/product-catalog/import",
    formData,
    { headers: { "Content-Type": "multipart/form-data" } }
  );
  return data;
}

export async function updateProduct(
  id: number,
  payload: {
    name?: string;
    barcode?: string | null;
    sku?: string | null;
    category_id?: number;
    description?: string | null;
    price?: string;
    purchase_price?: string;
    image_url?: string | null;
    images?: Array<{ image_url: string; image_path?: string | null; position?: number }>;
    unit?: string;
    min_stock?: number;
    is_active?: boolean;
  }
): Promise<Product> {
  const { data } = await api.put<Product>(`/api/products/${id}`, payload);
  return data;
}

export async function moveProductToPast(id: number): Promise<Product> {
  const { data } = await api.delete<Product>(`/api/products/${id}`);
  return data;
}

export async function uploadProductImage(file: File): Promise<string> {
  const res = await uploadProductImageWithPath(file);
  return res.image_url;
}

export async function uploadProductImageWithPath(
  file: File
): Promise<{ image_url: string; image_path: string | null }> {
  const formData = new FormData();
  formData.append("file", file);
  const { data } = await api.post<{ image_url: string; image_path?: string | null }>(
    "/api/products/upload-image",
    formData,
    {
      headers: { "Content-Type": "multipart/form-data" },
    }
  );
  return { image_url: data.image_url, image_path: data.image_path ?? null };
}

export async function deleteUploadedProductImage(imagePath: string): Promise<void> {
  await api.delete("/api/products/uploaded-image", { params: { image_path: imagePath } });
}

// Inventory
export async function fetchInventory(params: {
  search?: string;
  category_id?: number;
  status?: "all" | "low_stock" | "out_of_stock" | "in_stock";
  page?: number;
  page_size?: number;
}): Promise<InventoryListResponse> {
  const { data } = await api.get<InventoryListResponse>("/api/inventory", {
    params,
  });
  return data;
}

export async function addStock(
  productId: number,
  payload: {
    quantity: number;
    min_stock?: number;
    batch_number?: string;
    expiry_date?: string;
    unit_cost?: string;
    supplier_id?: number;
    reason: string;
  }
): Promise<InventoryItem> {
  const { data } = await api.post<InventoryItem>(
    `/api/inventory/${productId}/add-stock`,
    payload
  );
  return data;
}

export async function adjustStock(
  productId: number,
  payload: { quantity_change: number; reason: string }
): Promise<InventoryItem> {
  const { data } = await api.post<InventoryItem>(
    `/api/inventory/${productId}/adjust`,
    payload
  );
  return data;
}

export async function updateMinStock(
  productId: number,
  minStock: number
): Promise<InventoryItem> {
  const { data } = await api.patch<InventoryItem>(
    `/api/inventory/${productId}/min-stock`,
    { min_stock: minStock }
  );
  return data;
}

// Notifications
export async function fetchNotifications(params: {
  filter?:
    | "all"
    | "unread"
    | "low_stock"
    | "out_of_stock"
    | "past_product"
    | "weekly_report"
    | "festival_alert"
    | "stock_plan_due";
  page?: number;
  page_size?: number;
}): Promise<NotificationListResponse> {
  const { data } = await api.get<NotificationListResponse>(
    "/api/manager/notifications",
    { params }
  );
  return data;
}

export async function fetchUnreadNotificationsCount(): Promise<number> {
  const { data } = await api.get<{ unread_count: number }>(
    "/api/manager/notifications/unread-count"
  );
  return data.unread_count;
}

export async function markNotificationRead(id: number): Promise<NotificationItem> {
  const { data } = await api.post<NotificationItem>(
    `/api/manager/notifications/${id}/mark-read`
  );
  return data;
}

export async function markAllNotificationsRead(): Promise<{
  updated_count: number;
  unread_count: number;
}> {
  const { data } = await api.post<{ updated_count: number; unread_count: number }>(
    "/api/manager/notifications/mark-all-read"
  );
  return data;
}

// Sales History
export async function fetchSalesHistory(params: {
  from?: string;
  to?: string;
  channel?: "all" | "store" | "online";
  search?: string;
  page?: number;
  page_size?: number;
}): Promise<SalesHistoryResponse> {
  const { data } = await api.get<SalesHistoryResponse>(
    "/api/manager/sales-history",
    { params }
  );
  return data;
}

export async function downloadSalesHistoryCsv(params: {
  from?: string;
  to?: string;
  channel?: "all" | "store" | "online";
  search?: string;
}): Promise<void> {
  const response = await api.get<Blob>("/api/manager/sales-history/export-csv", {
    params,
    responseType: "blob",
  });
  const blobUrl = window.URL.createObjectURL(response.data);
  const link = document.createElement("a");
  link.href = blobUrl;
  link.download = `sales-history-${params.from ?? "today"}-to-${params.to ?? params.from ?? "today"}.csv`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(blobUrl);
}

// Employees
export async function fetchEmployees(params?: {
  search?: string;
  is_active?: boolean;
}): Promise<User[]> {
  const { data } = await api.get<User[]>("/api/employees", { params });
  return data;
}

export async function createEmployee(payload: {
  full_name: string;
  email: string;
  password: string;
  phone: string;
}): Promise<User> {
  const { data } = await api.post<User>("/api/employees", payload);
  return data;
}

export async function resetEmployeePassword(
  id: number,
  temporaryPassword: string
): Promise<User> {
  const { data } = await api.post<User>(`/api/employees/${id}/reset-password`, {
    temporary_password: temporaryPassword,
  });
  return data;
}

export async function resendEmployeeInvite(
  id: number
): Promise<User & { temporary_password: string }> {
  const { data } = await api.post<User & { temporary_password: string }>(
    `/api/employees/${id}/resend-invite`
  );
  return data;
}

export async function updateEmployee(
  id: number,
  payload: { name?: string; email?: string; phone?: string | null; password?: string }
): Promise<User> {
  const { data } = await api.put<User>(`/api/employees/${id}`, payload);
  return data;
}

export async function setEmployeeStatus(
  id: number,
  isActive: boolean
): Promise<User> {
  const { data } = await api.patch<User>(`/api/employees/${id}/status`, {
    is_active: isActive,
  });
  return data;
}

// Suppliers
export async function fetchSuppliers(): Promise<Supplier[]> {
  const { data } = await api.get<Supplier[]>("/api/suppliers");
  return data;
}

export async function createSupplier(payload: {
  name: string;
  contact_name?: string;
  email?: string;
  phone?: string;
  address?: string;
  products_supplied?: string;
  delivery_time_days?: number;
  is_active?: boolean;
}): Promise<Supplier> {
  const { data } = await api.post<Supplier>("/api/suppliers", payload);
  return data;
}

export async function updateSupplier(
  id: number,
  payload: {
    name?: string;
    contact_name?: string | null;
    email?: string | null;
    phone?: string | null;
    address?: string | null;
    products_supplied?: string | null;
    delivery_time_days?: number | null;
    is_active?: boolean;
  }
): Promise<Supplier> {
  const { data } = await api.put<Supplier>(`/api/suppliers/${id}`, payload);
  return data;
}

export async function deleteSupplier(id: number): Promise<void> {
  await api.delete(`/api/suppliers/${id}`);
}
