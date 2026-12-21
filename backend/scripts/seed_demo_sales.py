"""Deterministic synthetic demo sales generator for testing AI Insights & Charts.

Usage (from backend/ directory):
    python -m scripts.seed_demo_sales --months 24 --products 40 --seed 42
    python -m scripts.seed_demo_sales --wipe

Safety rules:
- Refuses to run when ENVIRONMENT=production.
- Marks EVERY generated product, sale, sale_item, order, and order_item with is_demo=True.
- `--wipe` deletes ONLY rows with is_demo=True (never real store data).
"""

from __future__ import annotations

import argparse
import random
import re
import sys
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.bootstrap import get_default_shop
from app.core.config import settings
from app.db.session import SessionLocal
from app.models.analytics import AIRecommendation, AIReport, Festival, ProductFestivalTag
from app.models.catalog import Category, Product
from app.models.ecommerce import Order, OrderItem, Payment
from app.models.enums import OrderStatus, PaymentMethod, PaymentStatus, ProductStatus, SaleStatus
from app.models.inventory import Inventory
from app.models.sales import Sale, SaleItem
from app.models.user import User
from app.services.festival_calendar import seed_festivals_for_shop


_DEMO_PRODUCT_TEMPLATES: list[tuple[str, str, float, float, int, str]] = [
    # (name, category, price, cost, stock, pattern)
    ("Demo Colourful Kites Pack", "Festival Items", 120, 65, 22, "sankranti"),
    ("Demo Kite Manja Spool", "Festival Items", 180, 95, 18, "sankranti"),
    ("Demo Til Sesame Laddu", "Festival Items", 160, 90, 20, "sankranti_diwali"),
    ("Demo Pongal Jaggery Pack", "Festival Items", 95, 55, 30, "sankranti_ugadi"),
    ("Demo Clay Diya Set (12)", "Festival Items", 110, 50, 25, "diwali_dasara"),
    ("Demo Rangoli Colour Set", "Festival Items", 140, 70, 28, "sankranti_diwali"),
    ("Demo Puja Agarbatti Box", "Festival Items", 65, 32, 45, "steady_festival"),
    ("Demo Camphor Jar 100g", "Festival Items", 85, 45, 35, "steady_festival"),
    ("Demo Silk Saree Festive", "Clothes", 1850, 1100, 14, "ugadi_diwali"),
    ("Demo Cotton Kurta Men", "Clothes", 799, 460, 19, "ugadi_diwali"),
    ("Demo Kids Festive Frock", "Clothes", 649, 360, 16, "ugadi_diwali"),
    ("Demo Formal Shirt White", "Clothes", 899, 520, 24, "wedding"),
    ("Demo Cotton Dhoti Gold Border", "Clothes", 550, 320, 20, "sankranti_ugadi"),
    ("Demo Everyday T-Shirt", "Clothes", 349, 190, 50, "steady"),
    ("Demo Denim Jeans Classic", "Clothes", 1299, 760, 26, "steady"),
    ("Demo School Socks Pair", "Clothes", 90, 45, 65, "back_to_school"),
    ("Demo Notebook 200 Pages", "Books", 60, 34, 90, "back_to_school"),
    ("Demo Math Workbook Class 8", "Books", 190, 115, 35, "back_to_school"),
    ("Demo Science Guide Class 10", "Books", 260, 160, 25, "back_to_school"),
    ("Demo Gel Pens Pack of 10", "Books", 120, 68, 70, "back_to_school"),
    ("Demo Geometry Box Deluxe", "Books", 145, 82, 32, "back_to_school"),
    ("Demo Drawing Book A4", "Books", 75, 40, 60, "back_to_school"),
    ("Demo Story Book Kids", "Books", 130, 75, 48, "steady"),
    ("Demo Pencil Box Cartoon", "Books", 110, 60, 55, "back_to_school"),
    ("Demo Masala Chips 100g", "Snacks", 40, 24, 18, "weekend_snack"),
    ("Demo Salted Peanuts 200g", "Snacks", 65, 38, 22, "weekend_snack"),
    ("Demo Mixture Namkeen 250g", "Snacks", 85, 50, 15, "weekend_snack"),
    ("Demo Butter Biscuits Pack", "Snacks", 35, 21, 95, "weekend_snack"),
    ("Demo Dark Chocolate Bar", "Snacks", 110, 66, 40, "diwali_weekend"),
    ("Demo Dry Fruit Gift Box", "Snacks", 480, 290, 20, "diwali_dasara"),
    ("Demo Kaju Sweets Box 500g", "Snacks", 420, 260, 16, "sankranti_diwali"),
    ("Demo Mango Juice 1L", "Snacks", 110, 68, 30, "weekend_snack"),
    ("Demo Sona Masoori Rice 5kg", "Groceries", 320, 250, 38, "steady"),
    ("Demo Toor Dal 1kg", "Groceries", 165, 130, 42, "steady"),
    ("Demo Sunflower Oil 1L", "Groceries", 155, 125, 25, "steady"),
    ("Demo Pure Cow Ghee 500ml", "Groceries", 360, 285, 16, "sankranti_diwali"),
    ("Demo Fresh Milk 1L", "Groceries", 62, 50, 8, "fast_staple"),
    ("Demo Sugar Pack 1kg", "Groceries", 48, 39, 60, "steady"),
    ("Demo Filter Coffee 200g", "Groceries", 165, 118, 90, "slow"),
    ("Demo Herbal Tea Tin 100g", "Groceries", 240, 160, 120, "slow"),
]


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _check_not_production() -> None:
    if (settings.ENVIRONMENT or "").strip().lower() == "production":
        raise RuntimeError("Refusing to run demo sales seed/wipe in production (ENVIRONMENT=production).")


