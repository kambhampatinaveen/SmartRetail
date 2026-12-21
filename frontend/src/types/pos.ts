export type POSPaymentMethod = "cash" | "upi" | "card";
export type SaleStatus = "completed" | "voided" | "refunded";

export interface POSProduct {
  id: number;
  name: string;
  barcode: string | null;
  category_name: string;
  unit: string;
  price: string;
  available_quantity: number;
  image_url: string | null;
}

export interface CartLine {
  product: POSProduct;
  quantity: number;
  addedKey: number;
}

export interface InvoiceItem {
  sale_item_id: number;
  product_id: number;
  product_name: string;
  barcode: string | null;
  unit: string;
  quantity: number;
  returned_quantity: number;
  returnable_quantity: number;
  unit_price: string;
  line_total: string;
}

export interface InvoicePayment {
  id: number;
  amount: string;
  currency: string;
  method: string;
  status: string;
  paid_at: string | null;
}

export interface Invoice {
  store_name: string;
  sale_id: number;
  invoice_number: string;
  sold_at: string;
  status: SaleStatus;
  cashier_id: number | null;
  cashier_name: string;
  customer_name: string | null;
  customer_phone: string | null;
  subtotal: string;
  discount_amount: string;
  tax_amount: string;
  total_amount: string;
  payment_method: POSPaymentMethod | null;
  amount_received: string | null;
  change_returned: string | null;
  total_refunded: string;
  items: InvoiceItem[];
  payments: InvoicePayment[];
}

export interface SaleSummary {
  id: number;
  invoice_number: string;
  sold_at: string;
  status: SaleStatus;
  cashier_id: number | null;
  cashier_name: string;
  customer_name: string | null;
  item_count: number;
  total_amount: string;
  payment_method: POSPaymentMethod | null;
  total_refunded: string;
}

export interface ReturnSummary {
  sale_id: number;
  invoice_number: string;
  sale_status: SaleStatus;
  refund_payment_id: number;
  refund_amount: string;
  reason: string;
  items: Array<{
    product_id: number;
    product_name: string;
    returned_quantity: number;
    unit_price: string;
    refund_amount: string;
  }>;
}

export interface LatestActivityItem {
  id: string;
  channel: "STORE" | "ONLINE";
  record_id: number;
  reference_number: string;
  timestamp: string;
  item_count: number;
  payment_method: string;
  status: string;
  total_amount: string;
  handled_by_me: boolean;
  customer_name?: string | null;
  fulfillment_type?: string | null;
}

export interface EmployeeDashboardData {
  today_sales_total: string;
  today_bill_count: number;
  recent_sales: SaleSummary[];
  date: string;
  timezone: string;
  my_store_sales_total: string;
  my_store_bill_count: number;
  online_orders_total: string;
  online_orders_count: number;
  items_sold_today: number;
  combined_sales_total: string;
  unpacked_orders_count: number;
  latest_activity: LatestActivityItem[];
}

export interface DailyHistoryProductSummary {
  product_id: number;
  product_name: string;
  quantity_sold: number;
  amount: string;
}

export interface DailyHistoryBillItem {
  product_id: number;
  product_name: string;
  quantity: number;
  returned_quantity: number;
  unit_price: string;
  line_total: string;
}

export interface DailyHistoryBillRow {
  sale_id: number;
  invoice_number: string;
  sold_at: string;
  payment_method: string;
  gross_total: string;
  refund_amount: string;
  net_total: string;
  item_count: number;
  status: string;
  items: DailyHistoryBillItem[];
}

export interface DailyHistoryOnlineOrderRow {
  order_id: number;
  order_number: string;
  placed_at: string;
  confirmed_at: string;
  customer_name: string;
  fulfillment_type: string;
  payment_method: string;
  payment_status: string;
  status: string;
  gross_total: string;
  refund_amount: string;
  net_total: string;
  item_count: number;
  handled_by_me: boolean;
  items: DailyHistoryBillItem[];
}

export interface DailyHistoryData {
  today_date: string;
  date: string;
  timezone: string;
  total_sold_today: string;
  bill_count: number;
  items_sold: number;
  refunds_today: string;
  product_summary: DailyHistoryProductSummary[];
  bills: DailyHistoryBillRow[];
  store: {
    total: string;
    bills: number;
    items: number;
    refunds: string;
    rows: DailyHistoryBillRow[];
    product_summary: DailyHistoryProductSummary[];
  };
  online: {
    total: string;
    orders: number;
    items: number;
    refunds: string;
    rows: DailyHistoryOnlineOrderRow[];
    product_summary: DailyHistoryProductSummary[];
  };
  combined: {
    total: string;
    count: number;
    items: number;
    refunds: string;
    product_summary: DailyHistoryProductSummary[];
  };
}

export interface ScanImageResult {
  engine: string;
  codes: Array<{ code: string; barcode_type: string }>;
  product: POSProduct | null;
  lookup_status: string | null;
}
