from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.models.enums import StockMovementType

if TYPE_CHECKING:
    from app.models.analytics import Alert
    from app.models.catalog import Product
    from app.models.procurement import Supplier
    from app.models.sales import SaleItem
    from app.models.user import User


class Inventory(TimestampMixin, Base):
    """Single source of truth for available and reserved stock per product."""

    __tablename__ = "inventory"
    __table_args__ = (
        CheckConstraint("available_quantity >= 0", name="available_quantity_non_negative"),
        CheckConstraint("reserved_quantity >= 0", name="reserved_quantity_non_negative"),
        CheckConstraint("reorder_point >= 0", name="reorder_point_non_negative"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shop_id: Mapped[int] = mapped_column(
        ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    available_quantity: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    reserved_quantity: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    reorder_point: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )

    # Relationships
    product: Mapped[Product] = relationship(back_populates="inventory")


class InventoryBatch(TimestampMixin, Base):
    """Batch and expiry tracking for perishable or lot-tracked stock."""

    __tablename__ = "inventory_batches"
    __table_args__ = (
        UniqueConstraint("product_id", "batch_number", name="uq_inventory_batches_product_batch"),
        CheckConstraint("quantity_received > 0", name="quantity_received_positive"),
        CheckConstraint("quantity_remaining >= 0", name="quantity_remaining_non_negative"),
        CheckConstraint(
            "quantity_remaining <= quantity_received",
            name="quantity_remaining_lte_received",
        ),
        CheckConstraint("unit_cost >= 0", name="unit_cost_non_negative"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shop_id: Mapped[int] = mapped_column(
        ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True, nullable=False
    )
    supplier_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("suppliers.id", ondelete="SET NULL"), nullable=True
    )
    batch_number: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    quantity_received: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity_remaining: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    manufactured_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[Optional[date]] = mapped_column(Date, index=True, nullable=True)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    # Relationships
    product: Mapped[Product] = relationship(back_populates="batches")
    supplier: Mapped[Optional[Supplier]] = relationship(back_populates="inventory_batches")
    stock_movements: Mapped[List[StockMovement]] = relationship(back_populates="batch")
    sale_items: Mapped[List[SaleItem]] = relationship(back_populates="batch")
    alerts: Mapped[List[Alert]] = relationship(back_populates="batch")


class StockMovement(TimestampMixin, Base):
    """Immutable ledger of every stock increment, reservation, or deduction."""

    __tablename__ = "stock_movements"
    __table_args__ = (
        CheckConstraint("quantity_change <> 0", name="quantity_change_non_zero"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    shop_id: Mapped[int] = mapped_column(
        ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    batch_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("inventory_batches.id", ondelete="SET NULL"), nullable=True
    )
    movement_type: Mapped[StockMovementType] = mapped_column(
        Enum(
            StockMovementType,
            name="stock_movement_type",
            values_callable=lambda e: [m.value for m in e],
        ),
        index=True,
        nullable=False,
    )
    # Positive for inflow, negative for outflow.
    quantity_change: Mapped[int] = mapped_column(Integer, nullable=False)
    reference_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    reference_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    performed_by_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Relationships
    product: Mapped[Product] = relationship(back_populates="stock_movements")
    batch: Mapped[Optional[InventoryBatch]] = relationship(back_populates="stock_movements")
    performed_by: Mapped[Optional[User]] = relationship(back_populates="stock_movements")