def wipe_demo_data(db: Session, shop_id: int) -> dict[str, int]:
    """Delete ONLY rows marked is_demo=True (plus demo-only reports/recommendations)."""
    _check_not_production()

    # Delete demo-included AI reports (cascades their recommendations)
    rep_cnt = db.execute(
        delete(AIReport).where(AIReport.shop_id == shop_id, AIReport.includes_demo.is_(True))
    ).rowcount or 0

    # Delete sale_items & payments for demo sales, then demo sales
    demo_sale_ids = list(
        db.scalars(select(Sale.id).where(Sale.shop_id == shop_id, Sale.is_demo.is_(True))).all()
    )
    if demo_sale_ids:
        db.execute(delete(Payment).where(Payment.sale_id.in_(demo_sale_ids)))
        db.execute(delete(SaleItem).where(SaleItem.sale_id.in_(demo_sale_ids)))
        sales_cnt = db.execute(delete(Sale).where(Sale.id.in_(demo_sale_ids))).rowcount or 0
    else:
        sales_cnt = 0

    # Delete order_items & payments for demo orders, then demo orders
    demo_order_ids = list(
        db.scalars(select(Order.id).where(Order.shop_id == shop_id, Order.is_demo.is_(True))).all()
    )
    if demo_order_ids:
        db.execute(delete(Payment).where(Payment.order_id.in_(demo_order_ids)))
        db.execute(delete(OrderItem).where(OrderItem.order_id.in_(demo_order_ids)))
        orders_cnt = db.execute(delete(Order).where(Order.id.in_(demo_order_ids))).rowcount or 0
    else:
        orders_cnt = 0

    # Delete demo products (inventory & tags cascade)
    demo_prod_ids = list(
        db.scalars(select(Product.id).where(Product.shop_id == shop_id, Product.is_demo.is_(True))).all()
    )
    if demo_prod_ids:
        db.execute(delete(ProductFestivalTag).where(ProductFestivalTag.product_id.in_(demo_prod_ids)))
        db.execute(delete(AIRecommendation).where(AIRecommendation.product_id.in_(demo_prod_ids)))
        db.execute(delete(Inventory).where(Inventory.product_id.in_(demo_prod_ids)))
        prods_cnt = db.execute(delete(Product).where(Product.id.in_(demo_prod_ids))).rowcount or 0
    else:
        prods_cnt = 0

    db.commit()
    return {
        "sales_deleted": sales_cnt,
        "orders_deleted": orders_cnt,
        "products_deleted": prods_cnt,
        "reports_deleted": rep_cnt,
    }


def _pattern_multiplier(pattern: str, d: date, fest_windows: dict[str, list[tuple[date, date]]]) -> float:
    def in_fest(name: str) -> bool:
        return any(ws <= d <= we for ws, we in fest_windows.get(name, []))

    mult = 1.0
    is_weekend = d.weekday() >= 5
    if pattern == "sankranti":
        mult = 8.5 if in_fest("sankranti") else 0.12
    elif pattern == "sankranti_diwali":
        if in_fest("sankranti"):
            mult = 6.5
        elif in_fest("diwali"):
            mult = 5.5
        else:
            mult = 0.55
    elif pattern == "sankranti_ugadi":
        if in_fest("sankranti"):
            mult = 4.5
        elif in_fest("ugadi"):
            mult = 4.2
        else:
            mult = 0.55
    elif pattern == "diwali_dasara":
        if in_fest("diwali"):
            mult = 7.0
        elif in_fest("dasara"):
            mult = 3.8
        else:
            mult = 0.4
    elif pattern == "ugadi_diwali":
        if in_fest("ugadi"):
            mult = 4.8
        elif in_fest("diwali"):
            mult = 5.2
        elif in_fest("dasara"):
            mult = 3.0
        else:
            mult = 0.65
    elif pattern == "wedding":
        if in_fest("wedding season") or d.month in (11, 12, 2):
            mult = 3.2
        else:
            mult = 0.7
    elif pattern == "back_to_school":
        mult = 6.2 if d.month == 6 else 0.65
    elif pattern == "weekend_snack":
        mult = 2.2 if is_weekend else 1.0
    elif pattern == "diwali_weekend":
        mult = 4.5 if in_fest("diwali") else (1.9 if is_weekend else 0.85)
    elif pattern == "steady_festival":
        if in_fest("diwali") or in_fest("vinayaka chavithi") or in_fest("karthika masam"):
            mult = 3.2
        else:
            mult = 1.0
    elif pattern == "fast_staple":
        mult = 2.8 if is_weekend else 2.2
    elif pattern == "slow":
        mult = 0.05
    return mult


