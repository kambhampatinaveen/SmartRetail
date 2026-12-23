import { api } from "@/lib/api";
import type { PaginatedResponse } from "@/types/manager";
import type {
  Address,
  Cart,
  CustomerProfile,
  CustomerProfileUpdatePayload,
  FulfillmentType,
  OrderDetail,
  OrderPaymentMethod,
  OrderStatus,
  OrderSummary,
  PublicCategory,
  PublicProduct,
  PublicProductDetail,
  PublicShopDetail,
  RazorpayOrderInfo,
  ReturnRequest,
  ShopProfile,
} from "@/types/shop";

// Single-store public info
export async function fetchStoreInfo(): Promise<PublicShopDetail> {
  const { data } = await api.get<PublicShopDetail>("/api/store");
  return data;
}

// Single-store public catalog (no slug in URL)
export async function fetchPublicCategories(): Promise<PublicCategory[]> {
  const { data } = await api.get<PublicCategory[]>("/api/store/categories");
  return data;
}

export async function fetchPublicProducts(params: {
  search?: string;
  category_id?: number;
  min_price?: number;
  max_price?: number;
  in_stock_only?: boolean;
  sort?: "popular" | "price_asc" | "price_desc" | "newest";
  page?: number;
  page_size?: number;
}): Promise<PaginatedResponse<PublicProduct>> {
  const { data } = await api.get<PaginatedResponse<PublicProduct>>(
    "/api/store/products",
    { params }
  );
  return data;
}

export async function fetchPublicProduct(id: number): Promise<PublicProductDetail> {
  const { data } = await api.get<PublicProductDetail>(`/api/store/products/${id}`);
  return data;
}

// Manager Shop Profile
export async function fetchMyShopProfile(): Promise<ShopProfile> {
  const { data } = await api.get<ShopProfile>("/api/shop");
  return data;
}

export async function updateMyShopProfile(
  payload: Partial<
    Omit<ShopProfile, "id" | "slug" | "is_active" | "created_at" | "updated_at">
  >
): Promise<ShopProfile> {
  const { data } = await api.put<ShopProfile>("/api/shop", payload);
  return data;
}

export async function uploadShopLogo(file: File): Promise<string> {
  const formData = new FormData();
  formData.append("file", file);
  const { data } = await api.post<{ image_url: string }>(
    "/api/shop/logo",
    formData,
    { headers: { "Content-Type": "multipart/form-data" } }
  );
  return data.image_url;
}

// Cart (customer only, single store)
export async function fetchCart(): Promise<Cart> {
  const { data } = await api.get<Cart>("/api/store/cart");
  return data;
}

export async function addCartItem(productId: number, quantity = 1): Promise<Cart> {
  const { data } = await api.post<Cart>("/api/store/cart/items", {
    product_id: productId,
    quantity,
  });
  return data;
}

export async function updateCartItem(itemId: number, quantity: number): Promise<Cart> {
  const { data } = await api.put<Cart>(`/api/store/cart/items/${itemId}`, { quantity });
  return data;
}

export async function removeCartItem(itemId: number): Promise<Cart> {
  const { data } = await api.delete<Cart>(`/api/store/cart/items/${itemId}`);
  return data;
}

export async function clearCartApi(): Promise<Cart> {
  const { data } = await api.delete<Cart>("/api/store/cart");
  return data;
}

// Customer Profile (GET/PUT /api/customer/profile)
export async function fetchCustomerProfile(): Promise<CustomerProfile> {
  const { data } = await api.get<CustomerProfile>("/api/customer/profile");
  return data;
}

export async function updateCustomerProfile(
  payload: CustomerProfileUpdatePayload
): Promise<CustomerProfile> {
  const { data } = await api.put<CustomerProfile>("/api/customer/profile", payload);
  return data;
}

// Addresses
export async function fetchAddresses(): Promise<Address[]> {
  const { data } = await api.get<Address[]>("/api/addresses");
  return data;
}

export async function createAddress(payload: Omit<Address, "id">): Promise<Address> {
  const { data } = await api.post<Address>("/api/addresses", payload);
  return data;
}

export async function updateAddress(
  id: number,
  payload: Partial<Omit<Address, "id">>
): Promise<Address> {
  const { data } = await api.put<Address>(`/api/addresses/${id}`, payload);
  return data;
}

export async function deleteAddress(id: number): Promise<void> {
  await api.delete(`/api/addresses/${id}`);
}

// Customer Orders & Razorpay (single store)
export async function checkoutOrder(payload: {
  fulfillment_type: FulfillmentType;
  address_id?: number;
  payment_method: OrderPaymentMethod;
  notes?: string;
}): Promise<OrderDetail> {
  const { data } = await api.post<OrderDetail>("/api/store/orders/checkout", payload);
  return data;
}

export async function createRazorpayPayment(
  orderId: number
): Promise<RazorpayOrderInfo> {
  const { data } = await api.post<RazorpayOrderInfo>(
    `/api/store/orders/${orderId}/create-payment`
  );
  return data;
}

export async function verifyRazorpayPayment(
  orderId: number,
  payload: {
    razorpay_order_id: string;
    razorpay_payment_id: string;
    razorpay_signature: string;
  }
): Promise<OrderDetail> {
  const { data } = await api.post<OrderDetail>(
    `/api/store/orders/${orderId}/verify-payment`,
    payload
  );
  return data;
}

