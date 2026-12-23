from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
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
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.models.enums import (
    AgentRunStatus,
    AgentRunTrigger,
    AlertSeverity,
    AlertType,
    ConfidenceLevel,
    FestivalTagSource,
    RecommendationStatus,
    RecommendationType,
    ReportStatus,
)

if TYPE_CHECKING:
    from app.models.catalog import Product
    from app.models.inventory import InventoryBatch
    from app.models.user import User


class Forecast(TimestampMixin, Base):
    """Demand and revenue forecasts generated per product."""

    __tablename__ = "forecasts"
    __table_args__ = (
        CheckConstraint("horizon_days > 0", name="horizon_days_positive"),
        CheckConstraint("predicted_quantity >= 0", name="predicted_quantity_non_negative"),
        CheckConstraint(
            "predicted_revenue IS NULL OR predicted_revenue >= 0",
            name="predicted_revenue_non_negative",
        ),
        CheckConstraint(
            "confidence_score IS NULL OR (confidence_score >= 0 AND confidence_score <= 1)",
            name="confidence_score_range",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shop_id: Mapped[int] = mapped_column(
        ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True, nullable=False
    )
    forecast_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    horizon_days: Mapped[int] = mapped_column(Integer, nullable=False)
    predicted_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    predicted_revenue: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    confidence_score: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 4), nullable=True)
    model_version: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    metadata_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB, nullable=True)

    # Relationships
    product: Mapped[Product] = relationship(back_populates="forecasts")


