from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import cv2
import numpy as np
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.routes.pos import compute_employee_daily_history
from app.core.bootstrap import ensure_default_categories, get_default_shop
from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.models.catalog import Category, Product
from app.models.ecommerce import Payment
from app.models.enums import (
    PaymentMethod,
    PaymentStatus,
    ProductStatus,
    SaleStatus,
    UserRole,
)
from app.models.sales import Sale, SaleItem
from app.models.user import User
from app.services.barcode_scanner import BarcodeScannerError, decode_image
from app.services.event_bus import event_bus, schedule_event


def _ean13_image_bytes(code_12_digits: str) -> bytes:
    """Generate a crisp synthetic EAN-13 PNG image using pure numpy + OpenCV."""
    assert len(code_12_digits) == 12 and code_12_digits.isdigit()
    digits = [int(d) for d in code_12_digits]
    odd_sum = sum(digits[0::2])
    even_sum = sum(digits[1::2])
    check = (10 - ((odd_sum + 3 * even_sum) % 10)) % 10
    full = digits + [check]

    l_codes = [
        "0001101", "0011001", "0010011", "0111101", "0100011",
        "0110001", "0101111", "0111011", "0110111", "0001011",
    ]
    g_codes = [
        "0100111", "0110011", "0011011", "0100001", "0011101",
        "0111001", "0000101", "0010001", "0001001", "0010111",
    ]
    r_codes = [
        "1110010", "1100110", "1101100", "1000010", "1011100",
        "1001110", "1010000", "1000100", "1001000", "1110100",
    ]
    parity_patterns = [
        "LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG",
        "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL",
    ]

    bits = "101"
    pattern = parity_patterns[full[0]]
    for d, p in zip(full[1:7], pattern):
        bits += l_codes[d] if p == "L" else g_codes[d]
    bits += "01010"
    for d in full[7:13]:
        bits += r_codes[d]
    bits += "101"

    quiet = 20
    bar_w = 4
    height = 200
    margin = 40
    width = (len(bits) + quiet * 2) * bar_w
    img = np.full((height + margin * 2, width, 3), 255, dtype=np.uint8)
    for i, b in enumerate(bits):
        if b == "1":
            x1 = (quiet + i) * bar_w
            img[margin : height + margin, x1 : x1 + bar_w] = 0

    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


def _manager_headers(db: Session) -> tuple[User, dict[str, str]]:
    mgr = db.scalar(select(User).where(User.email == settings.DEFAULT_MANAGER_EMAIL.lower()))
    assert mgr is not None
    tok = create_access_token(user_id=mgr.id, role=mgr.role.value)
    return mgr, {"Authorization": f"Bearer {tok}"}


