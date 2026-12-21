from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator

from app.models.enums import PaymentMethod, PaymentStatus, SaleStatus


class POSProductResponse(BaseModel):
    """Product info returned to the POS terminal during barcode lookup or search."""

    id: int
    name: str
    barcode: Optional[str] = None
    category_name: str
    unit: str
    price: Decimal
    available_quantity: int
    image_url: Optional[str] = None


class CheckoutItemRequest(BaseModel):
    """Single cart line sent to POST /api/pos/checkout.

    Prices are intentionally excluded — the backend always reads authoritative
    prices from the database.
    """

    product_id: int
    quantity: int = Field(..., gt=0)


class CheckoutRequest(BaseModel):
    """Payload to finalize an in-store POS sale."""

    items: List[CheckoutItemRequest] = Field(..., min_length=1)
    payment_method: PaymentMethod
    amount_received: Optional[Decimal] = Field(
        default=None, ge=Decimal("0"), max_digits=12, decimal_places=2
    )
    customer_name: Optional[str] = Field(default=None, max_length=150)
    customer_phone: Optional[str] = Field(default=None, max_length=30)
    idempotency_key: Optional[str] = Field(default=None, min_length=4, max_length=128)
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("payment_method")
    @classmethod
    def restrict_pos_payment_methods(cls, value: PaymentMethod) -> PaymentMethod:
        if value not in {PaymentMethod.CASH, PaymentMethod.UPI, PaymentMethod.CARD}:
            raise ValueError("POS supports only cash, upi, or card payments.")
        return value


class InvoiceItemResponse(BaseModel):
    """Sold line item on an invoice."""

    sale_item_id: int
    product_id: int
    product_name: str
    barcode: Optional[str] = None
    unit: str
    quantity: int
    returned_quantity: int
    returnable_quantity: int
    unit_price: Decimal
    line_total: Decimal


class InvoicePaymentResponse(BaseModel):
    """Payment or refund record linked to a sale."""

    id: int
    amount: Decimal
    currency: str
    method: PaymentMethod
    status: PaymentStatus
    paid_at: Optional[datetime] = None


class InvoiceResponse(BaseModel):
    """Complete printable invoice payload."""

    store_name: str
    sale_id: int
    invoice_number: str
    sold_at: datetime
    status: SaleStatus
    cashier_id: Optional[int] = None
    cashier_name: str
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None
    subtotal: Decimal
    discount_amount: Decimal
    tax_amount: Decimal
    total_amount: Decimal
    payment_method: Optional[PaymentMethod] = None
    amount_received: Optional[Decimal] = None
    change_returned: Optional[Decimal] = None
    total_refunded: Decimal = Decimal("0.00")
    items: List[InvoiceItemResponse]
    payments: List[InvoicePaymentResponse]


class SaleSummaryResponse(BaseModel):
    """Compact sale row for sales history and employee dashboard."""

    id: int
    invoice_number: str
    sold_at: datetime
    status: SaleStatus
    cashier_id: Optional[int] = None
    cashier_name: str
    customer_name: Optional[str] = None
    item_count: int
    total_amount: Decimal
    payment_method: Optional[PaymentMethod] = None
    total_refunded: Decimal = Decimal("0.00")


