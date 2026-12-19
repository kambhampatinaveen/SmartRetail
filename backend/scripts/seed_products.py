"""Idempotent sample product seed helper for the single Sai SmartRetail store.

NOTE: Do not use this script to create demo shops or demo managers.
Use `scripts/reset_database.py --yes --with-sample-data` to wipe and reseed.

Usage:
    cd backend
    .venv\\Scripts\\python.exe scripts/seed_products.py
"""

from __future__ import annotations

import html
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.bootstrap import (  # noqa: E402
    bootstrap_default_store_and_manager,
    ensure_default_categories,
    get_default_shop,
)
from app.core.config import settings  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models.catalog import Category, Product  # noqa: E402
from app.models.enums import StockMovementType, UserRole  # noqa: E402
from app.models.inventory import Inventory, InventoryBatch, StockMovement  # noqa: E402
from app.models.procurement import Supplier  # noqa: E402
from app.models.shop import Shop  # noqa: E402
from app.models.user import User  # noqa: E402

SAMPLE_CATEGORIES = [
    ("Books", "books", "Books, notebooks, stationery, and reading essentials."),
    ("Clothes", "clothes", "Everyday apparel, accessories, and wearables."),
    ("Snacks", "snacks", "Chips, biscuits, noodles, and quick bites."),
    ("Groceries", "groceries", "Dairy, staples, rice, oil, beverages, and daily needs."),
]

SAMPLE_SUPPLIERS = [
    {
        "name": "Amul Dairy & Grocery Distributors",
        "contact_name": "Rajesh Patel",
        "email": "orders@amuldist.example",
        "phone": "+91 98200 11223",
        "address": "Plot 14, Cold Chain Park, Kakinada",
        "products_supplied": "Milk, Butter, Paneer, Rice, Atta, Oil, Tea",
        "delivery_time_days": 1,
    },
    {
        "name": "Metro Snacks & FMCG",
        "contact_name": "Arjun Verma",
        "email": "desk@metrofmcg.example",
        "phone": "+91 98111 33445",
        "address": "Sector 18 Logistics Hub, Vijayawada",
        "products_supplied": "Chips, Biscuits, Noodles, Chocolates, Popcorn",
        "delivery_time_days": 2,
    },
    {
        "name": "Campus Books & Apparel",
        "contact_name": "Meera Nair",
        "email": "supply@campusba.example",
        "phone": "+91 98450 22334",
        "address": "Main Market Road, Kakinada",
        "products_supplied": "Books, Notebooks, T-Shirts, Shirts, Caps",
        "delivery_time_days": 3,
    },
]

# (name, barcode, category_slug, price, purchase_price, unit, stock, min_stock, days_to_expiry)
SAMPLE_PRODUCTS: list[
    tuple[str, str, str, Decimal, Decimal, str, int, int, int | None]
] = [
    # Snacks (5)
    ("Lays Chips", "8901491200018", "snacks", Decimal("20.00"), Decimal("15.00"), "52g", 50, 10, 120),
    ("Digestive Wheat Biscuits", "8901491200025", "snacks", Decimal("60.00"), Decimal("46.00"), "250g", 42, 15, 180),
    ("Masala Instant Noodles", "8901491200032", "snacks", Decimal("14.00"), Decimal("11.00"), "70g", 150, 40, 210),
    ("Butter Popcorn Pack", "8901491200049", "snacks", Decimal("35.00"), Decimal("24.00"), "90g", 8, 12, 150),
    ("Salted Peanuts", "8901491200056", "snacks", Decimal("40.00"), Decimal("29.00"), "150g", 30, 10, 180),
    # Groceries (5)
    ("Amul Milk", "8901262010016", "groceries", Decimal("30.00"), Decimal("25.00"), "500ml", 100, 20, 3),
    ("Whole Wheat Bread", "8901491100011", "groceries", Decimal("48.00"), Decimal("36.00"), "400g", 26, 10, 4),
    ("Aged Basmati Rice", "8901725100022", "groceries", Decimal("180.00"), Decimal("148.00"), "1kg", 40, 12, 365),
    ("Refined Sunflower Oil", "8901725100039", "groceries", Decimal("155.00"), Decimal("132.00"), "1L", 10, 10, 240),
    ("Assam Gold Tea", "8901030700012", "groceries", Decimal("165.00"), Decimal("132.00"), "250g", 35, 10, 365),
    # Books (5)
    ("Atomic Habits Paperback", "9781847941831", "books", Decimal("499.00"), Decimal("360.00"), "book", 18, 5, None),
    ("Classic Spiral Notebook", "8909001000011", "books", Decimal("85.00"), Decimal("58.00"), "200 pages", 60, 15, None),
    ("Python Crash Course", "9781718502703", "books", Decimal("899.00"), Decimal("690.00"), "book", 7, 5, None),
    ("Watercolor Sketchbook", "8909001000028", "books", Decimal("190.00"), Decimal("135.00"), "A4 pad", 22, 6, None),
    ("Daily Planner 2027", "8909001000035", "books", Decimal("240.00"), Decimal("165.00"), "hardcover", 14, 5, None),
    # Clothes (5)
    ("Cotton Crew T-Shirt", "8908001000014", "clothes", Decimal("399.00"), Decimal("260.00"), "M", 25, 8, None),
    ("Classic Denim Jeans", "8908001000021", "clothes", Decimal("1199.00"), Decimal("820.00"), "32", 12, 4, None),
    ("Linen Casual Shirt", "8908001000038", "clothes", Decimal("899.00"), Decimal("610.00"), "L", 16, 5, None),
    ("Ankle Sports Socks", "8908001000045", "clothes", Decimal("149.00"), Decimal("90.00"), "3-pack", 40, 12, None),
    ("Canvas Baseball Cap", "8908001000052", "clothes", Decimal("249.00"), Decimal("150.00"), "free size", 9, 6, None),
]

