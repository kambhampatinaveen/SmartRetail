"""Add product lifecycle status, OOS tracking, and alert read state.

Revision ID: 0006_inventory_agent
Revises: 0005_multi_shop
Create Date: 2026-12-19
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006_inventory_agent"
down_revision: Union[str, None] = "0005_multi_shop"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    product_status_enum = postgresql.ENUM("active", "past", name="product_status")
    product_status_enum.create(op.get_bind(), checkfirst=True)

    # Extend alert_type enum with out_of_stock and past_product
    op.execute("COMMIT")
    op.execute("ALTER TYPE alert_type ADD VALUE IF NOT EXISTS 'out_of_stock'")
    op.execute("ALTER TYPE alert_type ADD VALUE IF NOT EXISTS 'past_product'")
    op.execute("BEGIN")

    op.add_column(
        "products",
        sa.Column(
            "status",
            postgresql.ENUM("active", "past", name="product_status", create_type=False),
            nullable=False,
            server_default="active",
        ),
    )
    op.create_index("ix_products_status", "products", ["status"])
    op.add_column(
        "products",
        sa.Column("past_since", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "products",
        sa.Column("out_of_stock_since", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "products",
        sa.Column(
            "out_of_stock_notifications_sent",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )

    op.add_column(
        "alerts",
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.create_index("ix_alerts_is_read", "alerts", ["is_read"])
    op.add_column(
        "alerts",
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("alerts", "read_at")
    op.drop_index("ix_alerts_is_read", table_name="alerts")
    op.drop_column("alerts", "is_read")

    op.drop_column("products", "out_of_stock_notifications_sent")
    op.drop_column("products", "out_of_stock_since")
    op.drop_column("products", "past_since")
    op.drop_index("ix_products_status", table_name="products")
    op.drop_column("products", "status")

    postgresql.ENUM("active", "past", name="product_status").drop(
        op.get_bind(), checkfirst=True
    )
