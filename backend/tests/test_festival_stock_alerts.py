"""Tests for Task 5: AI Festival Stock Alert & Festival Calendar."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.bootstrap import get_default_shop
from app.core.security import create_access_token
from app.models.analytics import Festival
from app.models.catalog import Category, Product
from app.models.enums import ProductStatus, SaleStatus, UserRole
from app.models.inventory import Inventory
from app.models.sales import Sale, SaleItem
from app.models.user import User
from app.services.festival_stock_alert_service import analyze_festival_stock


def _manager_headers(db: Session) -> dict[str, str]:
    mgr = db.scalar(select(User).where(User.role == UserRole.MANAGER).limit(1))
    assert mgr is not None
    return {"Authorization": f"Bearer {create_access_token(mgr.id, mgr.role.value)}"}


def test_festival_stock_alert_formula_and_no_past_data(
    client: TestClient, db_session: Session
) -> None:
    shop = get_default_shop(db_session)
    mgr = db_session.scalar(select(User).where(User.role == UserRole.MANAGER).limit(1))
    assert mgr is not None

    cat = Category(shop_id=shop.id, name="Festival Sweets Test", slug="festival-sweets-test")
    db_session.add(cat)
    db_session.flush()

    prod = Product(
        shop_id=shop.id,
        category_id=cat.id,
        name="Kaju Katli Box",
        price=Decimal("500.00"),
        purchase_price=Decimal("300.00"),
        min_stock=10,
        status=ProductStatus.ACTIVE,
        is_active=True,
        is_demo=False,
    )
    db_session.add(prod)
    db_session.flush()

    db_session.add(
        Inventory(
            shop_id=shop.id,
            product_id=prod.id,
            available_quantity=15,
            reserved_quantity=3,  # sellable = 12
        )
    )
    db_session.flush()

    # Last year's festival date = 2026-01-14; this year's = 2027-01-14 (10 days after 2027-01-04)
    ly_date = date(2026, 1, 14)
    ty_date = date(2027, 1, 14)
    today = date(2027, 1, 4)

    # Normal baseline sale (20 days before window): 11 units total over 60 days (~0.18/day)
    base_dt = datetime(2025, 12, 10, 10, 0, tzinfo=timezone.utc)
    sale_base = Sale(
        shop_id=shop.id,
        receipt_number="TEST-FEST-BASE-001",
        cashier_id=mgr.id,
        subtotal=Decimal("5500.00"),
        total_amount=Decimal("5500.00"),
        status=SaleStatus.COMPLETED,
        sold_at=base_dt,
        is_demo=False,
    )
    db_session.add(sale_base)
    db_session.flush()
    db_session.add(
        SaleItem(
            shop_id=shop.id,
            sale_id=sale_base.id,
            product_id=prod.id,
            quantity=11,
            unit_price=Decimal("500.00"),
            line_total=Decimal("5500.00"),
            is_demo=False,
        )
    )

    # Festival window sale (5 days before ly_date): 30 units (~2.73/day > 0.18/day)
    fest_dt = datetime(2026, 1, 9, 10, 0, tzinfo=timezone.utc)
    sale_fest = Sale(
        shop_id=shop.id,
        receipt_number="TEST-FEST-WIN-001",
        cashier_id=mgr.id,
        subtotal=Decimal("15000.00"),
        total_amount=Decimal("15000.00"),
        status=SaleStatus.COMPLETED,
        sold_at=fest_dt,
        is_demo=False,
    )
    db_session.add(sale_fest)
    db_session.flush()
    db_session.add(
        SaleItem(
            shop_id=shop.id,
            sale_id=sale_fest.id,
            product_id=prod.id,
            quantity=30,
            unit_price=Decimal("500.00"),
            line_total=Decimal("15000.00"),
            is_demo=False,
        )
    )

    fest_with_data = Festival(
        shop_id=shop.id,
        name="Test Sankranti",
        region="AP",
        festival_date=ty_date,
        last_year_date=ly_date,
        start_date=ty_date - timedelta(days=10),
        end_date=ty_date,
        prep_window_days=10,
        year=2027,
        is_active=True,
        source="MANAGER",
        is_approximate=False,
    )
    fest_no_data = Festival(
        shop_id=shop.id,
        name="Test Empty Festival",
        region="IN",
        festival_date=date(2027, 1, 8),
        last_year_date=date(2020, 5, 1),  # no sales here
        start_date=date(2026, 12, 29),
        end_date=date(2027, 1, 8),
        prep_window_days=10,
        year=2027,
        is_active=True,
        source="MANAGER",
        is_approximate=False,
    )
    db_session.add_all([fest_with_data, fest_no_data])
    db_session.commit()

    # Check formula with LLM mocked out
    with patch("app.services.festival_stock_alert_service.generate_narrative") as mock_llm:
        mock_llm.return_value = ("Mocked explanation.", "template")
        res = analyze_festival_stock(db_session, shop.id, fest_with_data, today=today)
    assert res["has_past_data"] is True
    assert res["days_until"] == 10
    p_row = next(r for r in res["products"] if r["product_id"] == prod.id)
    assert p_row["units_sold_last_year"] == 30
    assert p_row["expected_demand"] == 30
    assert p_row["current_stock"] == 12
    assert p_row["min_stock"] == 10
    # max(0, 30 + 10 - 12) = 28
    assert p_row["units_to_restock"] == 28

    # Check "Not enough past data" when no sales exist
    empty_res = analyze_festival_stock(db_session, shop.id, fest_no_data, today=today)
    assert empty_res["has_past_data"] is False
    assert "Not enough past data" in empty_res["alert_message"]

    # Check manager calendar CRUD API
    headers = _manager_headers(db_session)
    create_resp = client.post(
        "/api/manager/festival-alerts/festivals",
        headers=headers,
        json={
            "name": "Test Ugadi API",
            "festival_date": "2027-04-07",
            "last_year_date": "2026-03-19",
            "category_ids": [cat.id],
            "product_ids": [prod.id],
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["name"] == "Test Ugadi API"
    assert prod.id in created["product_ids"]
    assert cat.id in created["category_ids"]

    upd_resp = client.put(
        f"/api/manager/festival-alerts/festivals/{created['id']}",
        headers=headers,
        json={"festival_date": "2027-04-08", "notes": "Updated date"},
    )
    assert upd_resp.status_code == 200
    assert upd_resp.json()["festival_date"] == "2027-04-08"


def test_festival_alerts_block_customer(client: TestClient, db_session: Session) -> None:
    cust = User(
        full_name="Regular Customer",
        email="fest_block@example.com",
        role=UserRole.CUSTOMER,
        is_active=True,
    )
    db_session.add(cust)
    db_session.commit()
    db_session.refresh(cust)
    token = create_access_token(cust.id, cust.role.value)
    resp = client.get(
        "/api/manager/festival-alerts/active",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403
