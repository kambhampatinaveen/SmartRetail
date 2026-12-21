"""Idempotent importer for backend/ai_data/smartretail_sales_history.csv (2023-2025).

Uses existing tables and columns ONLY (zero schema changes):
- sales (is_demo=True, receipt_number="AIHIST-YYYYMMDD",
         idempotency_key="ai_history_2023_2025:YYYY-MM-DD",
         notes="AI_HISTORY_IMPORT:smartretail_sales_history.csv")
- sale_items (is_demo=True, positive units_sold > 0 only due to DB CHECK constraint)
- categories (reuses Groceries/Snacks, creates 10 missing categories)
- products (sku="SRF001".."SRF030", is_active=True, status=ACTIVE, is_demo=True)

Safety guarantees:
- NEVER changes inventory stock or stock_movements.
- NEVER creates orders, emails, or alerts/notifications.
- NEVER imports the same date twice (idempotent via idempotency_key).
- Supports --wipe to cleanly remove only rows created by this script.

Usage:
  python -m scripts.import_ai_sales_history
  python -m scripts.import_ai_sales_history --wipe
"""

from __future__ import annotations

import argparse
import re
from datetime import datetime, time, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy import delete, insert, select

from app.core.bootstrap import get_default_shop
from app.core.config import settings
from app.db.session import SessionLocal
from app.models.catalog import Category, Product
from app.models.enums import ProductStatus, SaleStatus
from app.models.sales import Sale, SaleItem

IMPORT_NOTE = "AI_HISTORY_IMPORT:smartretail_sales_history.csv"
IDEMPOTENCY_PREFIX = "ai_history_2023_2025:"
CSV_PATH = Path(__file__).resolve().parents[1] / "ai_data" / "smartretail_sales_history.csv"

SUGGESTED_PRICES: dict[str, Decimal] = {
    "SRF001": Decimal("320.00"),
    "SRF002": Decimal("240.00"),
    "SRF003": Decimal("145.00"),
    "SRF004": Decimal("45.00"),
    "SRF005": Decimal("450.00"),
    "SRF006": Decimal("300.00"),
    "SRF007": Decimal("180.00"),
    "SRF008": Decimal("150.00"),
    "SRF009": Decimal("120.00"),
    "SRF010": Decimal("50.00"),
    "SRF011": Decimal("220.00"),
    "SRF012": Decimal("60.00"),
    "SRF013": Decimal("40.00"),
    "SRF014": Decimal("20.00"),
    "SRF015": Decimal("180.00"),
    "SRF016": Decimal("65.00"),
    "SRF017": Decimal("350.00"),
    "SRF018": Decimal("450.00"),
    "SRF019": Decimal("95.00"),
    "SRF020": Decimal("799.00"),
    "SRF021": Decimal("1499.00"),
    "SRF022": Decimal("260.00"),
    "SRF023": Decimal("55.00"),
    "SRF024": Decimal("699.00"),
    "SRF025": Decimal("64.00"),
    "SRF026": Decimal("38.00"),
    "SRF027": Decimal("130.00"),
    "SRF028": Decimal("35.00"),
    "SRF029": Decimal("35.00"),
    "SRF030": Decimal("40.00"),
}


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")