def seed_demo_sales(
    db: Session,
    shop_id: int,
    *,
    months: int = 24,
    num_products: int = 40,
    seed: int = 42,
    today_override: date | None = None,
) -> dict[str, int]:
    _check_not_production()
    rng = random.Random(seed)
    tz = ZoneInfo(settings.STORE_TIMEZONE)
    today = today_override or datetime.now(tz).date()

    # Wipe previous demo rows cleanly first for idempotent re-seeding
    wipe_demo_data(db, shop_id)

    # Ensure festivals cover the full historical + upcoming range
    yrs = list(range(today.year - 3, today.year + 3))
    seed_festivals_for_shop(db, shop_id, years=yrs)
    fests = db.scalars(select(Festival).where(Festival.shop_id == shop_id, Festival.is_active.is_(True))).all()
    fest_windows: dict[str, list[tuple[date, date]]] = {}
    for f in fests:
        ws = f.festival_date - timedelta(days=max(1, f.prep_window_days))
        we = f.end_date or f.festival_date
        fest_windows.setdefault(f.name.lower(), []).append((ws, we))

    # Manager/customer user references
    manager = db.scalar(select(User).where(User.shop_id == shop_id).limit(1))
    customer_id = manager.id if manager else None
    cashier_id = manager.id if manager else None

    # Ensure demo categories exist
    cat_map: dict[str, Category] = {}
    for cname in ("Books", "Clothes", "Snacks", "Groceries", "Festival Items"):
        cat = db.scalar(
            select(Category).where(Category.shop_id == shop_id, Category.name == cname)
        )
        if cat is None:
            cat = Category(
                shop_id=shop_id,
                name=cname,
                slug=f"{_slugify(cname)}-demo",
                description=f"{cname} (includes demo items)",
                is_active=True,
            )
            db.add(cat)
            db.flush()
        cat_map[cname] = cat

    # Create demo products
    templates = _DEMO_PRODUCT_TEMPLATES[: max(1, min(num_products, len(_DEMO_PRODUCT_TEMPLATES)))]
    products_info: list[tuple[Product, str]] = []
    for idx, (pname, cname, price, cost, stock, pattern) in enumerate(templates, start=1):
        p = Product(
            shop_id=shop_id,
            category_id=cat_map[cname].id,
            name=pname,
            sku=f"DEMO-{idx:03d}",
            barcode=f"999000{idx:06d}",
            description=f"Synthetic demo product ({pattern})",
            price=Decimal(str(price)),
            purchase_price=Decimal(str(cost)),
            unit="unit",
            min_stock=10,
            is_active=True,
            status=ProductStatus.ACTIVE,
            is_demo=True,
        )
        db.add(p)
        db.flush()
        db.add(
            Inventory(
                shop_id=shop_id,
                product_id=p.id,
                available_quantity=stock,
                reserved_quantity=0,
                reorder_point=10,
            )
        )
        products_info.append((p, pattern))
    db.flush()

    # Generate daily sales over `months` months (~15% YoY store growth)
    start_date = today - timedelta(days=int(months * 30.4))
    total_days = max(1, (today - start_date).days + 1)
    sales_count = 0
    orders_count = 0

    cur = start_date
    day_idx = 0
    sale_seq = 1
    order_seq = 1

    while cur <= today:
        # Linear store growth factor (~0.92 two years ago -> ~1.07 today = ~15% YoY)
        progress = day_idx / total_days
        growth_mult = 0.88 + (0.28 * progress)

        daily_lines: list[tuple[Product, int]] = []
        for p, pattern in products_info:
            base_daily = 1.4 if pattern == "fast_staple" else 0.9 if pattern in ("weekend_snack", "steady") else 0.55
            mult = _pattern_multiplier(pattern, cur, fest_windows) * growth_mult
            expected = base_daily * mult
            # Poisson-like discrete sampling using rng
            qty = max(0, int(round(rng.gauss(expected, max(0.3, expected * 0.3)))))
            if pattern == "slow" and (today - cur).days < 25:
                qty = 0
            if qty > 0:
                daily_lines.append((p, qty))

        # Split daily lines into 2 POS sales + 1 online order (realistic mix)
        if daily_lines:
            rng.shuffle(daily_lines)
            split_idx = max(1, int(len(daily_lines) * 0.72))
            store_chunks = [daily_lines[: max(1, split_idx // 2)], daily_lines[max(1, split_idx // 2) : split_idx]]
            online_chunk = daily_lines[split_idx:]

            for chunk in store_chunks:
                if not chunk:
                    continue
                hour = rng.choice([10, 11, 13, 16, 18, 19, 20])
                minute = rng.randint(0, 59)
                sold_dt = datetime.combine(cur, time(hour, minute), tzinfo=tz).astimezone(timezone.utc)
                total = sum((p.price * q for p, q in chunk), Decimal("0.00"))
                sale = Sale(
                    shop_id=shop_id,
                    receipt_number=f"DEMO-S-{seed}-{sale_seq:06d}",
                    cashier_id=cashier_id,
                    customer_name="Demo Walk-in",
                    status=SaleStatus.COMPLETED,
                    subtotal=total,
                    discount_amount=Decimal("0.00"),
                    tax_amount=Decimal("0.00"),
                    total_amount=total,
                    sold_at=sold_dt,
                    is_demo=True,
                )
                db.add(sale)
                db.flush()
                for p, q in chunk:
                    db.add(
                        SaleItem(
                            shop_id=shop_id,
                            sale_id=sale.id,
                            product_id=p.id,
                            quantity=q,
                            returned_quantity=0,
                            unit_price=p.price,
                            discount_amount=Decimal("0.00"),
                            line_total=p.price * q,
                            is_demo=True,
                        )
                    )
                method = rng.choice([PaymentMethod.UPI, PaymentMethod.CASH, PaymentMethod.CARD])
                db.add(
                    Payment(
                        sale_id=sale.id,
                        amount=total,
                        currency="INR",
                        method=method,
                        status=PaymentStatus.COMPLETED,
                        paid_at=sold_dt,
                    )
                )
                sale_seq += 1
                sales_count += 1

            if online_chunk and customer_id is not None:
                hour = rng.choice([9, 12, 15, 17, 21])
                minute = rng.randint(0, 59)
                placed_dt = datetime.combine(cur, time(hour, minute), tzinfo=tz).astimezone(timezone.utc)
                total = sum((p.price * q for p, q in online_chunk), Decimal("0.00"))
                order = Order(
                    shop_id=shop_id,
                    order_number=f"DEMO-O-{seed}-{order_seq:06d}",
                    customer_id=customer_id,
                    fulfillment_type=rng.choice(["delivery", "pickup"]),
                    payment_method=rng.choice(["online", "cod"]),
                    status=OrderStatus.COMPLETED,
                    subtotal=total,
                    discount_amount=Decimal("0.00"),
                    tax_amount=Decimal("0.00"),
                    shipping_fee=Decimal("0.00"),
                    total_amount=total,
                    placed_at=placed_dt,
                    is_demo=True,
                )
                db.add(order)
                db.flush()
                for p, q in online_chunk:
                    db.add(
                        OrderItem(
                            order_id=order.id,
                            product_id=p.id,
                            quantity=q,
                            unit_price=p.price,
                            line_total=p.price * q,
                            is_demo=True,
                        )
                    )
                db.add(
                    Payment(
                        order_id=order.id,
                        amount=total,
                        currency="INR",
                        method=PaymentMethod.UPI,
                        status=PaymentStatus.COMPLETED,
                        paid_at=placed_dt,
                    )
                )
                order_seq += 1
                orders_count += 1

        if day_idx % 20 == 0:
            db.flush()
        cur += timedelta(days=1)
        day_idx += 1

    db.commit()
    return {
        "products_created": len(products_info),
        "sales_created": sales_count,
        "orders_created": orders_count,
        "days_generated": total_days,
        "seed": seed,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed or wipe deterministic demo sales data.")
    parser.add_argument("--months", type=int, default=24)
    parser.add_argument("--products", type=int, default=40)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--wipe", action="store_true", help="Remove all is_demo=true rows only.")
    args = parser.parse_args(argv)

    try:
        _check_not_production()
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    db = SessionLocal()
    try:
        shop = get_default_shop(db)
        if args.wipe:
            res = wipe_demo_data(db, shop.id)
            print(f"Wiped demo data for {shop.name}: {res}")
        else:
            res = seed_demo_sales(
                db,
                shop.id,
                months=args.months,
                num_products=args.products,
                seed=args.seed,
            )
            print(f"Seeded demo data for {shop.name}: {res}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
