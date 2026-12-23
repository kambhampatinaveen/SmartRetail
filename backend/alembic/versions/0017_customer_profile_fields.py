"""Add optional age and gender columns to users for Customer Account profile.

Revision ID: 0017_customer_profile_fields
Revises: 0016_stock_notify_cancel_returns
Create Date: 2026-12-22
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0017_customer_profile_fields"
down_revision: Union[str, None] = "0016_stock_notify_cancel_returns"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(inspector: sa.Inspector, table: str, column: str) -> bool:
    return any(col["name"] == column for col in inspector.get_columns(table))


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not _has_column(inspector, "users", "age"):
        op.add_column("users", sa.Column("age", sa.Integer(), nullable=True))

    if not _has_column(inspector, "users", "gender"):
        op.add_column("users", sa.Column("gender", sa.String(length=32), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if _has_column(inspector, "users", "gender"):
        op.drop_column("users", "gender")

    if _has_column(inspector, "users", "age"):
        op.drop_column("users", "age")