def wipe_imported_history() -> None:
    db = SessionLocal()
    try:
        sale_ids = db.scalars(
            select(Sale.id).where(Sale.is_demo.is_(True), Sale.notes == IMPORT_NOTE)
        ).all()
        if sale_ids:
            db.execute(delete(SaleItem).where(SaleItem.sale_id.in_(sale_ids)))
            db.execute(delete(Sale).where(Sale.id.in_(sale_ids)))
        prod_del = db.execute(
            delete(Product).where(Product.is_demo.is_(True), Product.sku.like("SRF%"))
        )
        db.commit()
        print(f"Wiped {len(sale_ids)} imported sales and {prod_del.rowcount or 0} SRF products.")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def import_history() -> None:
    if not CSV_PATH.is_file():
        raise FileNotFoundError(f"Missing CSV file at {CSV_PATH}")

    df = pd.read_csv(CSV_PATH)
    df["date"] = pd.to_datetime(df["date"]).dt.date
    tz = ZoneInfo(settings.STORE_TIMEZONE)

    db = SessionLocal()
    try:
        shop = get_default_shop(db)

        # 1. Ensure categories exist (reuse existing by name, case-insensitive)
        existing_cats = {
            c.name.strip().lower(): c
            for c in db.scalars(select(Category).where(Category.shop_id == shop.id)).all()
        }
        cats_created = 0
        for cat_name in sorted(df["category"].dropna().unique()):
            key = str(cat_name).strip().lower()
            if key not in existing_cats:
                cat = Category(
                    shop_id=shop.id,
                    name=str(cat_name).strip(),
                    slug=_slugify(str(cat_name)),
                    description="Imported for AI Intelligence sample sales history",
                    is_active=True,
                )
                db.add(cat)
                db.flush()
                existing_cats[key] = cat
                cats_created += 1

        # 2. Match or create SRF001..SRF030 products (active, is_demo=True -> hidden from customers)
        existing_by_sku = {
            (p.sku or "").strip().upper(): p
            for p in db.scalars(
                select(Product).where(Product.shop_id == shop.id, Product.sku.is_not(None))
            ).all()
        }
        existing_by_name = {
            p.name.strip().lower(): p
            for p in db.scalars(select(Product).where(Product.shop_id == shop.id)).all()
        }

        prod_map: dict[str, Product] = {}
        prods_created = 0
        unique_prods = (
            df[["product_id", "product_name", "category"]]
            .drop_duplicates()
            .sort_values("product_id")
        )
        for row in unique_prods.itertuples(index=False):
            sku = str(row.product_id).strip().upper()
            name = str(row.product_name).strip()
            cat = existing_cats[str(row.category).strip().lower()]
            price = SUGGESTED_PRICES.get(sku, Decimal("100.00"))
            purchase_price = (price * Decimal("0.75")).quantize(Decimal("0.01"))

            prod = existing_by_sku.get(sku) or existing_by_name.get(name.lower())
            if prod is None:
                prod = Product(
                    shop_id=shop.id,
                    category_id=cat.id,
                    name=name,
                    sku=sku,
                    barcode=None,
                    description="Sample AI Intelligence catalog product (2023-2025 history)",
                    price=price,
                    purchase_price=purchase_price,
                    unit="unit",
                    min_stock=5,
                    is_active=True,
                    status=ProductStatus.ACTIVE,
                    is_demo=True,
                )
                db.add(prod)
                db.flush()
                prods_created += 1
            else:
                if not prod.sku:
                    prod.sku = sku
                # Ensure requested active state for imported SRF demo products
                if prod.is_demo and (prod.sku or "").startswith("SRF"):
                    prod.is_active = True
                    prod.status = ProductStatus.ACTIVE
                    prod.price = price
                    prod.purchase_price = purchase_price
            prod_map[sku] = prod

        db.commit()

        # 3. Determine dates already imported (strict idempotency)
        existing_keys = set(
            db.scalars(
                select(Sale.idempotency_key).where(
                    Sale.shop_id == shop.id,
                    Sale.idempotency_key.like(f"{IDEMPOTENCY_PREFIX}%"),
                )
            ).all()
        )

        # Keep only positive units_sold rows (sale_items CHECK quantity > 0)
        pos_df = df[df["units_sold"] > 0].copy()
        pos_df["sku"] = pos_df["product_id"].astype(str).str.strip().str.upper()

        sales_to_insert: list[dict] = []
        items_by_idem: dict[str, list[dict]] = {}

        for sale_date, grp in pos_df.groupby("date", sort=True):
            idem_key = f"{IDEMPOTENCY_PREFIX}{sale_date.isoformat()}"
            if idem_key in existing_keys:
                continue

            receipt_num = f"AIHIST-{sale_date.strftime('%Y%m%d')}"
            sold_at = datetime.combine(sale_date, time(12, 0), tzinfo=tz).astimezone(timezone.utc)

            day_total = Decimal("0.00")
            day_items: list[dict] = []
            for r in grp.itertuples(index=False):
                prod = prod_map[r.sku]
                qty = int(r.units_sold)
                unit_price = Decimal(str(prod.price)).quantize(Decimal("0.01"))
                line_total = (unit_price * qty).quantize(Decimal("0.01"))
                day_total += line_total
                day_items.append(
                    {
                        "shop_id": shop.id,
                        "product_id": prod.id,
                        "batch_id": None,
                        "quantity": qty,
                        "returned_quantity": 0,
                        "unit_price": unit_price,
                        "discount_amount": Decimal("0.00"),
                        "line_total": line_total,
                        "is_demo": True,
                    }
                )

            sales_to_insert.append(
                {
                    "shop_id": shop.id,
                    "receipt_number": receipt_num,
                    "idempotency_key": idem_key,
                    "cashier_id": None,
                    "customer_id": None,
                    "customer_name": "AI Sample History",
                    "customer_phone": None,
                    "status": SaleStatus.COMPLETED,
                    "subtotal": day_total,
                    "discount_amount": Decimal("0.00"),
                    "tax_amount": Decimal("0.00"),
                    "total_amount": day_total,
                    "amount_received": day_total,
                    "change_returned": Decimal("0.00"),
                    "sold_at": sold_at,
                    "notes": IMPORT_NOTE,
                    "is_demo": True,
                }
            )
            items_by_idem[idem_key] = day_items

        if not sales_to_insert:
            print(
                f"Already imported! Categories created: {cats_created}, "
                f"Products created: {prods_created}, New sales: 0."
            )
            return

        # Bulk insert sales in chunks of 250 using RETURNING id, idempotency_key
        idem_to_sale_id: dict[str, int] = {}
        chunk_size = 250
        for i in range(0, len(sales_to_insert), chunk_size):
            chunk = sales_to_insert[i : i + chunk_size]
            res = db.execute(
                insert(Sale).returning(Sale.id, Sale.idempotency_key),
                chunk,
            )
            for sid, ik in res.all():
                idem_to_sale_id[ik] = int(sid)

        all_items: list[dict] = []
        for idem_key, day_items in items_by_idem.items():
            sid = idem_to_sale_id[idem_key]
            for item in day_items:
                item["sale_id"] = sid
                all_items.append(item)

        item_chunk_size = 1000
        for i in range(0, len(all_items), item_chunk_size):
            db.execute(insert(SaleItem), all_items[i : i + item_chunk_size])

        db.commit()
        print(
            f"Import complete! Categories created: {cats_created}, "
            f"Products created: {prods_created}, "
            f"Sales inserted: {len(sales_to_insert)}, "
            f"SaleItems inserted: {len(all_items)}, "
            f"Zero-unit rows skipped (CHECK quantity > 0): {int((df['units_sold'] == 0).sum())}."
        )
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Import AI sample sales history (2023-2025).")
    parser.add_argument("--wipe", action="store_true", help="Remove previously imported AI history rows.")
    args = parser.parse_args()
    if args.wipe:
        wipe_imported_history()
    else:
        import_history()