CATEGORY_ACCENTS: dict[str, tuple[str, str]] = {
    "books": ("#eef2ff", "#111111"),
    "clothes": ("#f7f8fa", "#2f63ff"),
    "snacks": ("#eef2ff", "#1f4fe0"),
    "groceries": ("#f4f5f7", "#2f63ff"),
}


def _ensure_product_svg(
    out_dir: Path,
    barcode: str,
    product_name: str,
    category_name: str,
    unit: str,
    cat_slug: str,
) -> str:
    out_dir.mkdir(parents=True, exist_ok=True)
    filename = f"seed-{barcode}.svg"
    path = out_dir / filename
    if not path.exists():
        bg, accent = CATEGORY_ACCENTS.get(cat_slug, ("#eef2ff", "#2f63ff"))
        words = product_name.upper().split()
        lines: list[str] = []
        cur = ""
        for word in words:
            candidate = f"{cur} {word}".strip()
            if len(candidate) <= 13:
                cur = candidate
            else:
                if cur:
                    lines.append(cur)
                cur = word
        if cur:
            lines.append(cur)
        lines = lines[:3]
        text_y_start = 240 - (len(lines) - 1) * 26
        text_svg = "\n".join(
            f'  <text x="48" y="{text_y_start + i * 50}" font-family="Impact, Arial Narrow, sans-serif" '
            f'font-size="44" fill="#111111" letter-spacing="0.5">{html.escape(line)}</text>'
            for i, line in enumerate(lines)
        )
        svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="480" height="480" viewBox="0 0 480 480">
  <rect width="480" height="480" fill="{bg}"/>
  <rect x="24" y="24" width="432" height="432" fill="none" stroke="#d9dbe0" stroke-width="2"/>
  <rect x="48" y="48" width="52" height="8" fill="{accent}"/>
  <text x="48" y="88" font-family="monospace" font-size="14" font-weight="600" fill="#5d6270" letter-spacing="2">{html.escape(category_name.upper())}</text>
  <circle cx="384" cy="112" r="34" fill="{accent}" opacity="0.14"/>
  <circle cx="384" cy="112" r="14" fill="{accent}"/>
{text_svg}
  <line x1="48" y1="396" x2="432" y2="396" stroke="#d9dbe0" stroke-width="1.5"/>
  <text x="48" y="426" font-family="monospace" font-size="14" font-weight="600" fill="{accent}" letter-spacing="2">{html.escape(unit.upper())}</text>
  <text x="432" y="426" text-anchor="end" font-family="monospace" font-size="12" fill="#6b6f78" letter-spacing="2">SAI SMARTRETAIL</text>
