"""Tests for Part 2: Stock thresholds, out-of-stock blocking, and Notify Me restock emails."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.bootstrap import get_default_shop
from app.core.security import create_access_token, hash_password
from app.models.catalog import Category, Product
from app.models.ecommerce import StockNotification
from app.models.enums import ProductStatus, UserRole
from app.models.inventory import Inventory
from app.models.user import User
from app.services.email_service import bg_send_back_in_stock_emails


def _auth(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user.id, user.role.value)}"}


def _make_user(db: Session, shop_id: int | None, role: UserRole, email: str) -> User:
    u = User(
        full_name=f"Stock {role.value}",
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


def _make_product(
    db: Session,
    shop_id: int,
    cat_id: int,
    name: str,
    barcode: str,
    available: int,
    min_stock: int = 0,
    reorder_point: int = 0,
) -> Product:
    p = Product(
        shop_id=shop_id,
        category_id=cat_id,
        name=name,
        barcode=barcode,
        price=Decimal("100.00"),
        purchase_price=Decimal("60.00"),
        min_stock=min_stock,
        unit="unit",
        is_active=True,
        status=ProductStatus.ACTIVE,
    )
    db.add(p)
    db.flush()
    db.add(
        Inventory(
            shop_id=shop_id,
            product_id=p.id,
            available_quantity=available,
            reserved_quantity=0,
            reorder_point=reorder_point,
        )
    )
    db.flush()
    return p


def test_stock_status_uses_reorder_level_or_default_5(
    client: TestClient, db_session: Session
) -> None:
    shop = get_default_shop(db_session)
    cat = db_session.scalar(select(Category).where(Category.shop_id == shop.id).limit(1))
    assert cat is not None

    p_default_low = _make_product(db_session, shop.id, cat.id, "Def Low 5", "880000000001", available=5, min_stock=0, reorder_point=0)
    p_default_ok = _make_product(db_session, shop.id, cat.id, "Def Ok 6", "880000000002", available=6, min_stock=0, reorder_point=0)
    p_custom_ok = _make_product(db_session, shop.id, cat.id, "Custom Ok 4", "880000000003", available=4, min_stock=2, reorder_point=3)
    p_oos = _make_product(db_session, shop.id, cat.id, "Zero Stock", "880000000004", available=0, min_stock=5, reorder_point=5)
    db_session.commit()

    assert client.get(f"/api/store/products/{p_default_low.id}").json()["stock_status"] == "low_stock"
    assert client.get(f"/api/store/products/{p_default_ok.id}").json()["stock_status"] == "in_stock"
    assert client.get(f"/api/store/products/{p_custom_ok.id}").json()["stock_status"] == "in_stock"
    assert client.get(f"/api/store/products/{p_oos.id}").json()["stock_status"] == "out_of_stock"


def test_oos_blocked_notify_me_dedup_and_restock_email_once(
    client: TestClient, db_session: Session
) -> None:
    shop = get_default_shop(db_session)
    cat = db_session.scalar(select(Category).where(Category.shop_id == shop.id).limit(1))
    assert cat is not None
    mgr = _make_user(db_session, shop.id, UserRole.MANAGER, "sn_mgr@test.com")
    cust = _make_user(db_session, None, UserRole.CUSTOMER, "sn_cust@test.com")
    prod = _make_product(db_session, shop.id, cat.id, "Outage Soap", "880000000010", available=0, min_stock=5, reorder_point=5)
    db_session.commit()

    # Cart add blocked when 0 stock
    bad_add = client.post(
        "/api/store/cart/items",
        json={"product_id": prod.id, "quantity": 1},
        headers=_auth(cust),
    )
    assert bad_add.status_code == 400
    assert "unavailable" in bad_add.json()["detail"].lower()

    # Notify Me saves ONE row per customer per product
    r1 = client.post(f"/api/store/products/{prod.id}/notify-me", headers=_auth(cust))
    r2 = client.post(f"/api/store/products/{prod.id}/notify-me", headers=_auth(cust))
    assert r1.status_code == 200 and r1.json()["notify_requested"] is True
    assert r2.status_code == 200 and r2.json()["notify_requested"] is True
    assert (
        db_session.scalar(
            select(func.count(StockNotification.id)).where(
                StockNotification.product_id == prod.id,
                StockNotification.customer_id == cust.id,
            )
        )
        == 1
    )
    assert client.get(f"/api/store/products/{prod.id}/notify-me", headers=_auth(cust)).json()["notify_requested"] is True

    # Restock 0 -> 10 via manager add-stock triggers background task
    with patch("app.api.routes.inventory.bg_send_back_in_stock_emails") as mock_bg:
        rs = client.post(
            f"/api/inventory/{prod.id}/add-stock",
            json={"quantity": 10, "reason": "Restocked"},
            headers=_auth(mgr),
        )
        assert rs.status_code == 200
        mock_bg.assert_called_once_with(prod.id)

    # Calling bg_send_back_in_stock_emails sends SMTP email ONCE with product link
    with patch("app.services.email_service.is_smtp_configured", return_value=True), patch(
        "app.services.email_service._send_smtp"
    ) as mock_smtp:
        bg_send_back_in_stock_emails(prod.id, db=db_session)
        bg_send_back_in_stock_emails(prod.id, db=db_session)  # second run must NOT re-send
        assert mock_smtp.call_count == 1
        sent_to, sent_subj, sent_html, sent_text = mock_smtp.call_args[0]
        assert sent_to == "sn_cust@test.com"
        assert "Outage Soap" in sent_subj
        assert f"/shop/products/{prod.id}" in sent_html
        assert f"/shop/products/{prod.id}" in sent_text
