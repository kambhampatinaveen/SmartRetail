"""Add stock_notifications, return_requests, return_request_items, and order cancel/delivery timestamps.

Additive and non-destructive — preserves all existing rows.

Revision ID: 0016_stock_notify_cancel_returns
Revises: 0015_product_images
Create Date: 2026-12-21
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0016_stock_notify_cancel_returns"
down_revision: Union[str, None] = "0015_product_images"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Orders: cancellation reason/timestamp and delivery timestamp (for 48h return window)
    op.add_column("orders", sa.Column("cancel_reason", sa.Text(), nullable=True))
    op.add_column(
        "orders",
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "orders",
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
    )

    # 2. Stock notifications ("Notify me" when product returns from 0 to >0)
    op.create_table(
        "stock_notifications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "shop_id",
            sa.Integer(),
            sa.ForeignKey("shops.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "product_id",
            sa.Integer(),
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "customer_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_stock_notifications_shop_id", "stock_notifications", ["shop_id"])
    op.create_index("ix_stock_notifications_product_id", "stock_notifications", ["product_id"])
    op.create_index("ix_stock_notifications_customer_id", "stock_notifications", ["customer_id"])
    op.create_index(
        "uq_stock_notifications_active_prod_cust",
        "stock_notifications",
        ["product_id", "customer_id"],
        unique=True,
        postgresql_where=sa.text("notified_at IS NULL"),
    )

    # 3. Return requests & items (48h customer online order returns)
    op.create_table(
        "return_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "shop_id",
            sa.Integer(),
            sa.ForeignKey("shops.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "order_id",
            sa.Integer(),
            sa.ForeignKey("orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "customer_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default="REQUESTED",
            nullable=False,
        ),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column(
            "refund_amount",
            sa.Numeric(12, 2),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "reviewed_by_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('REQUESTED', 'CONFIRMED', 'REJECTED')",
            name="ck_return_requests_status",
        ),
        sa.CheckConstraint("refund_amount >= 0", name="ck_return_requests_refund_non_negative"),
    )
    op.create_index("ix_return_requests_shop_id", "return_requests", ["shop_id"])
    op.create_index("ix_return_requests_order_id", "return_requests", ["order_id"])
    op.create_index("ix_return_requests_customer_id", "return_requests", ["customer_id"])
    op.create_index("ix_return_requests_status", "return_requests", ["status"])

    op.create_table(
        "return_request_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "return_request_id",
            sa.Integer(),
            sa.ForeignKey("return_requests.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "order_item_id",
            sa.Integer(),
            sa.ForeignKey("order_items.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "product_id",
            sa.Integer(),
            sa.ForeignKey("products.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("line_total", sa.Numeric(12, 2), nullable=False),
        sa.Column("is_sellable", sa.Boolean(), nullable=True),
        sa.Column(
            "restocked",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
        sa.UniqueConstraint(
            "return_request_id",
            "order_item_id",
            name="uq_return_request_items_req_item",
        ),
        sa.CheckConstraint("quantity > 0", name="ck_return_request_items_qty_positive"),
        sa.CheckConstraint("unit_price >= 0", name="ck_return_request_items_price_non_neg"),
        sa.CheckConstraint("line_total >= 0", name="ck_return_request_items_total_non_neg"),
    )
    op.create_index(
        "ix_return_request_items_return_request_id",
        "return_request_items",
        ["return_request_id"],
    )
    op.create_index(
        "ix_return_request_items_order_item_id",
        "return_request_items",
        ["order_item_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_return_request_items_order_item_id", table_name="return_request_items")
    op.drop_index(
        "ix_return_request_items_return_request_id",
        table_name="return_request_items",
    )
    op.drop_table("return_request_items")

    op.drop_index("ix_return_requests_status", table_name="return_requests")
    op.drop_index("ix_return_requests_customer_id", table_name="return_requests")
    op.drop_index("ix_return_requests_order_id", table_name="return_requests")
    op.drop_index("ix_return_requests_shop_id", table_name="return_requests")
    op.drop_table("return_requests")

    op.drop_index("uq_stock_notifications_active_prod_cust", table_name="stock_notifications")
    op.drop_index("ix_stock_notifications_customer_id", table_name="stock_notifications")
    op.drop_index("ix_stock_notifications_product_id", table_name="stock_notifications")
    op.drop_index("ix_stock_notifications_shop_id", table_name="stock_notifications")
    op.drop_table("stock_notifications")

    op.drop_column("orders", "delivered_at")
    op.drop_column("orders", "cancelled_at")
    op.drop_column("orders", "cancel_reason")
