export type ProductStatus = "active" | "past";
export type StockStatusType = "in_stock" | "low_stock" | "out_of_stock";

export interface Category {
  id: number;
  name: string;
  slug: string;
  description: string | null;
  parent_id: number | null;
  is_active: boolean;
  product_count: number;
  created_at: string;
  updated_at: string;
}

export interface ProductTableItem {
  id: number;
  name: string;
  category_id: number;
  category_name: string;
  price: string;
  status: ProductStatus;
  past_since: string | null;
}

export interface BarcodeEntry {
  id: number;
  barcode: string;
  barcode_type: string;
  is_primary?: boolean;
  is_internal?: boolean;
}

export interface ProductImageItem {
  id?: number;
  product_id?: number;
  image_url: string;
  image_path?: string | null;
  position: number;
  created_at?: string;
}

export interface Product {
  id: number;
  name: string;
  barcode: string | null;
  barcodes?: BarcodeEntry[];
  catalog_product_id?: number | null;
  sku: string | null;
  category_id: number;
  category_name: string;
  description: string | null;
  price: string;
  purchase_price: string;
  margin_amount: string;
  margin_percent: string;
  image_url: string | null;
  images?: ProductImageItem[];
  unit: string;
  min_stock: number;
  available_quantity: number;
  reserved_quantity: number;
  is_low_stock: boolean;
  is_active: boolean;
  status: ProductStatus;
  past_since: string | null;
  out_of_stock_since: string | null;
  created_by_user_id?: number | null;
  created_by_name?: string | null;
  created_at: string;
  updated_at: string;
}

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface ProductListResponse extends PaginatedResponse<ProductTableItem> {
  active_count: number;
  past_count: number;
  catalog_count?: number;
}

export interface InventoryItem {
  product_id: number;
  product_name: string;
  barcode: string | null;
  category_id: number;
  category_name: string;
  unit: string;
  price: string;
  purchase_price: string;
  available_quantity: number;
  reserved_quantity: number;
  sellable_quantity: number;
  min_stock: number;
  stock_status: StockStatusType;
  is_low_stock: boolean;
  is_active: boolean;
  product_status: ProductStatus;
  out_of_stock_since: string | null;
  days_until_past: number | null;
  batch_count: number;
  next_expiry_date: string | null;
  updated_at: string;
}

export interface InventoryListResponse extends PaginatedResponse<InventoryItem> {
  total_in_inventory: number;
  low_stock_count: number;
  out_of_stock_count: number;
}

export type StockMovementType =
  | "purchase_in"
  | "sale_out"
  | "order_reserve"
  | "order_release"
  | "order_fulfill"
  | "return_in"
  | "adjustment"
  | "expired_out";

export interface StockMovement {
  id: number;
  product_id: number;
  product_name: string;
  barcode: string;
  batch_id: number | null;
  batch_number: string | null;
  movement_type: StockMovementType;
  quantity_change: number;
  performed_by_id: number | null;
  performed_by_name: string | null;
  notes: string | null;
  reference_type: string | null;
  created_at: string;
}

