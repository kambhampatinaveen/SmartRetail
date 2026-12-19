from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.core.barcode import normalize_barcode
from app.models.enums import CatalogSource, ProductStatus

CatalogShopStatus = Literal["in_shop", "past", "not_stocked"]


class CatalogProductItem(BaseModel):
    """Reference catalog entry annotated with the current shop's stock status."""

    id: int
    barcode: str
    name: str
    brand: Optional[str] = None
    size_label: Optional[str] = None
    category_hint: Optional[str] = None
    suggested_category_id: Optional[int] = None
    suggested_category_name: Optional[str] = None
    image_url: Optional[str] = None
    description: Optional[str] = None
    suggested_price: Optional[Decimal] = None
    suggested_purchase_price: Optional[Decimal] = None
    extra_data: Optional[dict] = None
    barcodes: List[dict] = Field(default_factory=list)
    source: CatalogSource
    is_verified: bool
    source_note: Optional[str] = None
    created_by: Optional[int] = None
    shop_status: CatalogShopStatus = "not_stocked"
    shop_product_id: Optional[int] = None
    shop_product_name: Optional[str] = None
    shop_stock: Optional[int] = None
    created_at: datetime
    updated_at: datetime


class CatalogProductListResponse(BaseModel):
    """Paginated reference catalog listing with shop-status counts."""

    items: List[CatalogProductItem]
    total: int
    total_in_catalog: int
    in_shop_count: int
    past_count: int
    not_stocked_count: int
    page: int
    page_size: int
    total_pages: int


class CatalogProductUpdate(BaseModel):
    """Manager-only update payload for a reference catalog entry."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=200)
    barcode: Optional[str] = Field(default=None, min_length=1, max_length=64)
    brand: Optional[str] = Field(default=None, max_length=120)
    size_label: Optional[str] = Field(default=None, max_length=64)
    category_hint: Optional[str] = Field(default=None, max_length=120)
    suggested_category_id: Optional[int] = None
    image_url: Optional[str] = Field(default=None, max_length=500)
    description: Optional[str] = Field(default=None, max_length=2000)
    suggested_price: Optional[Decimal] = Field(
        default=None, ge=Decimal("0"), max_digits=12, decimal_places=2
    )
    is_verified: Optional[bool] = None
    source_note: Optional[str] = Field(default=None, max_length=120)

    @field_validator("name")
    @classmethod
    def _clean_name(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Name must be at least 2 characters")
        return cleaned

    @field_validator("barcode", mode="before")
    @classmethod
    def _clean_bc(cls, v: object) -> Optional[str]:
        if v is None:
            return None
        norm = normalize_barcode(str(v))
        if not norm:
            raise ValueError("Barcode cannot be blank")
        return norm


class ShopProductMatch(BaseModel):
    """Shop product match returned during Add Product barcode lookup."""

    id: int
    name: str
    barcode: Optional[str] = None
    status: ProductStatus
    available_quantity: int
    reserved_quantity: int
    sellable_quantity: int
    price: Decimal
    category_id: int
    category_name: str
    image_url: Optional[str] = None
    min_stock: int


class ExternalProductPreview(BaseModel):
    """Unverified product details fetched from an external provider (OFF / Open Library)."""

    barcode: str
    provider: str
    name: str
    brand: Optional[str] = None
    size_label: Optional[str] = None
    category_hint: Optional[str] = None
    suggested_category_id: Optional[int] = None
    suggested_category_name: Optional[str] = None
    image_url: Optional[str] = None
    description: Optional[str] = None
    suggested_price: Optional[Decimal] = None
    unverified: bool = True


class UnifiedBarcodeLookupResponse(BaseModel):
    """Unified lookup response: shop -> catalog -> external -> not_found."""

    source: Literal["shop", "catalog", "external", "not_found"]
    barcode: str
    shop_product: Optional[ShopProductMatch] = None
    catalog_product: Optional[CatalogProductItem] = None
    external_product: Optional[ExternalProductPreview] = None
    message: str


class CatalogImportPreviewResponse(BaseModel):
    """Headers, sample rows, and auto-detected column mapping for CSV/XLSX import."""

    filename: str
    total_rows_estimate: int
    headers: List[str]
    sample_rows: List[dict[str, str]]
    suggested_mapping: dict[str, Optional[str]]


class CatalogImportProblemRow(BaseModel):
    row_number: int
    barcode: str
    name: str
    severity: Literal["error", "warning"]
    reason: str


class CatalogImportSummaryResponse(BaseModel):
    """Final counts and downloadable CSV of invalid/warning rows from an import."""

    rows_read: int
    inserted: int
    updated: int
    skipped: int
    invalid: int
    warnings: int
    dry_run: bool = False
    detected_mapping: dict[str, Optional[str]] = Field(default_factory=dict)
    mapped_categories: dict[str, int] = Field(default_factory=dict)
    unmapped_categories: dict[str, int] = Field(default_factory=dict)
    problem_rows: List[CatalogImportProblemRow]
    error_csv: str
