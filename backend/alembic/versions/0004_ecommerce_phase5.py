"""Add addresses, order_status_history, Razorpay fields, and order lifecycle enum values.

Revision ID: 0004_ecommerce_phase5
Revises: 0003_pos_fields
Create Date: 2026-12-19T00:39:30+05:30
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0004_ecommerce_phase5"
down_revision: Union[str, None] = "0003_pos_fields"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Extend PostgreSQL enum outside transaction block.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE order_status ADD VALUE IF NOT EXISTS 'packed'")
        op.execute("ALTER TYPE order_status ADD VALUE IF NOT EXISTS 'out_for_delivery'")
        op.execute("ALTER TYPE order_status ADD VALUE IF NOT EXISTS 'ready_for_pickup'")
        op.execute("ALTER TYPE order_status ADD VALUE IF NOT EXISTS 'completed'")

    op.create_table(
        "addresses",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("phone", sa.String(length=30), nullable=False),
        sa.Column("line1", sa.String(length=255), nullable=False),
        sa.Column("line2", sa.String(length=255), nullable=True),
        sa.Column("city", sa.String(length=100), nullable=False),
        sa.Column("state", sa.String(length=100), nullable=False),
        sa.Column("pincode", sa.String(length=20), nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_addresses_user_id_users"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_addresses")),
    )
    op.create_index(op.f("ix_addresses_user_id"), "addresses", ["user_id"], unique=False)

    op.add_column("orders", sa.Column("address_id", sa.Integer(), nullable=True))
    op.add_column("orders", sa.Column("fulfillment_type", sa.String(length=20), server_default="delivery", nullable=False))
    op.add_column("orders", sa.Column("payment_method", sa.String(length=20), server_default="cod", nullable=False))
    op.add_column("orders", sa.Column("razorpay_order_id", sa.String(length=128), nullable=True))
    op.add_column("orders", sa.Column("payment_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("orders", sa.Column("refund_required", sa.Boolean(), server_default="false", nullable=False))
    op.create_foreign_key(op.f("fk_orders_address_id_addresses"), "orders", "addresses", ["address_id"], ["id"], ondelete="SET NULL")
    op.create_index(op.f("ix_orders_razorpay_order_id"), "orders", ["razorpay_order_id"], unique=True)
    op.create_index(op.f("ix_orders_payment_expires_at"), "orders", ["payment_expires_at"], unique=False)

    op.add_column("payments", sa.Column("razorpay_order_id", sa.String(length=128), nullable=True))
    op.add_column("payments", sa.Column("razorpay_payment_id", sa.String(length=128), nullable=True))
    op.add_column("payments", sa.Column("razorpay_signature", sa.String(length=256), nullable=True))
    op.create_index(op.f("ix_payments_razorpay_order_id"), "payments", ["razorpay_order_id"], unique=False)
    op.create_unique_constraint(op.f("uq_payments_razorpay_payment_id"), "payments", ["razorpay_payment_id"])

    existing_order_status = postgresql.ENUM(name="order_status", create_type=False)
    op.create_table(
        "order_status_history",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.Integer(), nullable=False),
        sa.Column("status", existing_order_status, nullable=False),
        sa.Column("changed_by_id", sa.Integer(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["changed_by_id"], ["users.id"], name=op.f("fk_order_status_history_changed_by_id_users"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], name=op.f("fk_order_status_history_order_id_orders"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_status_history")),
    )
    op.create_index(op.f("ix_order_status_history_order_id"), "order_status_history", ["order_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_order_status_history_order_id"), table_name="order_status_history")
    op.drop_table("order_status_history")

    op.drop_constraint(op.f("uq_payments_razorpay_payment_id"), "payments", type_="unique")
    op.drop_index(op.f("ix_payments_razorpay_order_id"), table_name="payments")
    op.drop_column("payments", "razorpay_signature")
    op.drop_column("payments", "razorpay_payment_id")
    op.drop_column("payments", "razorpay_order_id")

    op.drop_index(op.f("ix_orders_payment_expires_at"), table_name="orders")
    op.drop_index(op.f("ix_orders_razorpay_order_id"), table_name="orders")
    op.drop_constraint(op.f("fk_orders_address_id_addresses"), "orders", type_="foreignkey")
    op.drop_column("orders", "refund_required")
    op.drop_column("orders", "payment_expires_at")
    op.drop_column("orders", "razorpay_order_id")
    op.drop_column("orders", "payment_method")
    op.drop_column("orders", "fulfillment_type")
    op.drop_column("orders", "address_id")

    op.drop_index(op.f("ix_addresses_user_id"), table_name="addresses")
    op.drop_table("addresses")
