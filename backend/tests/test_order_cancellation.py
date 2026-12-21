"""Tests for Part 3: Customer order cancellation (status rules, reason, single stock restore, emails)."""

from __future__ import annotations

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
from app.services.email_service import bg_send_order_cancelled_emails


def _auth(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user.id, user.role.value)}"}


def _make_user(db: Session, shop_id: int | None, role: UserRole, email: str) -> User:
    u = User(
        full_name=f"Can {role.value}",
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


def _make_order(
    db: Session,
    shop_id: int,
    customer: User,
    product: Product,
    status: OrderStatus,
    order_number: str,
    qty: int = 2,
    payment_method: str = "cod",
    payment_status: PaymentStatus = PaymentStatus.PENDING,
) -> Order:
    o = Order(
        shop_id=shop_id,
        order_number=order_number,
        customer_id=customer.id,
        fulfillment_type="delivery",
        payment_method=payment_method,
        status=status,
        subtotal=Decimal("200.00"),
        discount_amount=Decimal("0.00"),
        tax_amount=Decimal("0.00"),
        shipping_fee=Decimal("0.00"),
        total_amount=Decimal("200.00"),
        shipping_address="Test Addr",
    )
    db.add(o)
    db.flush()
    db.add(
        OrderItem(
            order_id=o.id,
            product_id=product.id,
            quantity=qty,
            unit_price=Decimal("100.00"),
            line_total=Decimal("100.00") * qty,
        )
    )
    db.add(
        Payment(
            order_id=o.id,
            amount=Decimal("200.00"),
            currency="INR",
            method=PaymentMethod.CASH if payment_method == "cod" else PaymentMethod.UPI,
            status=payment_status,
        )
    )
    db.flush()
    return o


def test_cancel_allowed_in_packing_with_reason_restores_stock_once_and_emails(
    client: TestClient, db_session: Session
) -> None:
    shop = get_default_shop(db_session)
    cat = db_session.scalar(select(Category).where(Category.shop_id == shop.id).limit(1))
    assert cat is not None
    emp = _make_user(db_session, shop.id, UserRole.EMPLOYEE, "can_emp@test.com")
    cust = _make_user(db_session, None, UserRole.CUSTOMER, "can_cust@test.com")
    prod = Product(
        shop_id=shop.id,
        category_id=cat.id,
        name="Cancel Book",
        barcode="770000000001",
        price=Decimal("100.00"),
        purchase_price=Decimal("60.00"),
        min_stock=5,
        unit="unit",
        is_active=True,
        status=ProductStatus.ACTIVE,
    )
    db_session.add(prod)
    db_session.flush()
    inv = Inventory(
        shop_id=shop.id,
        product_id=prod.id,
        available_quantity=5,
        reserved_quantity=2,
        reorder_point=5,
    )
    db_session.add(inv)
    order = _make_order(db_session, shop.id, cust, prod, OrderStatus.PACKING, "ORD-CAN-0001", qty=2)
    db_session.commit()

    # Blank reason rejected
    assert (
        client.post(
            f"/api/store/orders/{order.id}/cancel",
            json={"reason": "  "},
            headers=_auth(cust),
        ).status_code
        == 422
    )

    with patch("app.api.routes.orders.bg_send_order_cancelled_emails") as mock_bg:
        res = client.post(
            f"/api/store/orders/{order.id}/cancel",
            json={"reason": "Ordered by mistake"},
            headers=_auth(cust),
        )
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "cancelled"
        assert body["cancel_reason"] == "Ordered by mistake"
        assert body["can_cancel"] is False
        mock_bg.assert_called_once_with(order.id)

    db_session.refresh(inv)
    assert inv.reserved_quantity == 0  # released once

    # Employee notification created
    assert (
        db_session.scalar(
            select(func.count(EmployeeNotification.id)).where(
                EmployeeNotification.user_id == emp.id,
                EmployeeNotification.order_id == order.id,
            )
        )
        == 1
    )

    # Second cancel rejected; stock NOT double-restored
    res2 = client.post(
        f"/api/store/orders/{order.id}/cancel",
        json={"reason": "Retry cancel"},
        headers=_auth(cust),
    )
    assert res2.status_code == 400
    db_session.refresh(inv)
    assert inv.reserved_quantity == 0
    assert inv.available_quantity == 5

    # Email sends ONCE to customer and ONCE to active employee separately
    with patch("app.services.email_service.is_smtp_configured", return_value=True), patch(
        "app.services.email_service._send_smtp"
    ) as mock_smtp:
        bg_send_order_cancelled_emails(order.id, db=db_session)
        bg_send_order_cancelled_emails(order.id, db=db_session)
        recipients = [c.args[0] for c in mock_smtp.call_args_list]
        assert "can_cust@test.com" in recipients
        assert "can_emp@test.com" in recipients
        assert recipients.count("can_cust@test.com") == 1
        assert recipients.count("can_emp@test.com") == 1


def test_cancel_blocked_at_ready_for_delivery_or_later(
    client: TestClient, db_session: Session
) -> None:
    shop = get_default_shop(db_session)
    cat = db_session.scalar(select(Category).where(Category.shop_id == shop.id).limit(1))
    assert cat is not None
    cust = _make_user(db_session, None, UserRole.CUSTOMER, "can_block@test.com")
    prod = Product(
        shop_id=shop.id,
        category_id=cat.id,
        name="Packed Item",
        barcode="770000000002",
        price=Decimal("100.00"),
        purchase_price=Decimal("60.00"),
        min_stock=5,
        unit="unit",
        is_active=True,
        status=ProductStatus.ACTIVE,
    )
    db_session.add(prod)
    db_session.flush()
    db_session.add(Inventory(shop_id=shop.id, product_id=prod.id, available_quantity=5, reserved_quantity=0, reorder_point=5))

    for idx, st in enumerate([OrderStatus.PACKED, OrderStatus.READY_FOR_PICKUP, OrderStatus.OUT_FOR_DELIVERY, OrderStatus.COMPLETED]):
        ord_obj = _make_order(db_session, shop.id, cust, prod, st, f"ORD-BLK-000{idx}", qty=1)
        db_session.commit()
        det = client.get(f"/api/store/orders/{ord_obj.id}", headers=_auth(cust))
        assert det.status_code == 200
        assert det.json()["can_cancel"] is False
        attempt = client.post(
            f"/api/store/orders/{ord_obj.id}/cancel",
            json={"reason": "Too late now"},
            headers=_auth(cust),
        )
        assert attempt.status_code == 400
