"""Tests for Part 4: 48-hour customer order returns, sellable-only restock, no auto-refund, emails."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.bootstrap import get_default_shop
from app.core.security import create_access_token, hash_password
from app.models.analytics import EmployeeNotification
from app.models.catalog import Category, Product
from app.models.ecommerce import Order, OrderItem, Payment
from app.models.enums import OrderStatus, PaymentMethod, PaymentStatus, ProductStatus, UserRole
from app.models.inventory import Inventory
from app.models.user import User
from app.services.email_service import (
    bg_send_return_decision_email,
    bg_send_return_requested_emails,
)


def _auth(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user.id, user.role.value)}"}


def _make_user(db: Session, shop_id: int | None, role: UserRole, email: str) -> User:
    u = User(
        full_name=f"Ret {role.value}",
        email=email,
        phone="9876543210",
        password_hash=hash_password("Pass@123"),
        role=role,
        shop_id=shop_id,
        is_active=True,
        must_change_password=False,
    )
    db.add(u)
    db.flush()
    return u


def _make_prod(db: Session, shop_id: int, cat_id: int, name: str, barcode: str, stock: int) -> tuple[Product, Inventory]:
    p = Product(
        shop_id=shop_id,
        category_id=cat_id,
        name=name,
        barcode=barcode,
        price=Decimal("150.00"),
        purchase_price=Decimal("80.00"),
        min_stock=5,
        unit="unit",
        is_active=True,
        status=ProductStatus.ACTIVE,
    )
    db.add(p)
    db.flush()
    inv = Inventory(
        shop_id=shop_id,
        product_id=p.id,
        available_quantity=stock,
        reserved_quantity=0,
        reorder_point=5,
    )
    db.add(inv)
    db.flush()
    return p, inv


def test_return_window_duplicate_guard_sellable_only_and_no_auto_refund(
    client: TestClient, db_session: Session
) -> None:
    shop = get_default_shop(db_session)
    cat = db_session.scalar(select(Category).where(Category.shop_id == shop.id).limit(1))
    assert cat is not None
    emp = _make_user(db_session, shop.id, UserRole.EMPLOYEE, "ret_emp@test.com")
    cust = _make_user(db_session, None, UserRole.CUSTOMER, "ret_cust@test.com")
    p_good, inv_good = _make_prod(db_session, shop.id, cat.id, "Sellable Toy", "660000000001", 5)
    p_dmg, inv_dmg = _make_prod(db_session, shop.id, cat.id, "Damaged Jar", "660000000002", 5)

    # Order 1: expired 49h ago
    o_old = Order(
        shop_id=shop.id,
        order_number="ORD-RET-OLD",
        customer_id=cust.id,
        fulfillment_type="delivery",
        payment_method="online",
        status=OrderStatus.COMPLETED,
        subtotal=Decimal("150.00"),
        discount_amount=Decimal("0.00"),
        tax_amount=Decimal("0.00"),
        shipping_fee=Decimal("0.00"),
        total_amount=Decimal("150.00"),
        delivered_at=datetime.now(timezone.utc) - timedelta(hours=49),
    )
    db_session.add(o_old)
    db_session.flush()
    oi_old = OrderItem(order_id=o_old.id, product_id=p_good.id, quantity=1, unit_price=Decimal("150.00"), line_total=Decimal("150.00"))
    db_session.add(oi_old)
    db_session.commit()

    assert client.get(f"/api/store/orders/{o_old.id}", headers=_auth(cust)).json()["can_return"] is False
    exp_r = client.post(
        f"/api/store/orders/{o_old.id}/returns",
        json={"items": [{"order_item_id": oi_old.id, "quantity": 1}], "reason": "Too late"},
        headers=_auth(cust),
    )
    assert exp_r.status_code == 400
    assert "48" in exp_r.json()["detail"]

    # Order 2: completed 5h ago (eligible)
    o_ok = Order(
        shop_id=shop.id,
        order_number="ORD-RET-OK",
        customer_id=cust.id,
        fulfillment_type="delivery",
        payment_method="online",
        status=OrderStatus.COMPLETED,
        subtotal=Decimal("300.00"),
        discount_amount=Decimal("0.00"),
        tax_amount=Decimal("0.00"),
        shipping_fee=Decimal("0.00"),
        total_amount=Decimal("300.00"),
        delivered_at=datetime.now(timezone.utc) - timedelta(hours=5),
    )
    db_session.add(o_ok)
    db_session.flush()
    oi_good = OrderItem(order_id=o_ok.id, product_id=p_good.id, quantity=1, unit_price=Decimal("150.00"), line_total=Decimal("150.00"))
    oi_dmg = OrderItem(order_id=o_ok.id, product_id=p_dmg.id, quantity=1, unit_price=Decimal("150.00"), line_total=Decimal("150.00"))
    pay = Payment(order_id=o_ok.id, amount=Decimal("300.00"), currency="INR", method=PaymentMethod.UPI, status=PaymentStatus.COMPLETED)
    db_session.add_all([oi_good, oi_dmg, pay])
    db_session.commit()

    assert client.get(f"/api/store/orders/{o_ok.id}", headers=_auth(cust)).json()["can_return"] is True

    with patch("app.api.routes.order_returns.bg_send_return_requested_emails") as mock_req_bg:
        created = client.post(
            f"/api/store/orders/{o_ok.id}/returns",
            json={
                "items": [
                    {"order_item_id": oi_good.id, "quantity": 1},
                    {"order_item_id": oi_dmg.id, "quantity": 1},
                ],
                "reason": "One jar arrived broken",
            },
            headers=_auth(cust),
        )
        assert created.status_code == 201
        ret = created.json()
        assert ret["status"] == "REQUESTED"
        assert Decimal(str(ret["refund_amount"])) == Decimal("300.00")
        mock_req_bg.assert_called_once_with(ret["id"])

    # Duplicate request blocked
    dup = client.post(
        f"/api/store/orders/{o_ok.id}/returns",
        json={"items": [{"order_item_id": oi_good.id, "quantity": 1}], "reason": "Duplicate"},
        headers=_auth(cust),
    )
    assert dup.status_code == 409

    # Employee notification created
    assert (
        db_session.scalar(
            select(func.count(EmployeeNotification.id)).where(
                EmployeeNotification.user_id == emp.id,
                EmployeeNotification.order_id == o_ok.id,
            )
        )
        == 1
    )

    # Confirm: sellable item restocked, damaged item NOT restocked, payment NOT auto-refunded
    items_by_prod = {it["product_id"]: it["id"] for it in ret["items"]}
    with patch("app.api.routes.order_returns.bg_send_return_decision_email") as mock_dec_bg:
        conf = client.post(
            f"/api/staff/returns/{ret['id']}/confirm",
            json={
                "items": [
                    {"return_item_id": items_by_prod[p_good.id], "is_sellable": True},
                    {"return_item_id": items_by_prod[p_dmg.id], "is_sellable": False},
                ]
            },
            headers=_auth(emp),
        )
        assert conf.status_code == 200
        assert conf.json()["status"] == "CONFIRMED"
        mock_dec_bg.assert_called_once_with(ret["id"])

    db_session.refresh(inv_good)
    db_session.refresh(inv_dmg)
    db_session.refresh(pay)
    assert inv_good.available_quantity == 6  # sellable restocked
    assert inv_dmg.available_quantity == 5   # damaged NOT restocked
    assert pay.status == PaymentStatus.COMPLETED  # NEVER auto-refunded

    # Emails sent once each
    with patch("app.services.email_service.is_smtp_configured", return_value=True), patch(
        "app.services.email_service._send_smtp"
    ) as mock_smtp:
        bg_send_return_requested_emails(ret["id"], db=db_session)
        bg_send_return_requested_emails(ret["id"], db=db_session)
        recips_req = [c.args[0] for c in mock_smtp.call_args_list]
        assert recips_req.count("ret_cust@test.com") == 1
        assert recips_req.count("ret_emp@test.com") == 1

        mock_smtp.reset_mock()
        bg_send_return_decision_email(ret["id"], db=db_session)
        bg_send_return_decision_email(ret["id"], db=db_session)
        assert mock_smtp.call_count == 1
        assert mock_smtp.call_args[0][0] == "ret_cust@test.com"


def test_reject_return_requires_reason_and_does_not_restock(
    client: TestClient, db_session: Session
) -> None:
    shop = get_default_shop(db_session)
    cat = db_session.scalar(select(Category).where(Category.shop_id == shop.id).limit(1))
    assert cat is not None
    emp = _make_user(db_session, shop.id, UserRole.EMPLOYEE, "rej_emp@test.com")
    cust = _make_user(db_session, None, UserRole.CUSTOMER, "rej_cust@test.com")
    prod, inv = _make_prod(db_session, shop.id, cat.id, "Reject Item", "660000000003", 4)

    o = Order(
        shop_id=shop.id,
        order_number="ORD-RET-REJ",
        customer_id=cust.id,
        fulfillment_type="pickup",
        payment_method="cod",
        status=OrderStatus.COMPLETED,
        subtotal=Decimal("150.00"),
        discount_amount=Decimal("0.00"),
        tax_amount=Decimal("0.00"),
        shipping_fee=Decimal("0.00"),
        total_amount=Decimal("150.00"),
        delivered_at=datetime.now(timezone.utc) - timedelta(hours=2),
    )
    db_session.add(o)
    db_session.flush()
    oi = OrderItem(order_id=o.id, product_id=prod.id, quantity=1, unit_price=Decimal("150.00"), line_total=Decimal("150.00"))
    db_session.add(oi)
    db_session.commit()

    ret_id = client.post(
        f"/api/store/orders/{o.id}/returns",
        json={"items": [{"order_item_id": oi.id, "quantity": 1}], "reason": "Opened item"},
        headers=_auth(cust),
    ).json()["id"]

    # Blank reason rejected
    assert (
        client.post(
            f"/api/staff/returns/{ret_id}/reject",
            json={"rejection_reason": "  "},
            headers=_auth(emp),
        ).status_code
        == 422
    )

    rej = client.post(
        f"/api/staff/returns/{ret_id}/reject",
        json={"rejection_reason": "Seal was broken after delivery"},
        headers=_auth(emp),
    )
    assert rej.status_code == 200
    assert rej.json()["status"] == "REJECTED"
    assert rej.json()["rejection_reason"] == "Seal was broken after delivery"
    db_session.refresh(inv)
    assert inv.available_quantity == 4
