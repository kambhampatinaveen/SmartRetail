"""Add product_images table in Aiven PostgreSQL and backfill existing product image_url rows.

Additive and non-destructive — existing products.image_url values are preserved and mirrored
at position 0 so existing product images continue working.

Revision ID: 0015_product_images
Revises: 0014_email_and_employee_notifs
Create Date: 2026-12-21
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0015_product_images"
down_revision: Union[str, None] = "0014_email_and_employee_notifs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "product_images",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "product_id",
            sa.Integer(),
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("image_url", sa.String(length=1000), nullable=False),
        sa.Column("image_path", sa.String(length=500), nullable=True),
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_product_images_product_id", "product_images", ["product_id"])

    # Backfill existing non-empty products.image_url into product_images at position 0
    op.execute(
        sa.text(
            """
            INSERT INTO product_images (product_id, image_url, image_path, position)
            SELECT id, image_url, NULL, 0
            FROM products
            WHERE image_url IS NOT NULL AND btrim(image_url) <> ''
            """
        )
    )


def downgrade() -> None:
    op.drop_index("ix_product_images_product_id", table_name="product_images")
    op.drop_table("product_images")
