"""Add catalog_barcodes, product_barcodes, suggested_purchase_price, and extra_data.

Safely backfills existing catalog_products.barcode -> catalog_barcodes and
products.barcode -> product_barcodes without modifying or deleting any rows.

Revision ID: 0010_multi_barcodes
Revises: 0009_product_catalog
Create Date: 2026-12-19
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.core.barcode import classify_barcode_enum, normalize_barcode

revision: str = "0010_multi_barcodes"
down_revision: Union[str, None] = "0009_product_catalog"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()

    barcode_type_enum = postgresql.ENUM(
        "INTERNAL_CODE128",
        "EAN13",
        "EAN8",
        "UPCA",
        "OTHER",
        name="barcode_type_enum",
        create_type=False,
    )
    op.execute(
        sa.text(
            """
            DO $$ BEGIN
                CREATE TYPE barcode_type_enum AS ENUM (
                    'INTERNAL_CODE128', 'EAN13', 'EAN8', 'UPCA', 'OTHER'
                );
            EXCEPTION WHEN duplicate_object THEN null;
            END $$;
            """
        )
    )

    # Extend catalog_products with suggested_purchase_price and extra_data (JSONB)
    op.add_column(
        "catalog_products",
        sa.Column("suggested_purchase_price", sa.Numeric(precision=12, scale=2), nullable=True),
    )
    op.add_column(
        "catalog_products",
        sa.Column("extra_data", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_check_constraint(
        "ck_catalog_products_suggested_purchase_price_non_negative",
        "catalog_products",
        "suggested_purchase_price IS NULL OR suggested_purchase_price >= 0",
    )

    # Reference catalog barcodes table (multiple barcodes per catalog entry)
    op.create_table(
        "catalog_barcodes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("catalog_product_id", sa.Integer(), nullable=False),
        sa.Column("barcode", sa.String(length=64), nullable=False),
        sa.Column(
            "barcode_type",
            barcode_type_enum,
            nullable=False,
            server_default="OTHER",
        ),
        sa.Column("is_internal", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["catalog_product_id"], ["catalog_products.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("barcode", name="uq_catalog_barcodes_barcode"),
    )
    op.create_index(
        "ix_catalog_barcodes_catalog_product_id",
        "catalog_barcodes",
        ["catalog_product_id"],
    )
    op.create_index("ix_catalog_barcodes_barcode", "catalog_barcodes", ["barcode"])

    # Shop product barcodes table (multiple barcodes per shop product)
    op.create_table(
        "product_barcodes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("shop_id", sa.Integer(), nullable=False),
        sa.Column("barcode", sa.String(length=64), nullable=False),
        sa.Column(
            "barcode_type",
            barcode_type_enum,
            nullable=False,
            server_default="OTHER",
        ),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["shop_id"], ["shops.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "shop_id", "barcode", name="uq_product_barcodes_shop_barcode"
        ),
    )
    op.create_index("ix_product_barcodes_product_id", "product_barcodes", ["product_id"])
    op.create_index("ix_product_barcodes_shop_id", "product_barcodes", ["shop_id"])
    op.create_index("ix_product_barcodes_barcode", "product_barcodes", ["barcode"])

    # Backfill existing catalog_products.barcode -> catalog_barcodes
    cat_rows = bind.execute(
        sa.text("SELECT id, barcode, created_by FROM catalog_products WHERE barcode IS NOT NULL")
    ).all()
    for cid, raw_bc, created_by in cat_rows:
        norm = normalize_barcode(raw_bc)
        if not norm:
            continue
        btype, is_int = classify_barcode_enum(norm)
        bind.execute(
            sa.text(
                """
                INSERT INTO catalog_barcodes (catalog_product_id, barcode, barcode_type, is_internal, created_by)
                VALUES (:cid, :bc, CAST(:btype AS barcode_type_enum), :is_int, :created_by)
                ON CONFLICT (barcode) DO NOTHING
                """
            ),
            {"cid": cid, "bc": norm, "btype": btype, "is_int": is_int, "created_by": created_by},
        )

    # Backfill existing products.barcode -> product_barcodes
    prod_rows = bind.execute(
        sa.text("SELECT id, shop_id, barcode FROM products WHERE barcode IS NOT NULL")
    ).all()
    for pid, shop_id, raw_bc in prod_rows:
        norm = normalize_barcode(raw_bc)
        if not norm:
            continue
        btype, _ = classify_barcode_enum(norm)
        bind.execute(
            sa.text(
                """
                INSERT INTO product_barcodes (product_id, shop_id, barcode, barcode_type, is_primary)
                VALUES (:pid, :shop_id, :bc, CAST(:btype AS barcode_type_enum), true)
                ON CONFLICT (shop_id, barcode) DO NOTHING
                """
            ),
            {"pid": pid, "shop_id": shop_id, "bc": norm, "btype": btype},
        )


def downgrade() -> None:
    op.drop_index("ix_product_barcodes_barcode", table_name="product_barcodes")
    op.drop_index("ix_product_barcodes_shop_id", table_name="product_barcodes")
    op.drop_index("ix_product_barcodes_product_id", table_name="product_barcodes")
    op.drop_table("product_barcodes")
    op.drop_index("ix_catalog_barcodes_barcode", table_name="catalog_barcodes")
    op.drop_index("ix_catalog_barcodes_catalog_product_id", table_name="catalog_barcodes")
    op.drop_table("catalog_barcodes")
    op.drop_constraint(
        "ck_catalog_products_suggested_purchase_price_non_negative",
        "catalog_products",
        type_="check",
    )
    op.drop_column("catalog_products", "extra_data")
    op.drop_column("catalog_products", "suggested_purchase_price")
    op.execute(sa.text("DROP TYPE IF EXISTS barcode_type_enum"))
