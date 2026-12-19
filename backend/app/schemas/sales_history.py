from datetime import date, datetime
from decimal import Decimal
from typing import List, Literal, Optional

from pydantic import BaseModel


class SalesHistoryLineItem(BaseModel):
    """Line item inside a POS sale or online order."""

    product_id: int
    product_name: str
    quantity: int
    unit_price: Decimal
    line_total: Decimal
    returned_quantity: int = 0


class SalesHistoryRow(BaseModel):
    """Unified sales ledger row (in-store POS or online order)."""

    id: str
    record_id: int
    sold_at: datetime
    reference_number: str
    channel: Literal["STORE", "ONLINE"]
    party_name: str
    item_count: int
    payment_method: str
    gross_total: Decimal
    refund_amount: Decimal
    net_total: Decimal
    status: str
    items: List[SalesHistoryLineItem]


class TopProductRow(BaseModel):
    """Aggregated top-selling product for the selected period."""

    product_id: int
    product_name: str
    quantity_sold: int
    revenue: Decimal


class SalesHistorySummary(BaseModel):
    """Aggregated KPI metrics for the selected date range."""

    date_from: date
    date_to: date
    timezone: str
    total_sales_amount: Decimal
    total_bills_and_orders: int
    total_items_sold: int
    store_sales_amount: Decimal
    store_bills_count: int
    online_sales_amount: Decimal
    online_orders_count: int
    refunds_amount: Decimal


class SalesHistoryResponse(BaseModel):
    """Paginated unified daily sales history + summary + top products."""

    summary: SalesHistorySummary
    top_products: List[TopProductRow]
    items: List[SalesHistoryRow]
    total: int
    page: int
    page_size: int
    total_pages: int
