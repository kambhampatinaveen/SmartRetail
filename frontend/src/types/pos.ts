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

export interface EmployeeDashboardData {
  today_sales_total: string;
  today_bill_count: number;
  recent_sales: SaleSummary[];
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

export interface DailyHistoryData {
  today_date: string;
  timezone: string;
  total_sold_today: string;
  bill_count: number;
  items_sold: number;
  refunds_today: string;
  product_summary: DailyHistoryProductSummary[];
  bills: DailyHistoryBillRow[];
}

export interface ScanImageResult {
  engine: string;
  codes: Array<{ code: string; barcode_type: string }>;
  product: POSProduct | null;
  lookup_status: string | null;
}