class AIReport(TimestampMixin, Base):
    """Stored AI-generated management and analytics reports."""

    __tablename__ = "ai_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shop_id: Mapped[int] = mapped_column(
        ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False
    )
    agent_key: Mapped[str] = mapped_column(
        String(64), index=True, nullable=False, default="legacy", server_default="legacy"
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    report_type: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    content_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    facts_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    narrative: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    llm_provider_used: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    confidence: Mapped[Optional[ConfidenceLevel]] = mapped_column(
        Enum(
            ConfidenceLevel,
            name="confidence_level",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=True,
    )
    includes_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    status: Mapped[ReportStatus] = mapped_column(
        Enum(ReportStatus, name="report_status", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
        default=ReportStatus.GENERATED,
        server_default=ReportStatus.GENERATED.value,
    )
    period_start: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    period_end: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    generated_by_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    # Relationships
    generated_by: Mapped[Optional[User]] = relationship(back_populates="ai_reports_generated")
    recommendations: Mapped[list[AIRecommendation]] = relationship(
        back_populates="report", cascade="all, delete-orphan"
    )


class AgentRun(TimestampMixin, Base):
    """Execution audit row for every scheduled, manual, or event-triggered agent run."""

    __tablename__ = "agent_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shop_id: Mapped[int] = mapped_column(
        ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False
    )
    agent_key: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    trigger: Mapped[AgentRunTrigger] = mapped_column(
        Enum(
            AgentRunTrigger,
            name="agent_run_trigger",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
    )
    status: Mapped[AgentRunStatus] = mapped_column(
        Enum(
            AgentRunStatus,
            name="agent_run_status",
            values_callable=lambda e: [m.value for m in e],
        ),
        index=True,
        nullable=False,
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, nullable=False
    )
    finished_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    params_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class AgentSetting(TimestampMixin, Base):
    """Per-agent enable/disable switch, schedule configuration, and editable parameters."""

    __tablename__ = "agent_settings"
    __table_args__ = (
        UniqueConstraint("shop_id", "agent_key", name="uq_agent_settings_shop_agent_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shop_id: Mapped[int] = mapped_column(
        ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False
    )
    agent_key: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    schedule_config: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    params_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    updated_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class Festival(TimestampMixin, Base):
    """Configurable festival and seasonal shopping calendar."""

    __tablename__ = "festivals"
    __table_args__ = (
        UniqueConstraint("shop_id", "name", "year", name="uq_festivals_shop_name_year"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shop_id: Mapped[int] = mapped_column(
        ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(150), index=True, nullable=False)
    region: Mapped[str] = mapped_column(
        String(64), nullable=False, default="AP", server_default="AP"
    )
    start_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    festival_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    last_year_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    prep_window_days: Mapped[int] = mapped_column(
        Integer, nullable=False, default=14, server_default="14"
    )
    year: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    source: Mapped[str] = mapped_column(
        String(40), nullable=False, default="SEED", server_default="SEED"
    )
    is_approximate: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class ProductFestivalTag(TimestampMixin, Base):
    """Maps products or categories to festival names/entries (manager or agent-learned)."""

    __tablename__ = "product_festival_tags"
    __table_args__ = (
        CheckConstraint(
            "product_id IS NOT NULL OR category_id IS NOT NULL",
            name="tag_requires_product_or_category",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shop_id: Mapped[int] = mapped_column(
        ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False
    )
    product_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True, nullable=True
    )
    category_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("categories.id", ondelete="CASCADE"), index=True, nullable=True
    )
    festival_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("festivals.id", ondelete="CASCADE"), index=True, nullable=True
    )
    festival_name: Mapped[str] = mapped_column(String(150), index=True, nullable=False)
    source: Mapped[FestivalTagSource] = mapped_column(
        Enum(
            FestivalTagSource,
            name="festival_tag_source",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=FestivalTagSource.MANAGER,
        server_default=FestivalTagSource.MANAGER.value,
    )


class AIRecommendation(TimestampMixin, Base):
    """Advisory recommendation emitted by an AI analysis agent. Never mutates stock or orders."""

    __tablename__ = "ai_recommendations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shop_id: Mapped[int] = mapped_column(
        ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False
    )
    report_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("ai_reports.id", ondelete="CASCADE"), index=True, nullable=True
    )
    agent_key: Mapped[str] = mapped_column(
        String(64), index=True, nullable=False, default="weekly_sales", server_default="weekly_sales"
    )
    product_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("products.id", ondelete="SET NULL"), index=True, nullable=True
    )
    category_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"), index=True, nullable=True
    )
    festival_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("festivals.id", ondelete="SET NULL"), index=True, nullable=True
    )
    type: Mapped[RecommendationType] = mapped_column(
        Enum(
            RecommendationType,
            name="recommendation_type",
            values_callable=lambda e: [m.value for m in e],
        ),
        index=True,
        nullable=False,
    )
    title: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    suggested_quantity: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    current_stock: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    reason_text: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    confidence: Mapped[ConfidenceLevel] = mapped_column(
        Enum(
            ConfidenceLevel,
            name="confidence_level",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=ConfidenceLevel.LOW,
        server_default=ConfidenceLevel.LOW.value,
    )
    status: Mapped[RecommendationStatus] = mapped_column(
        Enum(
            RecommendationStatus,
            name="recommendation_status",
            values_callable=lambda e: [m.value for m in e],
        ),
        index=True,
        nullable=False,
        default=RecommendationStatus.NEW,
        server_default=RecommendationStatus.NEW.value,
    )
    decided_by: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    decided_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    dismiss_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    due_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    plan_done: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    plan_done_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    reminder_sent: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )

    # Relationships
    report: Mapped[Optional[AIReport]] = relationship(back_populates="recommendations")


class Alert(TimestampMixin, Base):
    """Operational alerts for low stock, expiry, anomalies, and system events."""

    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shop_id: Mapped[int] = mapped_column(
        ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False
    )
    alert_type: Mapped[AlertType] = mapped_column(
        Enum(AlertType, name="alert_type", values_callable=lambda e: [m.value for m in e]),
        index=True,
        nullable=False,
    )
    severity: Mapped[AlertSeverity] = mapped_column(
        Enum(AlertSeverity, name="alert_severity", values_callable=lambda e: [m.value for m in e]),
        index=True,
        nullable=False,
        default=AlertSeverity.WARNING,
        server_default=AlertSeverity.WARNING.value,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    product_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("products.id", ondelete="SET NULL"), index=True, nullable=True
    )
    batch_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("inventory_batches.id", ondelete="SET NULL"), nullable=True
    )
    is_read: Mapped[bool] = mapped_column(
        Boolean, index=True, nullable=False, default=False, server_default="false"
    )
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    is_resolved: Mapped[bool] = mapped_column(
        Boolean, index=True, nullable=False, default=False, server_default="false"
    )
    resolved_by_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    product: Mapped[Optional[Product]] = relationship(back_populates="alerts")
    batch: Mapped[Optional[InventoryBatch]] = relationship(back_populates="alerts")
    resolved_by: Mapped[Optional[User]] = relationship(back_populates="alerts_resolved")


class AuditLog(TimestampMixin, Base):
    """Audit trail recording significant state changes across all portals."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    shop_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("shops.id", ondelete="SET NULL"), index=True, nullable=True
    )
    actor_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )
    action: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    entity_type: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    entity_id: Mapped[Optional[str]] = mapped_column(String(64), index=True, nullable=True)
    old_values: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    new_values: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(45), nullable=True)

    # Relationships
    actor: Mapped[Optional[User]] = relationship(back_populates="audit_logs")


class EmailDeliveryLog(Base):
    """Deduplication and status log for background emails (never stores passwords)."""

    __tablename__ = "email_delivery_logs"
    __table_args__ = (
        UniqueConstraint("event_key", "recipient_email", name="uq_email_delivery_event_recipient"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shop_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("shops.id", ondelete="SET NULL"), index=True, nullable=True
    )
    event_key: Mapped[str] = mapped_column(String(160), index=True, nullable=False)
    recipient_email: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="SENT", server_default="SENT"
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class EmployeeNotification(Base):
    """In-app order notification scoped to a specific employee with independent read state."""

    __tablename__ = "employee_notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    shop_id: Mapped[int] = mapped_column(
        ForeignKey("shops.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    order_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), index=True, nullable=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    is_read: Mapped[bool] = mapped_column(
        Boolean, index=True, nullable=False, default=False, server_default="false"
    )
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
