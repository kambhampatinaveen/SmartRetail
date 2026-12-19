from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.inventory_agent import (
    check_product,
    compute_stock_status,
    run_scheduled_check,
)
from app.core.bootstrap import ensure_default_categories, get_default_shop
from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.models.analytics import Alert
from app.models.catalog import Category, Product
from app.models.ecommerce import Order, OrderItem, Payment
from app.models.enums import (
    AlertType,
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


def _manager_headers(db: Session) -> tuple[User, dict[str, str]]:
    mgr = db.scalar(
        select(User).where(User.email == settings.DEFAULT_MANAGER_EMAIL.lower())
    )
    assert mgr is not None
    tok = create_access_token(user_id=mgr.id, role=mgr.role.value)
    return mgr, {"Authorization": f"Bearer {tok}"}


def _customer_headers(db: Session, email: str) -> tuple[User, dict[str, str]]:
    user = User(
        full_name="Test Customer",
        email=email,
        phone="9876543210",
        password_hash=hash_password("Password123"),
        role=UserRole.CUSTOMER,
        is_active=True,
    )
    db.add(user)
    db.flush()
    tok = create_access_token(user_id=user.id, role=user.role.value)
    return user, {"Authorization": f"Bearer {tok}"}


def _employee_headers(db: Session, email: str) -> tuple[User, dict[str, str]]:
    shop = get_default_shop(db)
    user = User(
        full_name="Test Employee",
        email=email,
        phone="9876543211",
        password_hash=hash_password("Password123"),
        role=UserRole.EMPLOYEE,
        shop_id=shop.id,
        is_active=True,
    )
    db.add(user)
    db.flush()
    tok = create_access_token(user_id=user.id, role=user.role.value)
    return user, {"Authorization": f"Bearer {tok}"}


def _get_category(db: Session, name: str) -> Category:
    shop = get_default_shop(db)
    ensure_default_categories(db, shop.id)
    cat = db.scalar(
        select(Category).where(Category.shop_id == shop.id, Category.name == name)
    )
    assert cat is not None
    return cat


def _create_lays(
    client: TestClient,
    mgr_headers: dict[str, str],
    cat_id: int,
    *,
    barcode: str = "LAYS-TEST-001",
    initial_stock: int = 50,
    min_stock: int = 10,
) -> dict:
    resp = client.post(
        "/api/products",
        json={
            "name": "Lays Chips",
            "barcode": barcode,
            "category_id": cat_id,
            "price": "20.00",
            "purchase_price": "15.00",
            "unit": "pack",
            "min_stock": min_stock,
            "initial_stock": initial_stock,
        },
        headers=mgr_headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_default_four_categories_idempotent(db_session: Session) -> None:
    shop = get_default_shop(db_session)
    ensure_default_categories(db_session, shop.id)
    ensure_default_categories(db_session, shop.id)
    names = sorted(
        db_session.scalars(
            select(Category.name).where(Category.shop_id == shop.id)
        ).all()
    )
    for expected in ("Books", "Clothes", "Groceries", "Snacks"):
        assert expected in names
    assert names.count("Snacks") == 1


def test_product_list_lean_fields_and_required_min_stock(
    client: TestClient, db_session: Session
) -> None:
    _, mgr_headers = _manager_headers(db_session)
    snacks = _get_category(db_session, "Snacks")

    # Missing min_stock -> 422
    missing = client.post(
        "/api/products",
        json={
            "name": "No Limit Snack",
            "barcode": "NO-LIM-1",
            "category_id": snacks.id,
            "price": "10.00",
            "purchase_price": "5.00",
            "initial_stock": 20,
        },
        headers=mgr_headers,
    )
    assert missing.status_code == 422

    # Negative min_stock -> 422
    negative = client.post(
        "/api/products",
        json={
            "name": "Neg Limit Snack",
            "barcode": "NEG-LIM-1",
            "category_id": snacks.id,
            "price": "10.00",
            "purchase_price": "5.00",
            "min_stock": -1,
            "initial_stock": 20,
        },
        headers=mgr_headers,
    )
    assert negative.status_code == 422

    created = _create_lays(client, mgr_headers, snacks.id, barcode="LEAN-001")
    list_resp = client.get("/api/products?status=active", headers=mgr_headers)
    assert list_resp.status_code == 200
    body = list_resp.json()
    assert body["active_count"] >= 1
    row = next(r for r in body["items"] if r["id"] == created["id"])
    assert set(row.keys()) == {
        "id",
        "name",
        "category_id",
        "category_name",
        "price",
        "status",
        "past_since",
    }
    assert row["name"] == "Lays Chips"
    assert row["category_name"] == "Snacks"
    assert Decimal(row["price"]) == Decimal("20.00")


def test_inventory_status_calculation() -> None:
    assert compute_stock_status(11, 10) == "in_stock"
    assert compute_stock_status(10, 10) == "low_stock"
    assert compute_stock_status(1, 10) == "low_stock"
    assert compute_stock_status(0, 10) == "out_of_stock"


def test_low_stock_notification_single_no_duplicates(
    client: TestClient, db_session: Session
) -> None:
    _, mgr_headers = _manager_headers(db_session)
    _, emp_headers = _employee_headers(db_session, "emp.lowstock@example.com")
    snacks = _get_category(db_session, "Snacks")
    prod = _create_lays(client, mgr_headers, snacks.id, barcode="LOW-DUP-1", initial_stock=50, min_stock=10)

    # First POS sale drops stock from 50 to 10 (at limit) -> 1 low-stock alert
    sale1 = client.post(
        "/api/pos/checkout",
        json={"items": [{"product_id": prod["id"], "quantity": 40}], "payment_method": "cash", "amount_received": "800.00"},
        headers=emp_headers,
    )
    assert sale1.status_code == 200

    low_alerts = db_session.scalars(
        select(Alert).where(
            Alert.product_id == prod["id"],
            Alert.alert_type == AlertType.LOW_STOCK,
            Alert.is_resolved.is_(False),
        )
    ).all()
    assert len(low_alerts) == 1
    assert "Lays Chips is low on stock: 10 left (minimum 10)" == low_alerts[0].message

    # Second sale drops stock from 10 to 8 -> STILL only 1 alert (no duplicate!)
    sale2 = client.post(
        "/api/pos/checkout",
        json={"items": [{"product_id": prod["id"], "quantity": 2}], "payment_method": "cash", "amount_received": "40.00"},
        headers=emp_headers,
    )
    assert sale2.status_code == 200
    low_alerts_after = db_session.scalars(
        select(Alert).where(
            Alert.product_id == prod["id"],
            Alert.alert_type == AlertType.LOW_STOCK,
            Alert.is_resolved.is_(False),
        )
    ).all()
    assert len(low_alerts_after) == 1


def test_three_day_out_of_stock_cycle_and_restock_from_past(
    client: TestClient, db_session: Session
) -> None:
    _, mgr_headers = _manager_headers(db_session)
    _, emp_headers = _employee_headers(db_session, "emp.cycle@example.com")
    snacks = _get_category(db_session, "Snacks")
    prod = _create_lays(client, mgr_headers, snacks.id, barcode="OOS-CYC-1", initial_stock=5, min_stock=10)
    pid = prod["id"]

    # Sell all 5 -> stock 0 -> record POS sale for Sales History check later
    s = client.post(
        "/api/pos/checkout",
        json={"items": [{"product_id": pid, "quantity": 5}], "payment_method": "cash", "amount_received": "100.00"},
        headers=emp_headers,
    )
    assert s.status_code == 200
    invoice_num = s.json()["invoice_number"]

    t0 = datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)
    # Reset timestamp to deterministic t0
    product = db_session.get(Product, pid)
    assert product is not None
    product.out_of_stock_since = t0
    db_session.flush()

    # Check immediately & repeatedly at +5h -> strictly 1 OOS alert
    check_product(pid, db=db_session, now=t0)
    check_product(pid, db=db_session, now=t0 + timedelta(hours=5))
    oos_alerts = db_session.scalars(
        select(Alert).where(Alert.product_id == pid, Alert.alert_type == AlertType.OUT_OF_STOCK)
    ).all()
    assert len(oos_alerts) == 1
    assert product.out_of_stock_notifications_sent == 1

    # +24h -> notification #2
    run_scheduled_check(db=db_session, now=t0 + timedelta(hours=24))
    run_scheduled_check(db=db_session, now=t0 + timedelta(hours=30))
    assert product.out_of_stock_notifications_sent == 2
    assert (
        len(
            db_session.scalars(
                select(Alert).where(Alert.product_id == pid, Alert.alert_type == AlertType.OUT_OF_STOCK)
            ).all()
        )
        == 2
    )

    # +48h -> notification #3
    run_scheduled_check(db=db_session, now=t0 + timedelta(hours=48))
    assert product.out_of_stock_notifications_sent == 3
    assert product.status == ProductStatus.ACTIVE
    assert (
        len(
            db_session.scalars(
                select(Alert).where(Alert.product_id == pid, Alert.alert_type == AlertType.OUT_OF_STOCK)
            ).all()
        )
        == 3
    )

    # +72h -> moves to PAST + final notification
    run_scheduled_check(db=db_session, now=t0 + timedelta(hours=72))
    db_session.refresh(product)
    assert product.status == ProductStatus.PAST
    assert product.is_active is False
    assert product.past_since is not None
    past_alert = db_session.scalar(
        select(Alert).where(Alert.product_id == pid, Alert.alert_type == AlertType.PAST_PRODUCT)
    )
    assert past_alert is not None
    assert "moved to past products" in past_alert.message

    # PAST product blocked at POS (409 past_product) & hidden from storefront, but old sale stays in Sales History
    past_pos = client.get(f"/api/pos/products/barcode/OOS-CYC-1", headers=emp_headers)
    assert past_pos.status_code == 409
    assert past_pos.json()["code"] == "past_product"
    assert client.get(f"/api/store/products/{pid}").status_code == 404
    assert not any(
        i["product_id"] == pid
        for i in client.get("/api/inventory", headers=mgr_headers).json()["items"]
    )
    history = client.get(f"/api/manager/sales-history?search={invoice_num}", headers=mgr_headers)
    assert history.status_code == 200
    assert any(r["reference_number"] == invoice_num for r in history.json()["items"])

    # Restock PAST product with 40 -> becomes ACTIVE & returns to inventory as IN STOCK
    restock = client.post(
        f"/api/inventory/{pid}/add-stock",
        json={"quantity": 40, "min_stock": 10, "reason": "Restocked from past"},
        headers=mgr_headers,
    )
    assert restock.status_code == 200
    assert restock.json()["product_status"] == "active"
    assert restock.json()["sellable_quantity"] == 40
    assert restock.json()["stock_status"] == "in_stock"
    assert client.get(f"/api/store/products/{pid}").status_code == 200


def test_restocking_during_oos_cycle_cancels_and_resolves(
    client: TestClient, db_session: Session
) -> None:
    _, mgr_headers = _manager_headers(db_session)
    snacks = _get_category(db_session, "Snacks")
    prod = _create_lays(client, mgr_headers, snacks.id, barcode="OOS-CAN-1", initial_stock=0, min_stock=10)
    pid = prod["id"]

    t0 = datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)
    product = db_session.get(Product, pid)
    assert product is not None
    assert product.out_of_stock_since is not None
    product.out_of_stock_since = t0
    db_session.flush()

    # Restock to 25 before 72h -> cancels cycle & resolves open OOS alerts
    resp = client.post(
        f"/api/inventory/{pid}/add-stock",
        json={"quantity": 25, "reason": "Mid-cycle restock"},
        headers=mgr_headers,
    )
    assert resp.status_code == 200
    db_session.refresh(product)
    assert product.out_of_stock_since is None
    assert product.out_of_stock_notifications_sent == 0
    open_alerts = db_session.scalars(
        select(Alert).where(
            Alert.product_id == pid,
            Alert.alert_type.in_([AlertType.LOW_STOCK, AlertType.OUT_OF_STOCK]),
            Alert.is_resolved.is_(False),
        )
    ).all()
    assert len(open_alerts) == 0


