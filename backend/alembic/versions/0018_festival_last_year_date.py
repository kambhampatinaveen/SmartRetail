"""Add nullable last_year_date column to festivals table.

Revision ID: 0018_festival_last_year_date
Revises: 0017_customer_profile_fields
Create Date: 2026-12-22
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0018_festival_last_year_date"
down_revision: Union[str, None] = "0017_customer_profile_fields"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(inspector: sa.Inspector, table: str, column: str) -> bool:
    return any(col["name"] == column for col in inspector.get_columns(table))


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not _has_column(inspector, "festivals", "last_year_date"):
        op.add_column("festivals", sa.Column("last_year_date", sa.Date(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if _has_column(inspector, "festivals", "last_year_date"):
        op.drop_column("festivals", "last_year_date")
