export type StockStatus = "in_stock" | "low_stock" | "out_of_stock";
export type FulfillmentType = "delivery" | "pickup";
export type OrderPaymentMethod = "online" | "cod";
export type OrderStatus =
  | "pending"
  | "confirmed"
  | "packing"
  | "packed"
  | "shipped"
  | "out_for_delivery"
  | "ready_for_pickup"
  | "delivered"
  | "completed"
  | "cancelled"
  | "refunded";

export interface PublicShopSummary {
  id: number;
  name: string;
  slug: string;
  city: string;
  state: string;
  logo_url: string | null;
  description: string | null;
}

export interface PublicShopDetail extends PublicShopSummary {
  phone: string;
  email: string | null;
  address_line1: string;
  address_line2: string | null;
  pincode: string;
  opening_hours: string | null;
}

export interface ShopProfile extends PublicShopDetail {
  gstin: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface PublicCategory {
  id: number;
  name: string;
  slug: string;
  description: string | null;
  product_count: number;
}

export interface PublicProduct {
  id: number;
  name: string;
  category_id: number;
  category_name: string;
  description: string | null;
  price: string;
  unit: string;
  image_url: string | null;
  stock_status: StockStatus;
}

export interface PublicProductDetail extends PublicProduct {
  related_products: PublicProduct[];
}

export interface CartItem {
  id: number;
  product_id: number;
  product_name: string;
  category_name: string;
  unit: string;
  image_url: string | null;
  unit_price: string;
  quantity: number;
  line_total: string;
  stock_status: StockStatus;
  max_orderable: number;
  exceeds_stock: boolean;
  price_changed: boolean;
}

export interface Cart {
  items: CartItem[];
  item_count: number;
  subtotal: string;
  delivery_fee: string;
  free_delivery_threshold: string;
  total_amount: string;
}

export interface Address {
  id: number;
  name: string;
  phone: string;
  line1: string;
  line2: string | null;
  city: string;
  state: string;
  pincode: string;
  is_default: boolean;
}

export interface OrderItem {
  id: number;
  product_id: number;
  product_name: string;
  unit: string;
  image_url: string | null;
  quantity: number;
  unit_price: string;
  line_total: string;
}

export interface OrderStatusEvent {
  status: OrderStatus;
  notes: string | null;
  created_at: string;
}

export interface OrderSummary {
  id: number;
  order_number: string;
  status: OrderStatus;
  fulfillment_type: FulfillmentType;
  payment_method: OrderPaymentMethod;
  payment_status: string | null;
  customer_name: string | null;
  item_count: number;
  total_amount: string;
  placed_at: string;
  refund_required: boolean;
}

export interface OrderDetail extends OrderSummary {
  subtotal: string;
  delivery_fee: string;
  shipping_address: string | null;
  notes: string | null;
  razorpay_order_id: string | null;
  payment_expires_at: string | null;
  can_cancel: boolean;
  items: OrderItem[];
  status_history: OrderStatusEvent[];
}

export interface RazorpayOrderInfo {
  order_id: number;
  order_number: string;
  razorpay_order_id: string;
  amount: number;
  currency: string;
  key_id: string;
}
