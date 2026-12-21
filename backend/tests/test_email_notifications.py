"""Tests for Sai SmartRetail SMTP email notifications, forced password change,
deduplication, employee in-app order alerts, and Preparing -> Ready lifecycle.

All SMTP calls are mocked — no real emails or internet calls.
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.bootstrap import get_default_shop
from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.models.analytics import Alert, EmailDeliveryLog, EmployeeNotification
from app.models.catalog import Category, Product
from app.models.ecommerce import Cart, CartItem, Order, OrderItem, Payment
from app.models.enums import (
    AlertType,
    OrderStatus,
    PaymentMethod,
    PaymentStatus,
    ProductStatus,
    UserRole,
)
from app.models.inventory import Inventory
from app.models.user import User
from app.services.email_service import (
    build_customer_order_placed_email,
    build_customer_order_ready_email,
    build_employee_invite_email,
    build_employee_new_order_email,
    send_email_once,
)


def _auth(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user.id, user.role.value)}"}


def _make_user(
    db: Session,
    shop_id: int | None,
    role: UserRole,
    email: str,
    *,
    name: str = "Test User",
    password: str = "Pass@123",
    must_change: bool = False,
) -> User:
    u = User(
        full_name=name,
        email=email,
        phone="9876543210",
        password_hash=hash_password(password),
        role=role,
        shop_id=shop_id,
        is_active=True,
        must_change_password=must_change,
    )
    db.add(u)
    db.flush()
    return u


def test_employee_invite_email_and_forced_password_change_enforcement(
    client: TestClient, db_session: Session
) -> None:
    shop = get_default_shop(db_session)
    mgr = _make_user(db_session, shop.id, UserRole.MANAGER, "em_mgr@test.com", name="Mgr")

    # 1. When SMTP is not configured, employee creation STILL succeeds and tells manager
    with (
        patch.object(settings, "SMTP_USERNAME", ""),
        patch.object(settings, "SMTP_APP_PASSWORD", ""),
    ):
        resp = client.post(
            "/api/employees",
            json={
                "full_name": "Kiran Staff",
                "email": "kiran_emp@test.com",
                "phone": "9876543211",
                "password": "TempPassword1",
            },
            headers=_auth(mgr),
        )
        assert resp.status_code == 201
        body = resp.json()
        assert body["must_change_password"] is True
        assert body["invite_email_status"] == "not_configured"
        assert "not configured" in body["invite_email_message"].lower()

    # 2. First login forces password change on BACKEND APIs too!
    login_r = client.post(
        "/api/auth/login",
        json={"email": "kiran_emp@test.com", "password": "TempPassword1"},
    )
    assert login_r.status_code == 200
    emp_hdr = {"Authorization": f"Bearer {login_r.json()['access_token']}"}
    assert login_r.json()["user"]["must_change_password"] is True

    # Blocked from employee APIs until password changed
    assert client.get("/api/staff/orders", headers=emp_hdr).status_code == 403
    assert client.get("/api/staff/notifications", headers=emp_hdr).status_code == 403

    # Allowed to call /api/auth/me and /api/auth/change-password
    assert client.get("/api/auth/me", headers=emp_hdr).status_code == 200

    # Same password as temporary must be rejected
    same_pw = client.post(
        "/api/auth/change-password",
        json={
            "current_password": "TempPassword1",
            "new_password": "TempPassword1",
            "confirm_password": "TempPassword1",
        },
        headers=emp_hdr,
    )
    assert same_pw.status_code == 422

    # Valid new password unlocks employee APIs
    ok_pw = client.post(
        "/api/auth/change-password",
        json={
            "current_password": "TempPassword1",
            "new_password": "NewStrongPassword9",
            "confirm_password": "NewStrongPassword9",
        },
        headers=emp_hdr,
    )
    assert ok_pw.status_code == 200
    assert ok_pw.json()["must_change_password"] is False
    assert client.get("/api/staff/orders", headers=emp_hdr).status_code == 200

    # 3. Verify invite email template content
    subj, html_body, text_body = build_employee_invite_email(
        employee_name="Kiran Staff",
        employee_email="kiran_emp@test.com",
        employee_id=body["id"],
        temporary_password="TempPassword1",
        login_url="http://localhost:5173/login",
    )
    assert subj == "You've been added as an employee at Sai SmartRetail"
    assert "kiran_emp@test.com" in html_body
    assert "TempPassword1" in html_body
    assert "http://localhost:5173/login" in html_body
    assert "change this temporary password" in html_body.lower()
    assert "TempPassword1" in text_body


def test_email_deduplication_and_failure_safety(db_session: Session) -> None:
    shop = get_default_shop(db_session)
    with (
        patch.object(settings, "SMTP_USERNAME", "store@gmail.com"),
        patch.object(settings, "SMTP_APP_PASSWORD", "app-pw-secret"),
        patch("app.services.email_service._send_smtp") as mock_send,
    ):
        ok1, err1 = send_email_once(
            db_session,
            event_key="order_placed_customer:999",
            recipient_email="dup@test.com",
            subject="Your order #999 is placed",
            html_body="<p>Hi</p>",
            text_body="Hi",
            shop_id=shop.id,
        )
        assert ok1 and err1 is None
        assert mock_send.call_count == 1

        # Second call with same (event_key, recipient_email) is deduplicated!
        ok2, err2 = send_email_once(
            db_session,
            event_key="order_placed_customer:999",
            recipient_email="dup@test.com",
            subject="Your order #999 is placed",
            html_body="<p>Hi</p>",
            text_body="Hi",
            shop_id=shop.id,
        )
        assert ok2 and err2 is None
        assert mock_send.call_count == 1

    # Failure never raises — logs status=FAILED cleanly
    with (
        patch.object(settings, "SMTP_USERNAME", "store@gmail.com"),
        patch.object(settings, "SMTP_APP_PASSWORD", "app-pw-secret"),
        patch("app.services.email_service._send_smtp", side_effect=RuntimeError("SMTP down")),
    ):
        ok3, err3 = send_email_once(
            db_session,
            event_key="order_placed_customer:1000",
            recipient_email="fail@test.com",
            subject="Your order #1000 is placed",
            html_body="<p>Hi</p>",
            text_body="Hi",
            shop_id=shop.id,
        )
        assert not ok3
        assert "SMTP down" in (err3 or "")


def test_order_notifications_and_preparing_ready_flow(
    client: TestClient, db_session: Session
) -> None:
    shop = get_default_shop(db_session)
    emp = _make_user(db_session, shop.id, UserRole.EMPLOYEE, "prep_emp@test.com", name="Ravi")
    cust = _make_user(db_session, None, UserRole.CUSTOMER, "buyer@test.com", name="Sita")
    cat = db_session.scalar(select(Category).where(Category.shop_id == shop.id).limit(1))
    if cat is None:
        cat = Category(shop_id=shop.id, name="EmailCat", slug="email-cat", is_active=True)
        db_session.add(cat)
        db.flush()

    prod = Product(
        shop_id=shop.id,
        category_id=cat.id,
        name="Email Milk 1L",
        sku="EM-MILK-1",
        barcode="8901234000999",
        price=Decimal("60.00"),
        purchase_price=Decimal("45.00"),
        unit="unit",
        min_stock=5,
        is_active=True,
        status=ProductStatus.ACTIVE,
    )
    db_session.add(prod)
    db_session.flush()
    db_session.add(
        Inventory(shop_id=shop.id, product_id=prod.id, available_quantity=20, reserved_quantity=0)
    )
    db_session.flush()

    # Add item to customer cart & place COD pickup order
    client.post("/api/store/cart/items", json={"product_id": prod.id, "quantity": 2}, headers=_auth(cust))
    with patch("app.api.routes.orders.bg_send_order_placed_emails") as mock_order_bg:
        co = client.post(
            "/api/store/orders/checkout",
            json={"fulfillment_type": "pickup", "payment_method": "cod"},
            headers=_auth(cust),
        )
        assert co.status_code == 201
        order_id = co.json()["id"]
        assert mock_order_bg.call_count == 1

    # Employee received in-app unread notification for the order
    notif_r = client.get("/api/staff/notifications", headers=_auth(emp))
    assert notif_r.status_code == 200
    assert notif_r.json()["unread_count"] >= 1
    matching = [n for n in notif_r.json()["items"] if n["order_id"] == order_id]
    assert len(matching) == 1

    # Mark notification read
    mr = client.post(f"/api/staff/notifications/{matching[0]['id']}/read", headers=_auth(emp))
    assert mr.status_code == 200
    assert mr.json()["is_read"] is True

    # Transition: confirmed -> packing ("Preparing") -> ready_for_pickup ("Ready")
    prep = client.patch(
        f"/api/staff/orders/{order_id}/status",
        json={"status": "packing"},
        headers=_auth(emp),
    )
    assert prep.status_code == 200
    assert prep.json()["status"] == "packing"

    with patch("app.api.routes.staff_orders.bg_send_order_ready_email") as mock_ready_bg:
        ready = client.patch(
            f"/api/staff/orders/{order_id}/status",
            json={"status": "ready_for_pickup"},
            headers=_auth(emp),
        )
        assert ready.status_code == 200
        assert ready.json()["status"] == "ready_for_pickup"
        assert mock_ready_bg.call_count == 1

    # Customer sees Ready status in customer portal API
    cust_order = client.get(f"/api/store/orders/{order_id}", headers=_auth(cust))
    assert cust_order.status_code == 200
    assert cust_order.json()["status"] == "ready_for_pickup"

    # Verify email templates contain required fields
    db_order = db_session.get(Order, order_id)
    assert db_order is not None
    c_subj, c_html, _ = build_customer_order_placed_email(db_order, "pending")
    assert c_subj == f"Your order #{db_order.order_number} is placed"
    assert "Email Milk 1L" in c_html
    assert "120.00" in c_html

    e_subj, e_html, _ = build_employee_new_order_email(db_order)
    assert e_subj == f"New order #{db_order.order_number} - please prepare"
    assert "9876543210" in e_html
    assert "Email Milk 1L" in e_html

    r_subj, r_html, _ = build_customer_order_ready_email(db_order, shop)
    assert r_subj == f"Your order #{db_order.order_number} is ready"
    assert "Ready for Pickup" in r_html
