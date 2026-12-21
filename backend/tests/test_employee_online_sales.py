"""Tests ensuring online sales appear identically in Employee Overview/Daily History
and Manager Sales History/Dashboard via the shared `sales_query` service.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.routes.pos import compute_employee_daily_history
from app.api.routes.sales_history import compute_sales_history
from app.core.bootstrap import ensure_default_categories, get_default_shop
from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.models.catalog import Category, Product
from app.models.ecommerce import Order, OrderItem, OrderStatusHistory, Payment
from app.models.enums import (
    OrderStatus,
    PaymentMethod,
    PaymentStatus,
    ProductStatus,
    SaleStatus,
    UserRole,
)
from app.models.inventory import Inventory
from app.models.sales import Sale, SaleItem
from app.models.user import User
from app.services.event_bus import event_bus


def _make_user(db: Session, role: UserRole, email: str, name: str) -> tuple[User, dict[str, str]]:
    shop = get_default_shop(db)
    u = User(
        full_name=name,
        email=email,
        phone="9876543210",
        password_hash=hash_password("Password123"),
        role=role,
        shop_id=None if role == UserRole.CUSTOMER else shop.id,
        is_active=True,
    )
    db.add(u)
    db.flush()
    return u, {"Authorization": f"Bearer {create_access_token(u.id, u.role.value)}"}


def _mgr_headers(db: Session) -> dict[str, str]:
    mgr = db.scalar(select(User).where(User.email == settings.DEFAULT_MANAGER_EMAIL.lower()))
    assert mgr is not None
    return {"Authorization": f"Bearer {create_access_token(mgr.id, mgr.role.value)}"}


def _make_product(db: Session, name: str, barcode: str, price: Decimal) -> Product:
    shop = get_default_shop(db)
    ensure_default_categories(db, shop.id)
    cat = db.scalar(select(Category).where(Category.shop_id == shop.id, Category.name == "Snacks"))
    assert cat is not None
    p = Product(
        shop_id=shop.id,
        category_id=cat.id,
        name=name,
        barcode=barcode,
        price=price,
        purchase_price=price - Decimal("5.00"),
        min_stock=5,
        is_active=True,
        status=ProductStatus.ACTIVE,
    )
    db.add(p)
    db.flush()
    db.add(
        Inventory(
            shop_id=shop.id,
            product_id=p.id,
            available_quantity=100,
            reserved_quantity=0,
            reorder_point=5,
        )
    )
    db.flush()
    return p


def _make_sale(
    db: Session,
    cashier: User,
    product: Product,
    receipt: str,
    qty: int,
    sold_at: datetime,
    *,
    refund: Decimal = Decimal("0.00"),
) -> Sale:
    shop = get_default_shop(db)
    total = product.price * qty
    sale = Sale(
        shop_id=shop.id,
        receipt_number=receipt,
        cashier_id=cashier.id,
        status=SaleStatus.COMPLETED,
        subtotal=total,
        discount_amount=Decimal("0.00"),
        tax_amount=Decimal("0.00"),
        total_amount=total,
        sold_at=sold_at,
    )
    db.add(sale)
    db.flush()
    db.add(
        SaleItem(
            shop_id=shop.id,
            sale_id=sale.id,
            product_id=product.id,
            quantity=qty,
            returned_quantity=0,
            unit_price=product.price,
            discount_amount=Decimal("0.00"),
            line_total=total,
        )
    )
    db.add(
        Payment(
            sale_id=sale.id,
            amount=total,
            currency="INR",
            method=PaymentMethod.CASH,
            status=PaymentStatus.COMPLETED,
            paid_at=sold_at,
        )
    )
    if refund > Decimal("0.00"):
        db.add(
            Payment(
                sale_id=sale.id,
                amount=refund,
                currency="INR",
                method=PaymentMethod.CASH,
                status=PaymentStatus.REFUNDED,
                paid_at=sold_at,
            )
        )
    db.flush()
    return sale


def _make_order(
    db: Session,
    customer: User,
    product: Product,
    order_number: str,
    qty: int,
    status: OrderStatus,
    payment_method: str,
    confirmed_at: datetime,
    *,
    handled_by: User | None = None,
) -> Order:
    shop = get_default_shop(db)
    total = product.price * qty
    order = Order(
        shop_id=shop.id,
        order_number=order_number,
        customer_id=customer.id,
        fulfillment_type="delivery",
        payment_method=payment_method,
        status=status,
        subtotal=total,
        discount_amount=Decimal("0.00"),
        tax_amount=Decimal("0.00"),
        shipping_fee=Decimal("0.00"),
        total_amount=total,
        placed_at=confirmed_at,
    )
    db.add(order)
    db.flush()
    db.add(
        OrderItem(
            order_id=order.id,
            product_id=product.id,
            quantity=qty,
            unit_price=product.price,
            line_total=total,
        )
    )
    db.add(
        Payment(
            order_id=order.id,
            amount=total,
            currency="INR",
            method=PaymentMethod.CASH if payment_method == "cod" else PaymentMethod.UPI,
            status=(
                PaymentStatus.COMPLETED
                if payment_method == "online" and status != OrderStatus.PENDING
                else PaymentStatus.PENDING
            ),
            paid_at=confirmed_at if payment_method == "online" and status != OrderStatus.PENDING else None,
        )
    )
    if status != OrderStatus.PENDING:
        db.add(
            OrderStatusHistory(
                order_id=order.id,
                status=OrderStatus.CONFIRMED,
                changed_by_id=customer.id,
                created_at=confirmed_at,
            )
        )
    if handled_by is not None:
        db.add(
            OrderStatusHistory(
                order_id=order.id,
                status=OrderStatus.PACKED,
                changed_by_id=handled_by.id,
                created_at=confirmed_at,
            )
        )
    db.flush()
    return order


def test_employee_sees_online_orders_and_own_pos_bills_only(
    db_session: Session,
) -> None:
    shop = get_default_shop(db_session)
    emp_a, _ = _make_user(db_session, UserRole.EMPLOYEE, "eo.a@example.com", "Emp A")
    emp_b, _ = _make_user(db_session, UserRole.EMPLOYEE, "eo.b@example.com", "Emp B")
    cust, _ = _make_user(db_session, UserRole.CUSTOMER, "eo.c@example.com", "Cust One")
    prod = _make_product(db_session, "EO Biscuit", "EO-BC-1", Decimal("50.00"))

    ist = ZoneInfo(settings.STORE_TIMEZONE)
    now_ist = datetime(2025, 11, 12, 14, 0, tzinfo=ist)
    now_utc = now_ist.astimezone(timezone.utc)

    # POS: Emp A sells 2 (=100, minus 20 refund -> 80); Emp B sells 1 (=50)
    _make_sale(db_session, emp_a, prod, "INV-EO-A1", 2, now_utc, refund=Decimal("20.00"))
    _make_sale(db_session, emp_b, prod, "INV-EO-B1", 1, now_utc)

    # Online: COD confirmed (100, handled by Emp A), paid online confirmed (150, NOT handled by Emp A)
    _make_order(db_session, cust, prod, "ORD-EO-COD", 2, OrderStatus.PACKED, "cod", now_utc, handled_by=emp_a)
    _make_order(db_session, cust, prod, "ORD-EO-ONL", 3, OrderStatus.CONFIRMED, "online", now_utc)
    # Excluded: unpaid PENDING online & CANCELLED
    _make_order(db_session, cust, prod, "ORD-EO-PEND", 4, OrderStatus.PENDING, "online", now_utc)
    _make_order(db_session, cust, prod, "ORD-EO-CANC", 1, OrderStatus.CANCELLED, "cod", now_utc)

    daily_a = compute_employee_daily_history(db_session, shop.id, emp_a, now=now_ist)
    daily_b = compute_employee_daily_history(db_session, shop.id, emp_b, now=now_ist)

    # Emp A sees only OWN POS bill (INV-EO-A1, net 80.00)
    assert daily_a.store.bills == 1
    assert daily_a.store.total == Decimal("80.00")
    assert [r.invoice_number for r in daily_a.store.rows] == ["INV-EO-A1"]

    # Both Emp A and Emp B see ALL 2 confirmed online orders (total 250.00); pending & cancelled excluded!
    assert daily_a.online.orders == 2
    assert daily_a.online.total == Decimal("250.00")
    assert daily_b.online.orders == 2
    assert daily_b.online.total == Decimal("250.00")

    # 'handled_by_me' is True ONLY for Emp A on ORD-EO-COD
    by_num_a = {r.order_number: r.handled_by_me for r in daily_a.online.rows}
    by_num_b = {r.order_number: r.handled_by_me for r in daily_b.online.rows}
    assert by_num_a == {"ORD-EO-COD": True, "ORD-EO-ONL": False}
    assert by_num_b == {"ORD-EO-COD": False, "ORD-EO-ONL": False}

    # Verify Manager Sales History matches online total identically (250.00)
    mgr_sum, _, _ = compute_sales_history(
        db_session, shop.id, date_from=now_ist.date(), date_to=now_ist.date()
    )
    assert mgr_sum.online_orders_count == 2
    assert mgr_sum.online_sales_amount == Decimal("250.00")
    assert mgr_sum.total_sales_amount == Decimal("380.00")  # 80 (A) + 50 (B) + 250 (online)


def test_ist_midnight_boundary_for_online_orders(db_session: Session) -> None:
    shop = get_default_shop(db_session)
    emp, _ = _make_user(db_session, UserRole.EMPLOYEE, "eo.tz@example.com", "Emp TZ")
    cust, _ = _make_user(db_session, UserRole.CUSTOMER, "eo.tzc@example.com", "Cust TZ")
    prod = _make_product(db_session, "TZ Juice", "EO-TZ-1", Decimal("40.00"))

    ist = ZoneInfo("Asia/Kolkata")
    late_night_ist = datetime(2025, 11, 10, 23, 30, tzinfo=ist)
    next_morning_ist = datetime(2025, 11, 11, 0, 5, tzinfo=ist)

    _make_order(
        db_session,
        cust,
        prod,
        "ORD-TZ-2330",
        2,
        OrderStatus.CONFIRMED,
        "cod",
        late_night_ist.astimezone(timezone.utc),
    )

    same_day = compute_employee_daily_history(db_session, shop.id, emp, now=late_night_ist)
    next_day = compute_employee_daily_history(db_session, shop.id, emp, now=next_morning_ist)

    assert any(r.order_number == "ORD-TZ-2330" for r in same_day.online.rows)
    assert not any(r.order_number == "ORD-TZ-2330" for r in next_day.online.rows)
    assert next_day.online.total == Decimal("0.00")

    # Manager can still see it on 2025-11-10
    mgr_sum, _, _ = compute_sales_history(
        db_session, shop.id, date_from=late_night_ist.date(), date_to=late_night_ist.date()
    )
    assert mgr_sum.online_sales_amount == Decimal("80.00")
    assert mgr_sum.online_orders_count == 1


def test_order_status_change_publishes_live_event(
    client: TestClient, db_session: Session
) -> None:
    emp, emp_h = _make_user(db_session, UserRole.EMPLOYEE, "eo.ev@example.com", "Emp Ev")
    cust, _ = _make_user(db_session, UserRole.CUSTOMER, "eo.evc@example.com", "Cust Ev")
    prod = _make_product(db_session, "Ev Chips", "EO-EV-1", Decimal("25.00"))

    ist = ZoneInfo(settings.STORE_TIMEZONE)
    now_utc = datetime.now(ist).astimezone(timezone.utc)
    order = _make_order(db_session, cust, prod, "ORD-EV-0001", 1, OrderStatus.CONFIRMED, "cod", now_utc)

    published: list[tuple[str, dict]] = []
    orig_publish = event_bus.publish

    def spy_publish(event_type: str, **kwargs) -> None:
        published.append((event_type, kwargs))
        orig_publish(event_type, **kwargs)

    event_bus.publish = spy_publish  # type: ignore[method-assign]
    try:
        r = client.patch(
            f"/api/staff/orders/{order.id}/status",
            json={"status": "packed"},
            headers=emp_h,
        )
        assert r.status_code == 200, r.text
        # Note: savepoint test fixture doesn't fire outer commit, so verify event is queued on session!
        pending = db_session.info.get("_smartretail_pending_events", [])
        assert any(p[0] == "order_status_changed" for p in pending) or any(
            ev == "order_status_changed" for ev, _ in published
        )
    finally:
        event_bus.publish = orig_publish  # type: ignore[method-assign]

    # Check unpacked-count endpoint works for employee
    cnt = client.get("/api/staff/orders/unpacked-count", headers=emp_h)
    assert cnt.status_code == 200
    assert isinstance(cnt.json()["unpacked_count"], int)
