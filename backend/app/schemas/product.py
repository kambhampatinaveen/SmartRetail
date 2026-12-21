from datetime import datetime
from decimal import Decimal
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.core.barcode import normalize_barcode
from app.models.enums import ProductStatus


def _strip_required(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Field cannot be blank")
    return cleaned


def _normalize_optional_barcode(value: object) -> Optional[str]:
    if value is None:
        return None
    norm = normalize_barcode(str(value))
    return norm or None


class ProductImageInput(BaseModel):
    """Image entry submitted when creating or updating a product (max 3 per product)."""

    image_url: str = Field(..., min_length=1, max_length=1000)
    image_path: Optional[str] = Field(default=None, max_length=500)
    position: Optional[int] = Field(default=None, ge=0, le=2)


class ProductImageResponse(BaseModel):
    """Stored product image record returned to staff."""

    id: int
    product_id: int
    image_url: str
    image_path: Optional[str] = None
    position: int
    created_at: datetime


class ProductCreate(BaseModel):
    """Payload to create a product with Decimal prices, initial stock, and required min_stock."""

    name: str = Field(..., min_length=2, max_length=200)
    barcode: Optional[str] = Field(default=None, max_length=64)
    no_barcode: bool = False
    sku: Optional[str] = Field(default=None, max_length=64)
    category_id: int
    description: Optional[str] = Field(default=None, max_length=2000)
    price: Decimal = Field(..., ge=Decimal("0"), max_digits=12, decimal_places=2)
    purchase_price: Decimal = Field(..., ge=Decimal("0"), max_digits=12, decimal_places=2)
    image_url: Optional[str] = Field(default=None, max_length=1000)
    images: Optional[List[ProductImageInput]] = None
    unit: str = Field(default="unit", min_length=1, max_length=32)
    min_stock: int = Field(..., ge=0)
    initial_stock: int = Field(default=0, ge=0)
    is_active: bool = True

    # Optional catalog link & metadata used to upsert catalog_products after saving
    catalog_product_id: Optional[int] = None
    brand: Optional[str] = Field(default=None, max_length=120)
    size_label: Optional[str] = Field(default=None, max_length=64)
    suggested_price: Optional[Decimal] = Field(
        default=None, ge=Decimal("0"), max_digits=12, decimal_places=2
    )
    suggested_purchase_price: Optional[Decimal] = Field(
        default=None, ge=Decimal("0"), max_digits=12, decimal_places=2
    )
    lookup_source: Optional[Literal["catalog", "external", "not_found", "none"]] = None
    idempotency_key: Optional[str] = Field(default=None, max_length=128)

    _strip_name = field_validator("name")(_strip_required)
    _strip_barcode = field_validator("barcode", mode="before")(_normalize_optional_barcode)

    @field_validator("images")
    @classmethod
    def check_max_images(cls, value: Optional[List[ProductImageInput]]) -> Optional[List[ProductImageInput]]:
        if value is not None and len(value) > 3:
            raise ValueError("A maximum of 3 images are allowed per product.")
        return value


class ProductUpdate(BaseModel):
    """Partial update payload for a product (stock is changed from Inventory)."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=200)
    barcode: Optional[str] = Field(default=None, max_length=64)
    sku: Optional[str] = Field(default=None, max_length=64)
    category_id: Optional[int] = None
    description: Optional[str] = Field(default=None, max_length=2000)
    price: Optional[Decimal] = Field(default=None, ge=Decimal("0"), max_digits=12, decimal_places=2)
    purchase_price: Optional[Decimal] = Field(
        default=None, ge=Decimal("0"), max_digits=12, decimal_places=2
    )
    image_url: Optional[str] = Field(default=None, max_length=1000)
    images: Optional[List[ProductImageInput]] = None
    unit: Optional[str] = Field(default=None, min_length=1, max_length=32)
    min_stock: Optional[int] = Field(default=None, ge=0)
    is_active: Optional[bool] = None

    _strip_name = field_validator("name")(
        lambda v: _strip_required(v) if isinstance(v, str) else v
    )
    _strip_barcode = field_validator("barcode", mode="before")(_normalize_optional_barcode)

    @field_validator("images")
    @classmethod
    def check_max_images(cls, value: Optional[List[ProductImageInput]]) -> Optional[List[ProductImageInput]]:
        if value is not None and len(value) > 3:
            raise ValueError("A maximum of 3 images are allowed per product.")
        return value


class ProductTableItem(BaseModel):
    """Lean Products table row: only name, category, and selling price (+ lifecycle status)."""

    id: int
    name: str
    category_id: int
    category_name: str
    price: Decimal
    status: ProductStatus
    past_since: Optional[datetime] = None


class ProductResponse(BaseModel):
    """Full product record (returned by create/detail/update/move-to-past)."""

    id: int
    name: str
    barcode: Optional[str] = None
    barcodes: List[dict] = Field(default_factory=list)
    catalog_product_id: Optional[int] = None
    sku: Optional[str] = None
    category_id: int
    category_name: str
    description: Optional[str] = None
    price: Decimal
    purchase_price: Decimal
    margin_amount: Decimal
    margin_percent: Decimal
    image_url: Optional[str] = None
    images: List[ProductImageResponse] = Field(default_factory=list)
    unit: str
    min_stock: int
    available_quantity: int
    reserved_quantity: int
    is_low_stock: bool
    is_active: bool
    status: ProductStatus
    past_since: Optional[datetime] = None
    out_of_stock_since: Optional[datetime] = None
    created_by_user_id: Optional[int] = None
    created_by_name: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class ProductListResponse(BaseModel):
    """Paginated lean product list with Active / Past tab counts."""

    items: List[ProductTableItem]
    total: int
    active_count: int
    past_count: int
    catalog_count: int = 0
    page: int
    page_size: int
    total_pages: int


class ImageUploadResponse(BaseModel):
    """Response returned after uploading a product image."""

    image_url: str
    image_path: Optional[str] = None


class MultiImageUploadResponse(BaseModel):
    """Response returned after batch-uploading up to 3 product images."""

    images: List[ImageUploadResponse]


class BarcodeLinkRequest(BaseModel):
    """Payload for manager-only linking of an extra barcode to a product or catalog item."""

    barcode: str = Field(..., min_length=1, max_length=64)
    barcode_type: Optional[str] = Field(default=None, max_length=32)

    _norm_bc = field_validator("barcode", mode="before")(
        lambda v: normalize_barcode(str(v))
    )


class BarcodeEntryResponse(BaseModel):
    """Single barcode entry attached to a product or catalog item."""

    id: int
    barcode: str
    barcode_type: str
    is_primary: bool = False
    is_internal: bool = False