def test_sales_history_timezone_channel_and_refunds(
    client: TestClient, db_session: Session
) -> None:
    mgr, mgr_headers = _manager_headers(db_session)
    cust, cust_headers = _customer_headers(db_session, "sh.cust@example.com")
    _, emp_headers = _employee_headers(db_session, "sh.emp@example.com")
    shop = get_default_shop(db_session)
    snacks = _get_category(db_session, "Snacks")
    prod = _create_lays(client, mgr_headers, snacks.id, barcode="SH-001", initial_stock=50, min_stock=5)

    # Create a sale at 11:30 PM IST on a past date (18:00 UTC same date)
    target_day = date(2026, 12, 10)
    ist_1130pm = datetime(2026, 12, 10, 23, 30, tzinfo=ZoneInfo("Asia/Kolkata"))
    utc_time = ist_1130pm.astimezone(timezone.utc)

    sale = Sale(
        shop_id=shop.id,
        receipt_number="INV-IST-2330",
        cashier_id=mgr.id,
        status=SaleStatus.COMPLETED,
        subtotal=Decimal("100.00"),
        discount_amount=Decimal("0.00"),
        tax_amount=Decimal("0.00"),
        total_amount=Decimal("100.00"),
        sold_at=utc_time,
    )
    db_session.add(sale)
    db_session.flush()
    db_session.add(
        SaleItem(
            shop_id=shop.id,
            sale_id=sale.id,
            product_id=prod["id"],
            quantity=5,
            returned_quantity=1,
            unit_price=Decimal("20.00"),
            discount_amount=Decimal("0.00"),
            line_total=Decimal("100.00"),
        )
    )
    db_session.add(
        Payment(
            sale_id=sale.id,
            amount=Decimal("100.00"),
            currency="INR",
            method=PaymentMethod.CASH,
            status=PaymentStatus.COMPLETED,
            paid_at=utc_time,
        )
    )
    db_session.add(
        Payment(
            sale_id=sale.id,
            amount=Decimal("20.00"),
            currency="INR",
            method=PaymentMethod.CASH,
            status=PaymentStatus.REFUNDED,
            paid_at=utc_time,
        )
    )

    # Confirmed online order on same IST day
    order = Order(
        shop_id=shop.id,
        order_number="ORD-IST-001",
        customer_id=cust.id,
        fulfillment_type="pickup",
        payment_method="cod",
        status=OrderStatus.CONFIRMED,
        subtotal=Decimal("40.00"),
        discount_amount=Decimal("0.00"),
        tax_amount=Decimal("0.00"),
        shipping_fee=Decimal("0.00"),
        total_amount=Decimal("40.00"),
        placed_at=utc_time,
    )
    db_session.add(order)
    db_session.flush()
    db_session.add(
        OrderItem(
            order_id=order.id,
            product_id=prod["id"],
            quantity=2,
            unit_price=Decimal("20.00"),
            line_total=Decimal("40.00"),
        )
    )

    # Pending unpaid online order (must be EXCLUDED from sales history)
    pending_order = Order(
        shop_id=shop.id,
        order_number="ORD-PENDING-SKIP",
        customer_id=cust.id,
        fulfillment_type="pickup",
        payment_method="online",
        status=OrderStatus.PENDING,
        subtotal=Decimal("99.00"),
        discount_amount=Decimal("0.00"),
        tax_amount=Decimal("0.00"),
        shipping_fee=Decimal("0.00"),
        total_amount=Decimal("99.00"),
        placed_at=utc_time,
    )
    db_session.add(pending_order)
    db_session.flush()

    # Query single IST day -> includes 11:30 PM IST sale + confirmed order, excludes pending
    day_resp = client.get(
        f"/api/manager/sales-history?from={target_day}&to={target_day}",
        headers=mgr_headers,
    )
    assert day_resp.status_code == 200
    body = day_resp.json()
    assert Decimal(body["summary"]["store_sales_amount"]) == Decimal("80.00")
    assert Decimal(body["summary"]["online_sales_amount"]) == Decimal("40.00")
    assert Decimal(body["summary"]["total_sales_amount"]) == Decimal("120.00")
    assert Decimal(body["summary"]["refunds_amount"]) == Decimal("20.00")
    refs = {r["reference_number"] for r in body["items"]}
    assert "INV-IST-2330" in refs
    assert "ORD-IST-001" in refs
    assert "ORD-PENDING-SKIP" not in refs

    # Channel filter = online
    online_only = client.get(
        f"/api/manager/sales-history?from={target_day}&to={target_day}&channel=online",
        headers=mgr_headers,
    ).json()
    assert len(online_only["items"]) == 1
    assert online_only["items"][0]["channel"] == "ONLINE"

    # Next day does NOT contain 11:30 PM IST sale
    next_day = target_day + timedelta(days=1)
    next_resp = client.get(
        f"/api/manager/sales-history?from={next_day}&to={next_day}",
        headers=mgr_headers,
    ).json()
    assert len(next_resp["items"]) == 0

    # Invalid range (from > to) and future date -> 400
    assert (
        client.get(
            "/api/manager/sales-history?from=2026-12-12&to=2026-12-10",
            headers=mgr_headers,
        ).status_code
        == 400
    )
    tomorrow = datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=1)
    assert (
        client.get(
            f"/api/manager/sales-history?from={tomorrow}&to={tomorrow}",
            headers=mgr_headers,
        ).status_code
        == 400
    )

    # Non-managers blocked from manager endpoints (403)
    assert client.get("/api/manager/notifications", headers=emp_headers).status_code == 403
    assert client.get("/api/manager/sales-history", headers=emp_headers).status_code == 403
    assert client.get("/api/manager/notifications", headers=cust_headers).status_code == 403
    assert client.get("/api/manager/sales-history", headers=cust_headers).status_code == 403
