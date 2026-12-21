from datetime import datetime
from decimal import Decimal
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import OrderStatus, PaymentStatus

StockStatus = Literal["in_stock", "low_stock", "out_of_stock"]
FulfillmentType = Literal["delivery", "pickup"]
OrderPaymentMethod = Literal["online", "cod"]


class PublicCategoryResponse(BaseModel):
    """Public category item for the online storefront."""

    id: int
    name: str
    slug: str
    description: Optional[str] = None
    product_count: int = 0


class PublicProductResponse(BaseModel):
    """Public product card — exposes stock status without internal counts."""

    id: int
    name: str
    category_id: int
    category_name: str
    description: Optional[str] = None
    price: Decimal
    unit: str
    image_url: Optional[str] = None
    stock_status: StockStatus


class PublicProductImageResponse(BaseModel):
    """Safe public image metadata (no internal storage paths)."""

    id: int
    image_url: str
    position: int


class PublicProductDetailResponse(PublicProductResponse):
    """Product detail payload with all images and related products."""

    images: List[PublicProductImageResponse] = []
    related_products: List[PublicProductResponse] = []
    notify_requested: bool = False


class StockNotifyResponse(BaseModel):
    product_id: int
    notify_requested: bool
    message: str


class PublicProductListResponse(BaseModel):
    """Paginated public catalog listing."""

    items: List[PublicProductResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


# Cart
class CartItemAddRequest(BaseModel):
    product_id: int
    quantity: int = Field(default=1, gt=0, le=999)


class CartItemUpdateRequest(BaseModel):
    quantity: int = Field(..., gt=0, le=999)


class CartItemResponse(BaseModel):
    id: int
    product_id: int
    product_name: str
    category_name: str
    unit: str
    image_url: Optional[str] = None
    unit_price: Decimal
    quantity: int
    line_total: Decimal
    stock_status: StockStatus
    max_orderable: int
    exceeds_stock: bool = False
    price_changed: bool = False


class CartResponse(BaseModel):
    items: List[CartItemResponse]
    item_count: int
    subtotal: Decimal
    delivery_fee: Decimal
    free_delivery_threshold: Decimal
    total_amount: Decimal


# Addresses
class AddressCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=150)
    phone: str = Field(..., min_length=6, max_length=30)
    line1: str = Field(..., min_length=3, max_length=255)
    line2: Optional[str] = Field(default=None, max_length=255)
    city: str = Field(..., min_length=2, max_length=100)
    state: str = Field(..., min_length=2, max_length=100)
    pincode: str = Field(..., min_length=4, max_length=20)
    is_default: bool = False

    @field_validator("name", "phone", "line1", "city", "state", "pincode")
    @classmethod
    def strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank")
        return cleaned


class AddressUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    phone: Optional[str] = Field(default=None, min_length=6, max_length=30)
    line1: Optional[str] = Field(default=None, min_length=3, max_length=255)
    line2: Optional[str] = Field(default=None, max_length=255)
    city: Optional[str] = Field(default=None, min_length=2, max_length=100)
    state: Optional[str] = Field(default=None, min_length=2, max_length=100)
    pincode: Optional[str] = Field(default=None, min_length=4, max_length=20)
    is_default: Optional[bool] = None


class AddressResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    phone: str
    line1: str
    line2: Optional[str] = None
    city: str
    state: str
    pincode: str
    is_default: bool


# Orders & Payments
class OrderCheckoutRequest(BaseModel):
    shop_slug: Optional[str] = None
    fulfillment_type: FulfillmentType = "delivery"
    address_id: Optional[int] = None
    payment_method: OrderPaymentMethod = "cod"
    notes: Optional[str] = Field(default=None, max_length=500)


class OrderItemResponse(BaseModel):
    id: int
    product_id: int
    product_name: str
    unit: str
    image_url: Optional[str] = None
    quantity: int
    unit_price: Decimal
    line_total: Decimal


class OrderStatusHistoryResponse(BaseModel):
    status: OrderStatus
    notes: Optional[str] = None
    created_at: datetime


class OrderSummaryResponse(BaseModel):
    id: int
    order_number: str
    status: OrderStatus
    fulfillment_type: str
    payment_method: str
    payment_status: Optional[PaymentStatus] = None
    customer_name: Optional[str] = None
    item_count: int
    total_amount: Decimal
    placed_at: datetime
    refund_required: bool = False


class OrderDetailResponse(OrderSummaryResponse):
    subtotal: Decimal
    delivery_fee: Decimal
    shipping_address: Optional[str] = None
    notes: Optional[str] = None
    cancel_reason: Optional[str] = None
    cancelled_at: Optional[datetime] = None
    delivered_at: Optional[datetime] = None
    razorpay_order_id: Optional[str] = None
    payment_expires_at: Optional[datetime] = None
    can_cancel: bool = False
    can_return: bool = False
    return_window_ends_at: Optional[datetime] = None
    items: List[OrderItemResponse]
    status_history: List[OrderStatusHistoryResponse]


class OrderCancelRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)

    @field_validator("reason")
    @classmethod
    def strip_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("Please provide a cancellation reason (at least 3 characters).")
        return cleaned


class OrderListResponse(BaseModel):
    items: List[OrderSummaryResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class CreateRazorpayPaymentResponse(BaseModel):
    order_id: int
    order_number: str
    razorpay_order_id: str
    amount: int
    currency: str
    key_id: str


class VerifyRazorpayPaymentRequest(BaseModel):
    razorpay_order_id: str = Field(..., min_length=4, max_length=128)
    razorpay_payment_id: str = Field(..., min_length=4, max_length=128)
    razorpay_signature: str = Field(..., min_length=8, max_length=256)


class StaffOrderStatusUpdateRequest(BaseModel):
    status: OrderStatus
    notes: Optional[str] = Field(default=None, max_length=500)


class CleanupResponse(BaseModel):
    cancelled_count: int
    cancelled_order_numbers: List[str]