class SaleListResponse(BaseModel):
    """Paginated sales history response."""

    items: List[SaleSummaryResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class ReturnItemRequest(BaseModel):
    """Item and quantity to return from an existing sale."""

    sale_item_id: Optional[int] = None
    product_id: Optional[int] = None
    quantity: int = Field(..., gt=0)


class ReturnSaleRequest(BaseModel):
    """Payload to process a partial or full return against a sale."""

    items: List[ReturnItemRequest] = Field(..., min_length=1)
    reason: str = Field(..., min_length=3, max_length=500)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("Return reason must be at least 3 characters.")
        return cleaned


class ReturnLineSummary(BaseModel):
    """Returned quantity and refund subtotal for one line item."""

    product_id: int
    product_name: str
    returned_quantity: int
    unit_price: Decimal
    refund_amount: Decimal


class ReturnResponse(BaseModel):
    """Refund summary returned after processing a return."""

    sale_id: int
    invoice_number: str
    sale_status: SaleStatus
    refund_payment_id: int
    refund_amount: Decimal
    reason: str
    items: List[ReturnLineSummary]


class LatestActivityItem(BaseModel):
    """Unified STORE or ONLINE activity entry for the employee Overview feed."""

    id: str
    channel: str  # "STORE" or "ONLINE"
    record_id: int
    reference_number: str
    timestamp: datetime
    item_count: int
    payment_method: str
    status: str
    total_amount: Decimal
    handled_by_me: bool = False
    customer_name: Optional[str] = None
    fulfillment_type: Optional[str] = None


class EmployeeDashboardResponse(BaseModel):
    """Today's store + online sales stats and mixed latest activity for Overview."""

    today_sales_total: Decimal
    today_bill_count: int
    recent_sales: List[SaleSummaryResponse]
    # Extended unified fields
    date: date
    timezone: str
    my_store_sales_total: Decimal
    my_store_bill_count: int
    online_orders_total: Decimal
    online_orders_count: int
    items_sold_today: int
    combined_sales_total: Decimal
    unpacked_orders_count: int
    latest_activity: List[LatestActivityItem]


class DailyHistoryProductSummary(BaseModel):
    """Product-wise aggregation for the employee's 'What I sold today' panel."""

    product_id: int
    product_name: str
    quantity_sold: int
    amount: Decimal


class DailyHistoryBillItem(BaseModel):
    """Expanded line item inside an employee's bill for today."""

    product_id: int
    product_name: str
    quantity: int
    returned_quantity: int = 0
    unit_price: Decimal
    line_total: Decimal


class DailyHistoryBillRow(BaseModel):
    """One bill completed by the employee today."""

    sale_id: int
    invoice_number: str
    sold_at: datetime
    payment_method: str
    gross_total: Decimal
    refund_amount: Decimal
    net_total: Decimal
    item_count: int
    status: SaleStatus
    items: List[DailyHistoryBillItem]


class DailyHistoryOnlineOrderRow(BaseModel):
    """One confirmed online order for today (store-wide)."""

    order_id: int
    order_number: str
    placed_at: datetime
    confirmed_at: datetime
    customer_name: str
    fulfillment_type: str
    payment_method: str
    payment_status: str
    status: str
    gross_total: Decimal
    refund_amount: Decimal
    net_total: Decimal
    item_count: int
    handled_by_me: bool
    items: List[DailyHistoryBillItem]


class DailyHistoryStoreSection(BaseModel):
    total: Decimal
    bills: int
    items: int
    refunds: Decimal
    rows: List[DailyHistoryBillRow]
    product_summary: List[DailyHistoryProductSummary]


class DailyHistoryOnlineSection(BaseModel):
    total: Decimal
    orders: int
    items: int
    refunds: Decimal
    rows: List[DailyHistoryOnlineOrderRow]
    product_summary: List[DailyHistoryProductSummary]


class DailyHistoryCombinedSection(BaseModel):
    total: Decimal
    count: int
    items: int
    refunds: Decimal
    product_summary: List[DailyHistoryProductSummary]


class DailyHistoryResponse(BaseModel):
    """Server-computed 'today' sales history for the employee (my POS + all online)."""

    today_date: date
    date: date
    timezone: str
    total_sold_today: Decimal
    bill_count: int
    items_sold: int
    refunds_today: Decimal
    product_summary: List[DailyHistoryProductSummary]
    bills: List[DailyHistoryBillRow]
    store: DailyHistoryStoreSection
    online: DailyHistoryOnlineSection
    combined: DailyHistoryCombinedSection


class ScanImageCode(BaseModel):
    """Single decoded barcode returned from the OpenCV scanner."""

    code: str
    barcode_type: str


class ScanImageResponse(BaseModel):
    """Response returned by POST /api/pos/scan-image."""

    engine: str = "opencv"
    codes: List[ScanImageCode]
    product: Optional[POSProductResponse] = None
    lookup_status: Optional[str] = None

