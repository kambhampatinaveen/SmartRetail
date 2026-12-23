from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.models.enums import UserRole

if TYPE_CHECKING:
    from app.models.analytics import AIReport, Alert, AuditLog
    from app.models.ecommerce import Address, Cart, Order
    from app.models.inventory import StockMovement
    from app.models.procurement import PurchaseOrder
    from app.models.sales import Sale
    from app.models.shop import Shop


class User(TimestampMixin, Base):
    """Platform user account spanning manager, employee, and customer portals."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    password_hash: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    google_sub: Mapped[Optional[str]] = mapped_column(
        String(255), unique=True, index=True, nullable=True
    )
    auth_provider: Mapped[str] = mapped_column(
        String(20), nullable=False, default="password", server_default="password"
    )
    email_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="user_role", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
        default=UserRole.CUSTOMER,
        server_default=UserRole.CUSTOMER.value,
        index=True,
    )
    phone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    age: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    gender: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    shop_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("shops.id", ondelete="SET NULL"), index=True, nullable=True
    )
    must_change_password: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )

    # Relationships
    shop: Mapped[Optional[Shop]] = relationship(foreign_keys=[shop_id])
    sales_as_cashier: Mapped[List[Sale]] = relationship(
        back_populates="cashier", foreign_keys="Sale.cashier_id"
    )
    sales_as_customer: Mapped[List[Sale]] = relationship(
        back_populates="customer", foreign_keys="Sale.customer_id"
    )
    carts: Mapped[List[Cart]] = relationship(back_populates="customer")
    orders: Mapped[List[Order]] = relationship(back_populates="customer")
    addresses: Mapped[List[Address]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    stock_movements: Mapped[List[StockMovement]] = relationship(back_populates="performed_by")
    purchase_orders_created: Mapped[List[PurchaseOrder]] = relationship(
        back_populates="created_by"
    )
    ai_reports_generated: Mapped[List[AIReport]] = relationship(back_populates="generated_by")
    alerts_resolved: Mapped[List[Alert]] = relationship(back_populates="resolved_by")
    audit_logs: Mapped[List[AuditLog]] = relationship(back_populates="actor")


class OAuthPendingFlow(Base):
    """Short-lived, single-use hashed state and handoff tickets for Google OAuth."""

    __tablename__ = "oauth_pending_flows"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), index=True, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=True
    )
    email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    full_name: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    google_sub: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    next_path: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, nullable=False
    )
    used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
