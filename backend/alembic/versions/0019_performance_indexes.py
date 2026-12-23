"""Add composite indexes on frequently filtered columns for lower query latency.

Revision ID: 0019_performance_indexes
Revises: 0018_festival_last_year_date
Create Date: 2026-12-22
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0019_performance_indexes"
down_revision: Union[str, None] = "0018_festival_last_year_date"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_INDEXES: list[tuple[str, str, list[str]]] = [
    ("ix_sales_shop_sold_status", "sales", ["shop_id", "sold_at", "status"]),
    ("ix_sale_items_product_sale", "sale_items", ["product_id", "sale_id"]),
    ("ix_orders_shop_status_placed", "orders", ["shop_id", "status", "placed_at"]),
    ("ix_order_items_product_order", "order_items", ["product_id", "order_id"]),
    (
        "ix_products_shop_status_active_cat_demo",
        "products",
        ["shop_id", "status", "is_active", "category_id", "is_demo"],
    ),
    ("ix_fest_tags_shop_fest", "product_festival_tags", ["shop_id", "festival_id"]),
    ("ix_alerts_shop_read_created", "alerts", ["shop_id", "is_read", "created_at"]),
]


def _has_index(inspector: sa.Inspector, table: str, name: str) -> bool:
    return any(idx.get("name") == name for idx in inspector.get_indexes(table))


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for idx_name, table_name, cols in _INDEXES:
        if not _has_index(inspector, table_name, idx_name):
            op.create_index(idx_name, table_name, cols, unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for idx_name, table_name, _ in _INDEXES:
        if _has_index(inspector, table_name, idx_name):
            op.drop_index(idx_name, table_name=table_name)
