"""Add multi-shop support: shops table, shop_id across tenant tables, and composite uniques.

Revision ID: 0005_multi_shop
Revises: 0004_ecommerce_phase5
Create Date: 2026-12-19T00:58:00+05:30
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0005_multi_shop"
down_revision: Union[str, None] = "0004_ecommerce_phase5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Tables requiring NOT NULL shop_id after backfilling to Default Shop.
REQUIRED_SHOP_TABLES = [
    "categories",
    "products",
    "inventory",
    "inventory_batches",
    "stock_movements",
    "sales",
    "sale_items",
    "carts",
    "orders",
    "suppliers",
    "purchase_orders",
    "forecasts",
    "ai_reports",
    "alerts",
]

# Tables where shop_id remains nullable (customers have no shop; login audits may be system/customer).
NULLABLE_SHOP_TABLES = [
    "users",
    "audit_logs",
]


def upgrade() -> None:
    # 1. Create shops table (owner_id added with nullable FK to avoid circular insert deadlock).
    op.create_table(
        "shops",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("slug", sa.String(length=160), nullable=False),
        sa.Column("owner_id", sa.Integer(), nullable=True),
        sa.Column("phone", sa.String(length=30), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("address_line1", sa.String(length=255), nullable=False),
        sa.Column("address_line2", sa.String(length=255), nullable=True),
        sa.Column("city", sa.String(length=100), nullable=False),
        sa.Column("state", sa.String(length=100), nullable=False),
        sa.Column("pincode", sa.String(length=10), nullable=False),
        sa.Column("gstin", sa.String(length=32), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("opening_hours", sa.String(length=255), nullable=True),
        sa.Column("logo_url", sa.String(length=500), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], name="fk_shops_owner_id_users", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_shops")),
    )
    op.create_index(op.f("ix_shops_slug"), "shops", ["slug"], unique=True)
    op.create_index(op.f("ix_shops_city"), "shops", ["city"], unique=False)

    # 2. Add must_change_password to users and nullable shop_id to all target tables.
    op.add_column(
        "users",
        sa.Column("must_change_password", sa.Boolean(), server_default="false", nullable=False),
    )

    for tbl in NULLABLE_SHOP_TABLES + REQUIRED_SHOP_TABLES:
        ondelete = "SET NULL" if tbl in NULLABLE_SHOP_TABLES else "CASCADE"
        op.add_column(tbl, sa.Column("shop_id", sa.Integer(), nullable=True))
        op.create_foreign_key(
            f"fk_{tbl}_shop_id_shops",
            tbl,
            "shops",
            ["shop_id"],
            ["id"],
            ondelete=ondelete,
        )
        op.create_index(f"ix_{tbl}_shop_id", tbl, ["shop_id"], unique=False)

    # 3. Create Default Shop for any existing data / existing manager.
    conn = op.get_bind()
    existing_manager_id = conn.execute(
        sa.text("SELECT id FROM users WHERE role = 'manager' ORDER BY id ASC LIMIT 1")
    ).scalar()

    default_shop_id = conn.execute(
        sa.text(
            """
            INSERT INTO shops (name, slug, owner_id, phone, email, address_line1, city, state, pincode, description, opening_hours, is_active)
            VALUES (
                'Default Shop',
                'default-shop',
                :owner_id,
                '9876543210',
                'store@smartretail.local',
                'Main Market Road',
                'Kakinada',
                'Andhra Pradesh',
                '533001',
                'Fresh daily groceries, dairy, bakery, and pantry essentials.',
                '7:00 AM - 10:00 PM',
                true
            )
            RETURNING id
            """
        ),
        {"owner_id": existing_manager_id},
    ).scalar_one()

    # Assign existing managers & employees (NOT customers) to Default Shop.
    conn.execute(
        sa.text(
            "UPDATE users SET shop_id = :sid WHERE role IN ('manager', 'employee') AND shop_id IS NULL"
        ),
        {"sid": default_shop_id},
    )

    # Backfill all tenant tables.
    for tbl in REQUIRED_SHOP_TABLES:
        conn.execute(
            sa.text(f"UPDATE {tbl} SET shop_id = :sid WHERE shop_id IS NULL"),
            {"sid": default_shop_id},
        )
        op.alter_column(tbl, "shop_id", nullable=False)

    # 4. Replace global unique constraints with per-shop composite unique constraints.
    op.drop_constraint("uq_categories_name", "categories", type_="unique")
    op.drop_index("ix_categories_slug", table_name="categories")
    op.create_index("ix_categories_slug", "categories", ["slug"], unique=False)
    op.create_unique_constraint("uq_categories_shop_name", "categories", ["shop_id", "name"])
    op.create_unique_constraint("uq_categories_shop_slug", "categories", ["shop_id", "slug"])

    op.drop_index("ix_products_barcode", table_name="products")
    op.drop_index("ix_products_sku", table_name="products")
    op.create_index("ix_products_barcode", "products", ["barcode"], unique=False)
    op.create_index("ix_products_sku", "products", ["sku"], unique=False)
    op.create_unique_constraint("uq_products_shop_barcode", "products", ["shop_id", "barcode"])
    op.create_unique_constraint("uq_products_shop_sku", "products", ["shop_id", "sku"])

    op.drop_constraint("uq_suppliers_name", "suppliers", type_="unique")
    op.create_unique_constraint("uq_suppliers_shop_name", "suppliers", ["shop_id", "name"])


def downgrade() -> None:
    op.drop_constraint("uq_suppliers_shop_name", "suppliers", type_="unique")
    op.create_unique_constraint("uq_suppliers_name", "suppliers", ["name"])

    op.drop_constraint("uq_products_shop_sku", "products", type_="unique")
    op.drop_constraint("uq_products_shop_barcode", "products", type_="unique")
    op.drop_index("ix_products_sku", table_name="products")
    op.drop_index("ix_products_barcode", table_name="products")
    op.create_index("ix_products_sku", "products", ["sku"], unique=True)
    op.create_index("ix_products_barcode", "products", ["barcode"], unique=True)

    op.drop_constraint("uq_categories_shop_slug", "categories", type_="unique")
    op.drop_constraint("uq_categories_shop_name", "categories", type_="unique")
    op.drop_index("ix_categories_slug", table_name="categories")
    op.create_index("ix_categories_slug", "categories", ["slug"], unique=True)
    op.create_unique_constraint("uq_categories_name", "categories", ["name"])

    for tbl in reversed(NULLABLE_SHOP_TABLES + REQUIRED_SHOP_TABLES):
        op.drop_index(f"ix_{tbl}_shop_id", table_name=tbl)
        op.drop_constraint(f"fk_{tbl}_shop_id_shops", tbl, type_="foreignkey")
        op.drop_column(tbl, "shop_id")

    op.drop_column("users", "must_change_password")

    op.drop_index(op.f("ix_shops_city"), table_name="shops")
    op.drop_index(op.f("ix_shops_slug"), table_name="shops")
    op.drop_table("shops")
