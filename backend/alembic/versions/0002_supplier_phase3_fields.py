"""Add products_supplied and delivery_time_days columns to suppliers.

Revision ID: 0002_supplier_phase3_fields
Revises: 0001_initial_schema
Create Date: 2026-12-19T00:27:00+05:30
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0002_supplier_phase3_fields"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("suppliers", sa.Column("products_supplied", sa.Text(), nullable=True))
    op.add_column("suppliers", sa.Column("delivery_time_days", sa.Integer(), nullable=True))
    op.create_check_constraint(
        "ck_suppliers_delivery_time_days_non_negative",
        "suppliers",
        "delivery_time_days IS NULL OR delivery_time_days >= 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_suppliers_delivery_time_days_non_negative",
        "suppliers",
        type_="check",
    )
    op.drop_column("suppliers", "delivery_time_days")
    op.drop_column("suppliers", "products_supplied")
