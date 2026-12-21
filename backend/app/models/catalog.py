from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.models.enums import BarcodeType, CatalogSource, ProductStatus

if TYPE_CHECKING:
    from app.models.analytics import Alert, Forecast
    from app.models.ecommerce import CartItem, OrderItem
    from app.models.inventory import Inventory, InventoryBatch, StockMovement
    from app.models.procurement import PurchaseOrderItem
    from app.models.sales import SaleItem
    from app.models.user import User


class Category(TimestampMixin, Base):
    """Hierarchical product category scoped to a single shop."""

    __tablename__ = "categories"
    __table_args__ = (
        UniqueConstraint("shop_id", "name", name="uq_categories_shop_name"),
        UniqueConstraint("shop_id", "slug", name="uq_categories_shop_slug"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shop_id: Mapped[int] = mapped_column(
        ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    parent_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )

    # Relationships
    parent: Mapped[Optional[Category]] = relationship(
        remote_side=[id], back_populates="subcategories"
    )
    subcategories: Mapped[List[Category]] = relationship(back_populates="parent")
    products: Mapped[List[Product]] = relationship(back_populates="category")


class Product(TimestampMixin, Base):
    """Unified product catalog shared between in-store POS and e-commerce."""

    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("shop_id", "barcode", name="uq_products_shop_barcode"),
        UniqueConstraint("shop_id", "sku", name="uq_products_shop_sku"),
        CheckConstraint("price >= 0", name="price_non_negative"),
        CheckConstraint("purchase_price >= 0", name="purchase_price_non_negative"),
        CheckConstraint("min_stock >= 0", name="min_stock_non_negative"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shop_id: Mapped[int] = mapped_column(
        ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False
    )
    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), index=True, nullable=False)
    sku: Mapped[Optional[str]] = mapped_column(String(64), index=True, nullable=True)
    barcode: Mapped[Optional[str]] = mapped_column(String(64), index=True, nullable=True)
    catalog_product_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("catalog_products.id", ondelete="SET NULL"), index=True, nullable=True
    )
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    purchase_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    image_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    unit: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unit", server_default="unit"
    )
    min_stock: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    status: Mapped[ProductStatus] = mapped_column(
        Enum(ProductStatus, name="product_status", values_callable=lambda e: [m.value for m in e]),
        index=True,
        nullable=False,
        default=ProductStatus.ACTIVE,
        server_default=ProductStatus.ACTIVE.value,
    )
    past_since: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    out_of_stock_since: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    out_of_stock_notifications_sent: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    created_by_user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )
    is_demo: Mapped[bool] = mapped_column(
        Boolean, index=True, nullable=False, default=False, server_default="false"
    )

    # Relationships
    category: Mapped[Category] = relationship(back_populates="products")
    catalog_product: Mapped[Optional[CatalogProduct]] = relationship(back_populates="products")
    created_by: Mapped[Optional[User]] = relationship(foreign_keys=[created_by_user_id])
    inventory: Mapped[Optional[Inventory]] = relationship(
        back_populates="product", uselist=False, cascade="all, delete-orphan"
    )
    batches: Mapped[List[InventoryBatch]] = relationship(
        back_populates="product", cascade="all, delete-orphan"
    )
    stock_movements: Mapped[List[StockMovement]] = relationship(back_populates="product")
    sale_items: Mapped[List[SaleItem]] = relationship(back_populates="product")
    cart_items: Mapped[List[CartItem]] = relationship(back_populates="product")
    order_items: Mapped[List[OrderItem]] = relationship(back_populates="product")
    purchase_order_items: Mapped[List[PurchaseOrderItem]] = relationship(back_populates="product")
    forecasts: Mapped[List[Forecast]] = relationship(
        back_populates="product", cascade="all, delete-orphan"
    )
    alerts: Mapped[List[Alert]] = relationship(back_populates="product")
    barcodes: Mapped[List[ProductBarcode]] = relationship(
        back_populates="product", cascade="all, delete-orphan"
    )
    images: Mapped[List[ProductImage]] = relationship(
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="ProductImage.position.asc(), ProductImage.id.asc()",
    )


class ProductImage(Base):
    """Up to 3 Supabase-hosted images per product (position 0 is the main image)."""

    __tablename__ = "product_images"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True, nullable=False
    )
    image_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    image_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    position: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    product: Mapped[Product] = relationship(back_populates="images")


class CatalogProduct(TimestampMixin, Base):
    """Reference product catalog (never contains shop-specific prices or stock)."""

    __tablename__ = "catalog_products"
    __table_args__ = (
        CheckConstraint(
            "suggested_price IS NULL OR suggested_price >= 0",
            name="suggested_price_non_negative",
        ),
        CheckConstraint(
            "suggested_purchase_price IS NULL OR suggested_purchase_price >= 0",
            name="suggested_purchase_price_non_negative",
        ),
        Index("ix_catalog_products_lower_name", text("lower(name)")),
        Index("ix_catalog_products_lower_brand", text("lower(brand)")),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    barcode: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    brand: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    size_label: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    category_hint: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    suggested_category_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"), index=True, nullable=True
    )
    image_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    suggested_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    suggested_purchase_price: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2), nullable=True
    )
    extra_data: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    source: Mapped[CatalogSource] = mapped_column(
        Enum(CatalogSource, name="catalog_source", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
        default=CatalogSource.MANUAL,
        server_default=CatalogSource.MANUAL.value,
    )
    is_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    source_note: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )

    # Relationships
    suggested_category: Mapped[Optional[Category]] = relationship(
        foreign_keys=[suggested_category_id]
    )
    creator: Mapped[Optional[User]] = relationship(foreign_keys=[created_by])
    products: Mapped[List[Product]] = relationship(back_populates="catalog_product")
    barcodes: Mapped[List[CatalogBarcode]] = relationship(
        back_populates="catalog_product", cascade="all, delete-orphan"
    )


class CatalogBarcode(Base):
    """Additional/internal barcodes mapped to a single reference catalog product."""

    __tablename__ = "catalog_barcodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    catalog_product_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_products.id", ondelete="CASCADE"), index=True, nullable=False
    )
    barcode: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    barcode_type: Mapped[BarcodeType] = mapped_column(
        Enum(
            BarcodeType,
            name="barcode_type_enum",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=BarcodeType.OTHER,
        server_default=BarcodeType.OTHER.value,
    )
    is_internal: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    created_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    catalog_product: Mapped[CatalogProduct] = relationship(back_populates="barcodes")


class ProductBarcode(Base):
    """Multiple barcodes linked to a shop product (internal Code 128 + real EAN/UPC)."""

    __tablename__ = "product_barcodes"
    __table_args__ = (
        UniqueConstraint("shop_id", "barcode", name="uq_product_barcodes_shop_barcode"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True, nullable=False
    )
    shop_id: Mapped[int] = mapped_column(
        ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False
    )
    barcode: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    barcode_type: Mapped[BarcodeType] = mapped_column(
        Enum(
            BarcodeType,
            name="barcode_type_enum",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=BarcodeType.OTHER,
        server_default=BarcodeType.OTHER.value,
    )
    is_primary: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    product: Mapped[Product] = relationship(back_populates="barcodes")


class BarcodeLookupCache(Base):
    """Caches external barcode API hits (30d) and misses (24h) to avoid repeat requests."""

    __tablename__ = "barcode_lookup_cache"
    __table_args__ = (
        UniqueConstraint("barcode", "provider", name="uq_barcode_lookup_cache_bc_provider"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    barcode: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    found: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    payload: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
