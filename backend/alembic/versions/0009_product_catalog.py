"""Add catalog_products, barcode_lookup_cache, and link products.catalog_product_id.

Also makes products.barcode nullable so items without barcodes ("This product
has no barcode") can be saved cleanly as NULL while preserving uniqueness on
all non-null normalized barcodes.

Revision ID: 0009_product_catalog
Revises: 0008_normalize_barcodes
Create Date: 2026-12-19
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009_product_catalog"
down_revision: Union[str, None] = "0008_normalize_barcodes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()

    catalog_source = postgresql.ENUM(
        "import",
        "external_api",
        "manual",
        name="catalog_source",
        create_type=False,
    )
    op.execute(
        sa.text(
            """
            DO $$ BEGIN
                CREATE TYPE catalog_source AS ENUM ('import', 'external_api', 'manual');
            EXCEPTION WHEN duplicate_object THEN null;
            END $$;
            """
        )
    )

    op.create_table(
        "catalog_products",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("barcode", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("brand", sa.String(length=120), nullable=True),
        sa.Column("size_label", sa.String(length=64), nullable=True),
        sa.Column("category_hint", sa.String(length=120), nullable=True),
        sa.Column("suggested_category_id", sa.Integer(), nullable=True),
        sa.Column("image_url", sa.String(length=500), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("suggested_price", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column(
            "source",
            catalog_source,
            nullable=False,
            server_default="manual",
        ),
        sa.Column("is_verified", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("source_note", sa.String(length=120), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "suggested_price IS NULL OR suggested_price >= 0",
            name="ck_catalog_products_suggested_price_non_negative",
        ),
        sa.ForeignKeyConstraint(
            ["suggested_category_id"], ["categories.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("barcode", name="uq_catalog_products_barcode"),
    )
    op.create_index("ix_catalog_products_barcode", "catalog_products", ["barcode"])
    op.create_index(
        "ix_catalog_products_suggested_category_id",
        "catalog_products",
        ["suggested_category_id"],
    )
    op.create_index("ix_catalog_products_created_by", "catalog_products", ["created_by"])
    op.execute(sa.text("CREATE INDEX ix_catalog_products_lower_name ON catalog_products (lower(name))"))
    op.execute(sa.text("CREATE INDEX ix_catalog_products_lower_brand ON catalog_products (lower(brand))"))

    # Add trigram GIN indexes if pg_trgm is allowed on this PostgreSQL server.
    trgm_ok = False
    nested = bind.begin_nested()
    try:
        bind.execute(sa.text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
        nested.commit()
        trgm_ok = True
    except Exception:
        nested.rollback()

    if trgm_ok:
        op.execute(
            sa.text(
                "CREATE INDEX IF NOT EXISTS ix_catalog_products_name_trgm "
                "ON catalog_products USING gin (lower(name) gin_trgm_ops)"
            )
        )
        op.execute(
            sa.text(
                "CREATE INDEX IF NOT EXISTS ix_catalog_products_brand_trgm "
                "ON catalog_products USING gin (lower(coalesce(brand, '')) gin_trgm_ops)"
            )
        )

    op.create_table(
        "barcode_lookup_cache",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("barcode", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("found", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "fetched_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "barcode", "provider", name="uq_barcode_lookup_cache_bc_provider"
        ),
    )
    op.create_index("ix_barcode_lookup_cache_barcode", "barcode_lookup_cache", ["barcode"])

    # Link shop products to optional catalog entry (existing rows stay NULL).
    op.add_column(
        "products",
        sa.Column("catalog_product_id", sa.Integer(), nullable=True),
    )
    op.create_index(
        "ix_products_catalog_product_id", "products", ["catalog_product_id"]
    )
    op.create_foreign_key(
        "fk_products_catalog_product_id",
        "products",
        "catalog_products",
        ["catalog_product_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # Allow products without barcodes (PostgreSQL UNIQUE permits multiple NULLs).
    op.alter_column("products", "barcode", existing_type=sa.String(length=64), nullable=True)


def downgrade() -> None:
    op.execute(sa.text("UPDATE products SET barcode = 'NO-BC-' || id WHERE barcode IS NULL"))
    op.alter_column("products", "barcode", existing_type=sa.String(length=64), nullable=False)
    op.drop_constraint("fk_products_catalog_product_id", "products", type_="foreignkey")
    op.drop_index("ix_products_catalog_product_id", table_name="products")
    op.drop_column("products", "catalog_product_id")
    op.drop_index("ix_barcode_lookup_cache_barcode", table_name="barcode_lookup_cache")
    op.drop_table("barcode_lookup_cache")
    op.execute(sa.text("DROP INDEX IF EXISTS ix_catalog_products_brand_trgm"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_catalog_products_name_trgm"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_catalog_products_lower_brand"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_catalog_products_lower_name"))
    op.drop_index("ix_catalog_products_created_by", table_name="catalog_products")
    op.drop_index(
        "ix_catalog_products_suggested_category_id", table_name="catalog_products"
    )
    op.drop_index("ix_catalog_products_barcode", table_name="catalog_products")
    op.drop_table("catalog_products")
    op.execute(sa.text("DROP TYPE IF EXISTS catalog_source"))