def _make_employee(db: Session, email: str) -> tuple[User, dict[str, str]]:
    shop = get_default_shop(db)
    user = User(
        full_name="Shift Employee",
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


def _make_customer(db: Session, email: str) -> tuple[User, dict[str, str]]:
    user = User(
        full_name="Shop Customer",
        email=email,
        phone="9876543212",
        password_hash=hash_password("Password123"),
        role=UserRole.CUSTOMER,
        is_active=True,
    )
    db.add(user)
    db.flush()
    tok = create_access_token(user_id=user.id, role=user.role.value)
    return user, {"Authorization": f"Bearer {tok}"}


def _category(db: Session, name: str = "Snacks") -> Category:
    shop = get_default_shop(db)
    ensure_default_categories(db, shop.id)
    cat = db.scalar(select(Category).where(Category.shop_id == shop.id, Category.name == name))
    assert cat is not None
    return cat


def test_employee_can_add_product_and_is_blocked_from_manager_actions(
    client: TestClient, db_session: Session
) -> None:
    _, mgr_headers = _manager_headers(db_session)
    emp, emp_headers = _make_employee(db_session, "emp.add@example.com")
    cat = _category(db_session, "Snacks")

    # Employee creates a product
    create_resp = client.post(
        "/api/products",
        json={
            "name": "Employee Added Biscuit",
            "barcode": "EMP-BC-001",
            "category_id": cat.id,
            "price": "25.00",
            "purchase_price": "18.00",
            "unit": "pack",
            "min_stock": 5,
            "initial_stock": 30,
        },
        headers=emp_headers,
    )
    assert create_resp.status_code == 201, create_resp.text
    prod = create_resp.json()
    assert prod["created_by_user_id"] == emp.id
    assert prod["created_by_name"] == emp.full_name

    # Duplicate barcode gives friendly message naming the existing product
    dup = client.post(
        "/api/products",
        json={
            "name": "Duplicate Attempt",
            "barcode": "EMP-BC-001",
            "category_id": cat.id,
            "price": "30.00",
            "purchase_price": "20.00",
            "min_stock": 5,
            "initial_stock": 10,
        },
        headers=emp_headers,
    )
    assert dup.status_code == 409
    assert "Employee Added Biscuit" in dup.json()["detail"]

    # Visible in Manager products list, Employee inventory (read-only), AND Customer storefront
    mgr_list = client.get("/api/products?status=active", headers=mgr_headers)
    assert mgr_list.status_code == 200
    assert mgr_list.headers.get("cache-control") == "no-store"
    assert any(p["id"] == prod["id"] for p in mgr_list.json()["items"])

    emp_inv = client.get("/api/inventory", headers=emp_headers)
    assert emp_inv.status_code == 200
    assert any(i["product_id"] == prod["id"] for i in emp_inv.json()["items"])

    # Customer storefront response NEVER contains purchase_price or exact stock counts
    store_resp = client.get("/api/store/products?search=Employee%20Added")
    assert store_resp.status_code == 200
    assert store_resp.headers.get("cache-control") == "no-store"
    store_item = next(p for p in store_resp.json()["items"] if p["id"] == prod["id"])
    assert "purchase_price" not in store_item
    assert "available_quantity" not in store_item
    assert "reserved_quantity" not in store_item
    assert store_item["stock_status"] == "in_stock"

    # Employee gets 403 for all manager-only mutations
    assert client.put(f"/api/products/{prod['id']}", json={"price": "99.00"}, headers=emp_headers).status_code == 403
    assert client.delete(f"/api/products/{prod['id']}", headers=emp_headers).status_code == 403
    assert client.post(
        f"/api/inventory/{prod['id']}/add-stock",
        json={"quantity": 10, "reason": "Unauthorized restock"},
        headers=emp_headers,
    ).status_code == 403
    assert client.post(
        f"/api/inventory/{prod['id']}/adjust",
        json={"quantity_change": 5, "reason": "Unauthorized adjust"},
        headers=emp_headers,
    ).status_code == 403
    assert client.post("/api/categories", json={"name": "Nope"}, headers=emp_headers).status_code == 403
    assert client.post("/api/suppliers", json={"name": "Nope"}, headers=emp_headers).status_code == 403
    assert client.get("/api/employees", headers=emp_headers).status_code == 403


def test_employee_daily_history_ist_midnight_and_old_returns(
    client: TestClient, db_session: Session
) -> None:
    _, mgr_headers = _manager_headers(db_session)
    emp, emp_headers = _make_employee(db_session, "emp.daily@example.com")
    shop = get_default_shop(db_session)
    cat = _category(db_session, "Snacks")

    prod = Product(
        shop_id=shop.id,
        category_id=cat.id,
        name="Daily History Chips",
        barcode="DH-CHIPS-1",
        price=Decimal("20.00"),
        purchase_price=Decimal("12.00"),
        min_stock=5,
        is_active=True,
        status=ProductStatus.ACTIVE,
    )
    db_session.add(prod)
    db_session.flush()

    tz = ZoneInfo("Asia/Kolkata")
    ist_2359 = datetime(2026, 12, 18, 23, 59, tzinfo=tz)
    old_sale = Sale(
        shop_id=shop.id,
        receipt_number="INV-OLD-2359",
        cashier_id=emp.id,
        status=SaleStatus.COMPLETED,
        subtotal=Decimal("60.00"),
        discount_amount=Decimal("0.00"),
        tax_amount=Decimal("0.00"),
        total_amount=Decimal("60.00"),
        sold_at=ist_2359.astimezone(timezone.utc),
    )
    db_session.add(old_sale)
    db_session.flush()
    db_session.add(
        SaleItem(
            shop_id=shop.id,
            sale_id=old_sale.id,
            product_id=prod.id,
            quantity=3,
            returned_quantity=0,
            unit_price=Decimal("20.00"),
            discount_amount=Decimal("0.00"),
            line_total=Decimal("60.00"),
        )
    )
    db_session.add(
        Payment(
            sale_id=old_sale.id,
            amount=Decimal("60.00"),
            currency="INR",
            method=PaymentMethod.CASH,
            status=PaymentStatus.COMPLETED,
            paid_at=ist_2359.astimezone(timezone.utc),
        )
    )
    db_session.flush()

    # On 2026-12-18 23:59:30 IST -> belongs to that day
    same_day = compute_employee_daily_history(
        db_session, shop.id, emp, now=datetime(2026, 12, 18, 23, 59, 30, tzinfo=tz)
    )
    assert same_day.bill_count == 1
    assert same_day.total_sold_today == Decimal("60.00")

    # On 2026-12-19 00:01 IST -> resets to 0 for employee
    next_day = compute_employee_daily_history(
        db_session, shop.id, emp, now=datetime(2026, 12, 19, 0, 1, tzinfo=tz)
    )
    assert next_day.bill_count == 0
    assert next_day.total_sold_today == Decimal("0.00")

    # Client cannot pass a past date to GET /api/pos/daily-history (ignored!)
    api_resp = client.get("/api/pos/daily-history?date=2026-12-18&from=2026-12-18", headers=emp_headers)
    assert api_resp.status_code == 200
    assert api_resp.headers.get("cache-control") == "no-store"
    assert not any(b["invoice_number"] == "INV-OLD-2359" for b in api_resp.json()["bills"])

    # Manager still sees the old sale in Sales History
    mgr_hist = client.get(
        "/api/manager/sales-history?from=2026-12-18&to=2026-12-18",
        headers=mgr_headers,
    )
    assert mgr_hist.status_code == 200
    assert any(r["reference_number"] == "INV-OLD-2359" for r in mgr_hist.json()["items"])

    # Returns by exact invoice number STILL work for the older invoice
    by_inv = client.get("/api/pos/sales/by-invoice/INV-OLD-2359", headers=emp_headers)
    assert by_inv.status_code == 200
    assert by_inv.json()["invoice_number"] == "INV-OLD-2359"


def test_events_published_only_after_commit(db_session: Session, monkeypatch) -> None:
    published: list[tuple[str, int | None]] = []

    def _spy(event_type: str, *, shop_id=None, entity_id=None, extra=None) -> None:
        published.append((event_type, entity_id))

    monkeypatch.setattr(event_bus, "publish", _spy)

    # Savepoint rollback must NOT emit events
    sp = db_session.begin_nested()
    schedule_event(db_session, "product_created", shop_id=1, entity_id=999)
    sp.rollback()
    assert published == []

    # Direct emit check on outer session flush vs rollback
    # Note: db_session fixture uses join_transaction_mode="create_savepoint",
    # so schedule_event on commit emits only after the root transaction commits.
    schedule_event(db_session, "inventory_changed", shop_id=1, entity_id=123)
    db_session.flush()
    assert published == []  # Not committed yet!


def test_barcode_scanner_ean13_blank_oversize_and_auth(
    client: TestClient, db_session: Session
) -> None:
    _, cust_headers = _make_customer(db_session, "scan.cust@example.com")
    _, emp_headers = _make_employee(db_session, "scan.emp@example.com")

    # Generated EAN-13 image
    ean_bytes = _ean13_image_bytes("890149120001")
    codes = decode_image(ean_bytes)
    assert any(c.code.startswith("890149120001") for c in codes)

    # Blank image -> empty list
    blank = np.full((200, 300, 3), 255, dtype=np.uint8)
    ok, blank_buf = cv2.imencode(".png", blank)
    assert ok
    assert decode_image(blank_buf.tobytes()) == []

    # Non-image rejected
    try:
        decode_image(b"not an image at all")
        assert False, "Expected BarcodeScannerError"
    except BarcodeScannerError:
        pass

    # Oversize (> 2 MB) rejected
    try:
        decode_image(b"\x89PNG\r\n\x1a\n" + b"\x00" * (2 * 1024 * 1024 + 10))
        assert False, "Expected BarcodeScannerError"
    except BarcodeScannerError:
        pass

    # Endpoint blocks customers (403)
    resp_cust = client.post(
        "/api/pos/scan-image",
        files={"file": ("barcode.png", ean_bytes, "image/png")},
        headers=cust_headers,
    )
    assert resp_cust.status_code == 403

    # Endpoint works for employees
    resp_emp = client.post(
        "/api/pos/scan-image?lookup=true",
        files={"file": ("barcode.png", ean_bytes, "image/png")},
        headers=emp_headers,
    )
    assert resp_emp.status_code == 200
    body = resp_emp.json()
    assert len(body["codes"]) >= 1
    assert body["lookup_status"] in ("found", "not_found")
