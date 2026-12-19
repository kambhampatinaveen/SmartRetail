from datetime import date, datetime
from decimal import Decimal
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.models.enums import ProductStatus, StockMovementType

StockStatusType = Literal["in_stock", "low_stock", "out_of_stock"]


class AddStockRequest(BaseModel):
    """Payload to add incoming stock (also used to restock & reactivate PAST products)."""

    quantity: int = Field(..., gt=0)
    min_stock: Optional[int] = Field(default=None, ge=0)
    batch_number: Optional[str] = Field(default=None, max_length=100)
    expiry_date: Optional[date] = None
    manufactured_date: Optional[date] = None
    unit_cost: Optional[Decimal] = Field(
        default=None, ge=Decimal("0"), max_digits=12, decimal_places=2
    )
    supplier_id: Optional[int] = None
    reason: str = Field(default="Stock received", min_length=2, max_length=500)

    @field_validator("reason")
    @classmethod
    def strip_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Reason must be at least 2 characters")
        return cleaned


class AdjustStockRequest(BaseModel):
    """Payload for a manual stock adjustment with a mandatory reason."""

    quantity_change: int = Field(..., description="Positive to add, negative to deduct.")
    reason: str = Field(..., min_length=3, max_length=500)

    @field_validator("quantity_change")
    @classmethod
    def non_zero(cls, value: int) -> int:
        if value == 0:
            raise ValueError("quantity_change cannot be 0")
        return value

    @field_validator("reason")
    @classmethod
    def strip_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("A clear reason (at least 3 characters) is required")
        return cleaned


class MinStockUpdateRequest(BaseModel):
    """Payload to update a product's minimum stock threshold."""

    min_stock: int = Field(..., ge=0)


class InventoryItemResponse(BaseModel):
    """Current inventory snapshot per active product."""

    product_id: int
    product_name: str
    barcode: Optional[str] = None
    category_id: int
    category_name: str
    unit: str
    price: Decimal
    purchase_price: Decimal
    available_quantity: int
    reserved_quantity: int
    sellable_quantity: int
    min_stock: int
    stock_status: StockStatusType
    is_low_stock: bool
    is_active: bool
    product_status: ProductStatus
    out_of_stock_since: Optional[datetime] = None
    days_until_past: Optional[int] = None
    batch_count: int = 0
    next_expiry_date: Optional[date] = None
    updated_at: datetime


class InventoryListResponse(BaseModel):
    """Paginated inventory listing with summary counts."""

    items: List[InventoryItemResponse]
    total: int
    total_in_inventory: int
    low_stock_count: int
    out_of_stock_count: int
    page: int
    page_size: int
    total_pages: int


class StockMovementResponse(BaseModel):
    """Immutable stock movement history entry."""

    id: int
    product_id: int
    product_name: str
    barcode: Optional[str] = None
    batch_id: Optional[int] = None
    batch_number: Optional[str] = None
    movement_type: StockMovementType
    quantity_change: int
    performed_by_id: Optional[int] = None
    performed_by_name: Optional[str] = None
    notes: Optional[str] = None
    reference_type: Optional[str] = None
    created_at: datetime


class StockMovementListResponse(BaseModel):
    """Paginated stock movement history."""

    items: List[StockMovementResponse]
    total: int
    page: int
    page_size: int
    total_pages: int