export interface Supplier {
  id: number;
  name: string;
  contact_name: string | null;
  email: string | null;
  phone: string | null;
  address: string | null;
  products_supplied: string | null;
  delivery_time_days: number | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface DashboardSummary {
  total_products: number;
  active_products: number;
  low_stock_count: number;
  out_of_stock_count: number;
  past_products_count: number;
  total_stock_value: string;
  total_employees: number;
  active_employees: number;
  total_suppliers: number;
  sales_today: string;
  revenue_this_month: string;
  orders_pending: number;
  low_stock_items: InventoryItem[];
}

export type AlertType =
  | "low_stock"
  | "out_of_stock"
  | "past_product"
  | "expiring_soon"
  | "expired"
  | "overstock"
  | "anomaly"
  | "system"
  | "weekly_report"
  | "festival_alert"
  | "stock_plan_due";

export interface NotificationItem {
  id: number;
  alert_type: AlertType;
  severity: "info" | "warning" | "critical";
  title: string;
  message: string;
  product_id: number | null;
  product_name: string | null;
  is_read: boolean;
  is_resolved: boolean;
  resolved_at: string | null;
  created_at: string;
}

export interface NotificationListResponse extends PaginatedResponse<NotificationItem> {
  unread_count: number;
}

export interface SalesHistoryLineItem {
  product_id: number;
  product_name: string;
  quantity: number;
  unit_price: string;
  line_total: string;
  returned_quantity: number;
}

export interface SalesHistoryRow {
  id: string;
  record_id: number;
  sold_at: string;
  reference_number: string;
  channel: "STORE" | "ONLINE";
  party_name: string;
  item_count: number;
  payment_method: string;
  gross_total: string;
  refund_amount: string;
  net_total: string;
  status: string;
  items: SalesHistoryLineItem[];
}

export interface TopProductRow {
  product_id: number;
  product_name: string;
  quantity_sold: number;
  revenue: string;
}

export interface SalesHistorySummary {
  date_from: string;
  date_to: string;
  timezone: string;
  total_sales_amount: string;
  total_bills_and_orders: number;
  total_items_sold: number;
  store_sales_amount: string;
  store_bills_count: number;
  online_sales_amount: string;
  online_orders_count: number;
  refunds_amount: string;
}

export interface SalesHistoryResponse extends PaginatedResponse<SalesHistoryRow> {
  summary: SalesHistorySummary;
  top_products: TopProductRow[];
}

export type CatalogSource = "import" | "external_api" | "manual";
export type CatalogShopStatus = "in_shop" | "past" | "not_stocked";

export interface CatalogProductItem {
  id: number;
  barcode: string;
  name: string;
  brand: string | null;
  size_label: string | null;
  category_hint: string | null;
  suggested_category_id: number | null;
  suggested_category_name: string | null;
  image_url: string | null;
  description: string | null;
  suggested_price: string | null;
  suggested_purchase_price?: string | null;
  extra_data?: Record<string, string> | null;
  barcodes?: BarcodeEntry[];
  source: CatalogSource;
  is_verified: boolean;
  source_note: string | null;
  created_by: number | null;
  shop_status: CatalogShopStatus;
  shop_product_id: number | null;
  shop_product_name: string | null;
  shop_stock: number | null;
  created_at: string;
  updated_at: string;
}

export interface CatalogProductListResponse extends PaginatedResponse<CatalogProductItem> {
  total_in_catalog: number;
  in_shop_count: number;
  past_count: number;
  not_stocked_count: number;
}

export interface ShopProductMatch {
  id: number;
  name: string;
  barcode: string | null;
  status: ProductStatus;
  available_quantity: number;
  reserved_quantity: number;
  sellable_quantity: number;
  price: string;
  category_id: number;
  category_name: string;
  image_url: string | null;
  min_stock: number;
}

export interface ExternalProductPreview {
  barcode: string;
  provider: string;
  name: string;
  brand: string | null;
  size_label: string | null;
  category_hint: string | null;
  suggested_category_id: number | null;
  suggested_category_name: string | null;
  image_url: string | null;
  description: string | null;
  suggested_price: string | null;
  unverified: boolean;
}

export interface UnifiedBarcodeLookupResponse {
  source: "shop" | "catalog" | "external" | "not_found";
  barcode: string;
  shop_product: ShopProductMatch | null;
  catalog_product: CatalogProductItem | null;
  external_product: ExternalProductPreview | null;
  message: string;
}

export interface CatalogImportPreviewResponse {
  filename: string;
  total_rows_estimate: number;
  headers: string[];
  sample_rows: Array<Record<string, string>>;
  suggested_mapping: Record<string, string | null>;
}

export interface CatalogImportProblemRow {
  row_number: number;
  barcode: string;
  name: string;
  severity: "error" | "warning";
  reason: string;
}

export interface CatalogImportSummaryResponse {
  rows_read: number;
  inserted: number;
  updated: number;
  skipped: number;
  invalid: number;
  warnings: number;
  problem_rows: CatalogImportProblemRow[];
  error_csv: string;
}