export async function fetchCustomerOrders(
  page = 1,
  pageSize = 10
): Promise<PaginatedResponse<OrderSummary>> {
  const { data } = await api.get<PaginatedResponse<OrderSummary>>(
    "/api/store/orders",
    { params: { page, page_size: pageSize } }
  );
  return data;
}

export async function fetchCustomerOrder(orderId: number): Promise<OrderDetail> {
  const { data } = await api.get<OrderDetail>(`/api/store/orders/${orderId}`);
  return data;
}

export async function cancelCustomerOrder(
  orderId: number,
  reason: string
): Promise<OrderDetail> {
  const { data } = await api.post<OrderDetail>(
    `/api/store/orders/${orderId}/cancel`,
    { reason }
  );
  return data;
}

export async function fetchCustomerOrderReturns(
  orderId: number
): Promise<ReturnRequest[]> {
  const { data } = await api.get<ReturnRequest[]>(
    `/api/store/orders/${orderId}/returns`
  );
  return data;
}

export async function createCustomerReturnRequest(
  orderId: number,
  payload: { items: Array<{ order_item_id: number; quantity: number }>; reason: string }
): Promise<ReturnRequest> {
  const { data } = await api.post<ReturnRequest>(
    `/api/store/orders/${orderId}/returns`,
    payload
  );
  return data;
}

export async function fetchStaffReturns(status?: string): Promise<ReturnRequest[]> {
  const { data } = await api.get<ReturnRequest[]>("/api/staff/returns", {
    params: status ? { status } : undefined,
  });
  return data;
}

export async function confirmStaffReturn(
  returnId: number,
  items: Array<{ return_item_id: number; is_sellable: boolean }>
): Promise<ReturnRequest> {
  const { data } = await api.post<ReturnRequest>(
    `/api/staff/returns/${returnId}/confirm`,
    { items }
  );
  return data;
}

export async function rejectStaffReturn(
  returnId: number,
  rejection_reason: string
): Promise<ReturnRequest> {
  const { data } = await api.post<ReturnRequest>(
    `/api/staff/returns/${returnId}/reject`,
    { rejection_reason }
  );
  return data;
}

// Staff Orders (employee & manager)
export async function fetchUnpackedOrdersCount(): Promise<number> {
  const { data } = await api.get<{ unpacked_count: number }>(
    "/api/staff/orders/unpacked-count"
  );
  return data.unpacked_count;
}

export async function fetchStaffOrders(params: {
  status?: OrderStatus;
  search?: string;
  page?: number;
  page_size?: number;
}): Promise<PaginatedResponse<OrderSummary>> {
  const { data } = await api.get<PaginatedResponse<OrderSummary>>(
    "/api/staff/orders",
    { params }
  );
  return data;
}

export async function fetchStaffOrder(orderId: number): Promise<OrderDetail> {
  const { data } = await api.get<OrderDetail>(`/api/staff/orders/${orderId}`);
  return data;
}

export async function updateStaffOrderStatus(
  orderId: number,
  status: OrderStatus,
  notes?: string
): Promise<OrderDetail> {
  const { data } = await api.patch<OrderDetail>(
    `/api/staff/orders/${orderId}/status`,
    { status, notes }
  );
  return data;
}

export function formatOrderStatus(status: string): string {
  if (status === "packing") return "Preparing";
  if (status === "packed") return "Ready";
  if (status === "ready_for_pickup") return "Ready for Pickup";
  return status.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export interface StaffOrderNotification {
  id: number;
  order_id: number | null;
  title: string;
  message: string;
  is_read: boolean;
  created_at: string;
}

export async function fetchStaffNotifications(): Promise<{
  unread_count: number;
  items: StaffOrderNotification[];
}> {
  const { data } = await api.get("/api/staff/notifications");
  return data;
}

export async function markStaffNotificationRead(id: number): Promise<void> {
  await api.post(`/api/staff/notifications/${id}/read`);
}

export async function markAllStaffNotificationsRead(): Promise<void> {
  await api.post("/api/staff/notifications/mark-all-read");
}

export async function fetchNotifyMeStatus(productId: number): Promise<boolean> {
  const { data } = await api.get<{ notify_requested: boolean }>(
    `/api/store/products/${productId}/notify-me`
  );
  return data.notify_requested;
}

export async function requestNotifyMe(
  productId: number
): Promise<{ notify_requested: boolean; message: string }> {
  const { data } = await api.post<{ notify_requested: boolean; message: string }>(
    `/api/store/products/${productId}/notify-me`
  );
  return data;
}

export function stockBadgeMeta(status: "in_stock" | "low_stock" | "out_of_stock"): {
  label: string;
  className: string;
} {
  if (status === "out_of_stock") {
    return {
      label: "Product unavailable",
      className: "border-[#d9dbe0] text-[#6b6f78] bg-[#f7f8fa]",
    };
  }
  if (status === "low_stock") {
    return {
      label: "Low stock",
      className: "border-[#2f63ff] text-[#2f63ff] bg-[#eef2ff]",
    };
  }
  return {
    label: "In stock",
    className: "border-[#d9dbe0] text-[#111111] bg-white",
  };
}
