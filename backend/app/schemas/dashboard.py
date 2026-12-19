from decimal import Decimal
from typing import List

from pydantic import BaseModel

from app.schemas.inventory import InventoryItemResponse


class DashboardSummaryResponse(BaseModel):
    """Summary metrics for the manager dashboard."""

    total_products: int
    active_products: int
    low_stock_count: int
    out_of_stock_count: int
    past_products_count: int
    total_stock_value: Decimal
    total_employees: int
    active_employees: int
    total_suppliers: int
    sales_today: Decimal
    revenue_this_month: Decimal
    orders_pending: int
    low_stock_items: List[InventoryItemResponse]