</svg>
"""
        path.write_text(svg, encoding="utf-8")
    return f"/uploads/products/{filename}"


def seed_sample_products(db: Session, shop: Shop) -> tuple[int, int, int]:
    """Seed sample categories, suppliers, and ~20 products into the given shop."""
    created_categories = 0
    created_suppliers = 0
    created_products = 0

    manager = db.scalar(
        select(User)
        .where(User.shop_id == shop.id, User.role == UserRole.MANAGER)
        .order_by(User.id.asc())
    )
    actor_id = manager.id if manager else None

    cat_map: dict[str, Category] = {}
    for name, slug, desc in SAMPLE_CATEGORIES:
        existing_cat = db.scalar(
            select(Category).where(Category.shop_id == shop.id, Category.slug == slug)
        )
        if existing_cat is None:
            existing_cat = Category(
                shop_id=shop.id,
                name=name,
                slug=slug,
                description=desc,
                is_active=True,
            )
            db.add(existing_cat)
            db.flush()
            created_categories += 1
        cat_map[slug] = existing_cat

    supplier_map: dict[str, Supplier] = {}
    for spec in SAMPLE_SUPPLIERS:
        existing_sup = db.scalar(
            select(Supplier).where(Supplier.shop_id == shop.id, Supplier.name == spec["name"])
        )
        if existing_sup is None:
            existing_sup = Supplier(shop_id=shop.id, **spec, is_active=True)
            db.add(existing_sup)
            db.flush()
            created_suppliers += 1
        supplier_map[spec["name"]] = existing_sup

    cat_supplier_link = {
        "groceries": supplier_map["Amul Dairy & Grocery Distributors"].id,
        "snacks": supplier_map["Metro Snacks & FMCG"].id,
        "books": supplier_map["Campus Books & Apparel"].id,
        "clothes": supplier_map["Campus Books & Apparel"].id,
    }

    images_dir = Path(settings.UPLOAD_DIR) / "products"
    today = date.today()
    for idx, (
        name,
        barcode,
        cat_slug,
        price,
        purchase_price,
        unit,
        stock,
        min_stock,
        days_to_expiry,
    ) in enumerate(SAMPLE_PRODUCTS, start=1):
        if (
            db.scalar(
                select(Product.id).where(
                    Product.shop_id == shop.id,
                    Product.barcode == barcode,
                )
            )
            is not None
        ):
            continue

        category = cat_map[cat_slug]
        image_url = _ensure_product_svg(images_dir, barcode, name, category.name, unit, cat_slug)

        product = Product(
            shop_id=shop.id,
            name=name,
            barcode=barcode,
            sku=f"SSR-{idx:04d}",
            category_id=category.id,
            price=price,
            purchase_price=purchase_price,
            unit=unit,
            image_url=image_url,
            min_stock=min_stock,
            is_active=True,
        )
        db.add(product)
        db.flush()

        db.add(
            Inventory(
                shop_id=shop.id,
                product_id=product.id,
                available_quantity=stock,
                reserved_quantity=0,
                reorder_point=min_stock,
            )
        )

        batch = InventoryBatch(
            shop_id=shop.id,
            product_id=product.id,
            supplier_id=cat_supplier_link[cat_slug],
            batch_number=f"SEED-{product.id:03d}-01",
            quantity_received=stock,
            quantity_remaining=stock,
            unit_cost=purchase_price,
            expiry_date=(today + timedelta(days=days_to_expiry)) if days_to_expiry else None,
        )
        db.add(batch)
        db.flush()

        db.add(
            StockMovement(
                shop_id=shop.id,
                product_id=product.id,
                batch_id=batch.id,
                movement_type=StockMovementType.PURCHASE_IN,
                quantity_change=stock,
                reference_type="seed",
                reference_id=product.id,
                performed_by_id=actor_id,
                notes="Initial sample seed stock",
            )
        )
        created_products += 1

    db.commit()
    return created_categories, created_suppliers, created_products


def main() -> int:
    bootstrap_default_store_and_manager()
    with SessionLocal() as db:
        shop = get_default_shop(db)
        cats, sups, prods = seed_sample_products(db, shop)
    print(
        f"Seed complete for '{shop.name}': created {cats} categories, "
        f"{sups} suppliers, {prods} products."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
