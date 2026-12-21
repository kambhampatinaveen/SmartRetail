"""Add email_delivery_logs and employee_notifications tables.

Additive only — does not delete or reset any existing data.

Revision ID: 0014_email_and_employee_notifs
Revises: 0013_google_oauth_customers
Create Date: 2026-12-21
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0014_email_and_employee_notifs"
down_revision: Union[str, None] = "0013_google_oauth_customers"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "email_delivery_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("shop_id", sa.Integer(), sa.ForeignKey("shops.id", ondelete="SET NULL"), nullable=True),
        sa.Column("event_key", sa.String(length=160), nullable=False),
        sa.Column("recipient_email", sa.String(length=255), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="SENT", nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "event_key", "recipient_email", name="uq_email_delivery_event_recipient"
        ),
    )
    op.create_index("ix_email_delivery_logs_shop_id", "email_delivery_logs", ["shop_id"])
    op.create_index("ix_email_delivery_logs_event_key", "email_delivery_logs", ["event_key"])
    op.create_index("ix_email_delivery_logs_recipient_email", "email_delivery_logs", ["recipient_email"])

    op.create_table(
        "employee_notifications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("shop_id", sa.Integer(), sa.ForeignKey("shops.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id", ondelete="CASCADE"), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("is_read", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_employee_notifications_shop_id", "employee_notifications", ["shop_id"])
    op.create_index("ix_employee_notifications_user_id", "employee_notifications", ["user_id"])
    op.create_index("ix_employee_notifications_order_id", "employee_notifications", ["order_id"])
    op.create_index("ix_employee_notifications_is_read", "employee_notifications", ["is_read"])


def downgrade() -> None:
    op.drop_index("ix_employee_notifications_is_read", table_name="employee_notifications")
    op.drop_index("ix_employee_notifications_order_id", table_name="employee_notifications")
    op.drop_index("ix_employee_notifications_user_id", table_name="employee_notifications")
    op.drop_index("ix_employee_notifications_shop_id", table_name="employee_notifications")
    op.drop_table("employee_notifications")

    op.drop_index("ix_email_delivery_logs_recipient_email", table_name="email_delivery_logs")
    op.drop_index("ix_email_delivery_logs_event_key", table_name="email_delivery_logs")
    op.drop_index("ix_email_delivery_logs_shop_id", table_name="email_delivery_logs")
    op.drop_table("email_delivery_logs")
