"""Add POS idempotency, walk-in customer info, tender fields, and returned_quantity.

Revision ID: 0003_pos_fields
Revises: 0002_supplier_phase3_fields
Create Date: 2026-12-19T00:33:30+05:30
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0003_pos_fields"
down_revision: Union[str, None] = "0002_supplier_phase3_fields"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("sales", sa.Column("idempotency_key", sa.String(length=128), nullable=True))
    op.add_column("sales", sa.Column("customer_name", sa.String(length=150), nullable=True))
    op.add_column("sales", sa.Column("customer_phone", sa.String(length=30), nullable=True))
    op.add_column("sales", sa.Column("amount_received", sa.Numeric(precision=12, scale=2), nullable=True))
    op.add_column("sales", sa.Column("change_returned", sa.Numeric(precision=12, scale=2), nullable=True))
    op.create_index("ix_sales_idempotency_key", "sales", ["idempotency_key"], unique=True)
    op.create_check_constraint(
        "ck_sales_amount_received_non_negative",
        "sales",
        "amount_received IS NULL OR amount_received >= 0",
    )
    op.create_check_constraint(
        "ck_sales_change_returned_non_negative",
        "sales",
        "change_returned IS NULL OR change_returned >= 0",
    )

    op.add_column(
        "sale_items",
        sa.Column("returned_quantity", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_check_constraint(
        "ck_sale_items_returned_quantity_non_negative",
        "sale_items",
        "returned_quantity >= 0",
    )
    op.create_check_constraint(
        "ck_sale_items_returned_quantity_lte_quantity",
        "sale_items",
        "returned_quantity <= quantity",
    )


def downgrade() -> None:
    op.drop_constraint("ck_sale_items_returned_quantity_lte_quantity", "sale_items", type_="check")
    op.drop_constraint("ck_sale_items_returned_quantity_non_negative", "sale_items", type_="check")
    op.drop_column("sale_items", "returned_quantity")

    op.drop_constraint("ck_sales_change_returned_non_negative", "sales", type_="check")
    op.drop_constraint("ck_sales_amount_received_non_negative", "sales", type_="check")
    op.drop_index("ix_sales_idempotency_key", table_name="sales")
    op.drop_column("sales", "change_returned")
    op.drop_column("sales", "amount_received")
    op.drop_column("sales", "customer_phone")
    op.drop_column("sales", "customer_name")
    op.drop_column("sales", "idempotency_key")
