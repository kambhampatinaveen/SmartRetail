"""Add created_by_user_id to products table.

Revision ID: 0007_product_created_by
Revises: 0006_inventory_agent
Create Date: 2026-12-19
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007_product_created_by"
down_revision: Union[str, None] = "0006_inventory_agent"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "products",
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
    )
    op.create_index("ix_products_created_by_user_id", "products", ["created_by_user_id"])
    op.create_foreign_key(
        "fk_products_created_by_user_id_users",
        "products",
        "users",
        ["created_by_user_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_products_created_by_user_id_users", "products", type_="foreignkey")
    op.drop_index("ix_products_created_by_user_id", table_name="products")
    op.drop_column("products", "created_by_user_id")
