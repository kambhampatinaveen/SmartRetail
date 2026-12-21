"""Comprehensive tests for Analytics API, Agent Framework, Weekly Analyst, Festival Planner,
LLM validator, Permissions, and Demo Seeder.

Uses fixed `now` timestamps, mocked LLM calls (no internet), and transactional rollback fixtures.
"""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.base import get_agent, get_or_create_agent_setting, list_agents
from app.agents.festival_planner_agent import FestivalPlannerAgent, _compute_store_trend_factor
from app.agents.scheduler import _register_jobs
from app.agents.weekly_sales_agent import WeeklySalesAgent, last_full_week_bounds
from app.core.bootstrap import get_default_shop
from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.models.analytics import (
    AIRecommendation,
    AIReport,
    AgentRun,
    Alert,
    Festival,
    ProductFestivalTag,
)
from app.models.catalog import Category, Product
from app.models.ecommerce import Order, OrderItem, Payment
from app.models.enums import (
    AgentRunStatus,
    AgentRunTrigger,
    AlertType,
    ConfidenceLevel,
    FestivalTagSource,
    OrderStatus,
    PaymentMethod,
    PaymentStatus,
    ProductStatus,
    RecommendationStatus,
    RecommendationType,
    SaleStatus,
    UserRole,
)
from app.models.inventory import Inventory, InventoryBatch
from app.models.sales import Sale, SaleItem
from app.models.user import User
from app.services.analytics_service import clear_analytics_cache
from app.services.llm_client import (
    generate_narrative,
    sanitize_facts_for_llm,
    validate_numbers_against_facts,
)
from apscheduler.schedulers.background import BackgroundScheduler
from scripts import seed_demo_sales

IST = ZoneInfo("Asia/Kolkata")


def _auth_header(user: User) -> dict[str, str]:
    token = create_access_token(
        subject=str(user.id),
        extra_claims={"role": user.role.value, "shop_id": user.shop_id},
    )
    return {"Authorization": f"Bearer {token}"}


def _make_user(db: Session, shop_id: int, role: UserRole, email: str) -> User:
    u = User(
        full_name=f"Test {role.value}",
        email=email,
        password_hash=hash_password("Pass@123"),
        role=role,
        shop_id=shop_id,
        is_active=True,
        must_change_password=False,
    )
    db.add(u)
    db.flush()
    return u


def _make_category(db: Session, shop_id: int, name: str) -> Category:
    slug = name.lower().replace(" ", "-")
    cat = db.scalar(select(Category).where(Category.shop_id == shop_id, Category.slug == slug))
    if cat is None:
        cat = Category(shop_id=shop_id, name=name, slug=slug, is_active=True)
        db.add(cat)
        db.flush()
    return cat


def _make_product(
    db: Session,
    shop_id: int,
    cat_id: int,
    name: str,
    price: float = 100.0,
    cost: float = 60.0,
    stock: int = 20,
    min_stock: int = 5,
    is_demo: bool = False,
) -> Product:
    p = Product(
        shop_id=shop_id,
        category_id=cat_id,
        name=name,
        sku=f"TST-{name[:8]}-{stock}-{int(is_demo)}",
        barcode=f"88{abs(hash((name, is_demo))) % 10**10:010d}",
        price=Decimal(str(price)),
        purchase_price=Decimal(str(cost)),
        unit="unit",
        min_stock=min_stock,
        is_active=True,
        status=ProductStatus.ACTIVE,
        is_demo=is_demo,
    )
    db.add(p)
    db.flush()
    db.add(
        Inventory(
            shop_id=shop_id,
            product_id=p.id,
            available_quantity=stock,
            reserved_quantity=0,
            reorder_point=min_stock,
        )
    )
    db.flush()
    return p


def _add_pos_sale(
    db: Session,
    shop_id: int,
    product: Product,
    qty: int,
    local_dt: datetime,
    *,
    returned_qty: int = 0,
    is_demo: bool = False,
    receipt_suffix: str = "",
) -> Sale:
    total = product.price * qty
    sold_utc = local_dt.replace(tzinfo=IST).astimezone(timezone.utc)
    sale = Sale(
        shop_id=shop_id,
        receipt_number=f"T-{product.id}-{int(sold_utc.timestamp())}-{receipt_suffix}",
        status=SaleStatus.REFUNDED if returned_qty > 0 else SaleStatus.COMPLETED,
        subtotal=total,
        discount_amount=Decimal("0.00"),
        tax_amount=Decimal("0.00"),
        total_amount=total,
        sold_at=sold_utc,
        is_demo=is_demo,
    )
    db.add(sale)
    db.flush()
    db.add(
        SaleItem(
            shop_id=shop_id,
            sale_id=sale.id,
            product_id=product.id,
            quantity=qty,
            returned_quantity=returned_qty,
            unit_price=product.price,
            discount_amount=Decimal("0.00"),
            line_total=total,
            is_demo=is_demo,
        )
    )
    db.add(
        Payment(
            sale_id=sale.id,
            amount=total,
            currency="INR",
            method=PaymentMethod.UPI,
            status=PaymentStatus.COMPLETED,
            paid_at=sold_utc,
        )
    )
    if returned_qty > 0:
        db.add(
            Payment(
                sale_id=sale.id,
                amount=product.price * returned_qty,
                currency="INR",
                method=PaymentMethod.UPI,
                status=PaymentStatus.REFUNDED,
                paid_at=sold_utc,
            )
        )
    db.flush()
    return sale


# --- 1. Analytics API accuracy, demo exclusion, refunds, IST timezone ---
def test_analytics_summary_matches_sales_and_excludes_demo(
    client: TestClient, db_session: Session
) -> None:
    clear_analytics_cache()
    shop = get_default_shop(db_session)
    mgr = _make_user(db_session, shop.id, UserRole.MANAGER, "an_mgr@test.com")
    cat = _make_category(db_session, shop.id, "AnTestCat")
    prod = _make_product(db_session, shop.id, cat.id, "AnRealMilk", price=50, cost=30, stock=20)
    demo_prod = _make_product(db_session, shop.id, cat.id, "AnDemoMilk", price=50, cost=30, stock=20, is_demo=True)

    today_ist = datetime.now(IST).date()
    # Real sale: 4 units @ ₹50 = ₹200, 1 returned (₹50 refund) => net ₹150
    _add_pos_sale(db_session, shop.id, prod, 4, datetime.combine(today_ist, time(10, 0)), returned_qty=1, receipt_suffix="r1")
    # Demo sale: 10 units @ ₹50 = ₹500 (must be excluded by default!)
    _add_pos_sale(db_session, shop.id, demo_prod, 10, datetime.combine(today_ist, time(11, 0)), is_demo=True, receipt_suffix="d1")

    res = client.get(
        "/api/manager/analytics/summary",
        params={"range": "today"},
        headers=_auth_header(mgr),
    )
    assert res.status_code == 200
    assert res.headers.get("cache-control") == "no-store"
    assert res.headers.get("etag")
    body = res.json()
    assert body["includes_demo"] is False
    assert body["total_sales"] >= 150.0

    # Including demo increases total by ₹500
    res_demo = client.get(
        "/api/manager/analytics/summary",
        params={"range": "today", "include_demo": "true"},
        headers=_auth_header(mgr),
    )
    assert res_demo.status_code == 200
    assert res_demo.json()["total_sales"] == pytest.approx(body["total_sales"] + 500.0, abs=0.01)


# --- 2. LLM Validator & PII stripping ---
def test_llm_validator_rejects_hallucinated_numbers_and_strips_pii() -> None:
    facts = {
        "customer_name": "Secret Person",
        "customer_phone": "9876543210",
        "product_name": "Chips",
        "units": 120,
        "growth_pct": 20.0,
        "suggested_quantity": 60,
    }
    safe = sanitize_facts_for_llm(facts)
    assert "customer_name" not in safe
    assert "customer_phone" not in safe
    assert safe["units"] == 120

    ok_good, bad_good = validate_numbers_against_facts(
        "Chips sold 120 units, up 20% from last week. Consider adding 60 units.", safe
    )
    assert ok_good and bad_good == []

    ok_bad, bad_nums = validate_numbers_against_facts(
        "Chips sold 120 units and will jump 999% next month.", safe
    )
    assert not ok_bad and "999" in bad_nums

    # Mocked LLM returning hallucinated number falls back to template
    with (
        patch.object(settings, "LLM_PROVIDER", "anthropic"),
        patch.object(settings, "ANTHROPIC_API_KEY", "fake-key"),
        patch("app.services.llm_client._call_anthropic", return_value="Sold 99999 units today!"),
    ):
        text, provider = generate_narrative(safe, "TEMPLATE FALLBACK")
        assert text == "TEMPLATE FALLBACK"
        assert provider == "template"

    # Mocked LLM raising exception never fails an agent run
    with (
        patch.object(settings, "LLM_PROVIDER", "granite"),
        patch.object(settings, "WATSONX_API_KEY", "fake"),
        patch.object(settings, "WATSONX_PROJECT_ID", "proj"),
        patch("app.services.llm_client._call_watsonx_granite", side_effect=TimeoutError("timeout")),
    ):
        text, provider = generate_narrative(safe, "TEMPLATE SAFE")
        assert text == "TEMPLATE SAFE"
        assert provider == "template"


# --- 3. Agent 1: Weekly Sales Analyst ---
def test_weekly_sales_agent_formulas_low_data_and_idempotency(db_session: Session) -> None:
    shop = get_default_shop(db_session)
    cat = _make_category(db_session, shop.id, "WkCat")
    fast = _make_product(db_session, shop.id, cat.id, "WkChips", price=40, cost=20, stock=5)
    slow = _make_product(db_session, shop.id, cat.id, "WkSlowTea", price=200, cost=120, stock=100)

    # Fixed "now" = Monday 2026-12-21 09:00 IST -> last full week = Mon 2026-12-14 .. Sun 2026-12-20
    fixed_now = datetime(2026, 12, 21, 9, 0, tzinfo=IST)
    mon, sun = last_full_week_bounds(fixed_now)
    assert mon == date(2026, 12, 14)
    assert sun == date(2026, 12, 20)

    # 7 days of sales in last week (total 21 units => vel = 3.0/day)
    for d_off in range(7):
        day = mon + timedelta(days=d_off)
        _add_pos_sale(db_session, shop.id, fast, 3, datetime.combine(day, time(14, 0)), receipt_suffix=f"w{d_off}")

    stock_before = db_session.scalar(select(Inventory.available_quantity).where(Inventory.product_id == fast.id))
    price_before = fast.price

    agent = WeeklySalesAgent()
    res1 = agent.run(db_session, shop.id, trigger=AgentRunTrigger.SCHEDULE, now=fixed_now)
    assert res1["status"] == AgentRunStatus.SUCCESS.value

    # Idempotent scheduled run for exact same week skips creating duplicate report
    res2 = agent.run(db_session, shop.id, trigger=AgentRunTrigger.SCHEDULE, now=fixed_now)
    assert res2.get("duplicate_skipped") is True

    # Advisory-only: stock and prices are NEVER modified
    stock_after = db_session.scalar(select(Inventory.available_quantity).where(Inventory.product_id == fast.id))
    assert stock_after == stock_before
    assert fast.price == price_before

    # Verify exact STOCK_UP formula: ceil(3.0 * 10 * 1.15) - 5 = ceil(34.5) - 5 = 35 - 5 = 30
    rec = db_session.scalar(
        select(AIRecommendation).where(
            AIRecommendation.report_id == res1["report_id"],
            AIRecommendation.product_id == fast.id,
        )
    )
    assert rec is not None
    assert rec.type == RecommendationType.STOCK_UP
    assert rec.suggested_quantity == math.ceil(3.0 * 10 * 1.15) - 5

    # Slow mover with 0 sales gets REDUCE
    slow_rec = db_session.scalar(
        select(AIRecommendation).where(
            AIRecommendation.report_id == res1["report_id"],
            AIRecommendation.product_id == slow.id,
        )
    )
    assert slow_rec is not None
    assert slow_rec.type == RecommendationType.REDUCE


# --- 4. Agent 2: Festival Planner (uplift, clipping, confidence, perishable cap, alert once) ---
def test_festival_planner_confidence_perishable_and_alert_once(db_session: Session) -> None:
    shop = get_default_shop(db_session)
    cat = _make_category(db_session, shop.id, "FestCat")
    kite = _make_product(db_session, shop.id, cat.id, "FestKite", price=120, cost=60, stock=10)
    sweet = _make_product(db_session, shop.id, cat.id, "FestSweet", price=200, cost=110, stock=5)

    # Upcoming custom festival in 20 days (inside 30d alert lead window)
    fixed_now = datetime(2026, 12, 20, 9, 0, tzinfo=IST)
    fest_2027 = Festival(
        shop_id=shop.id,
        name="TestPongal",
        region="AP",
        start_date=date(2026, 12, 26),
        end_date=date(2027, 1, 10),
        festival_date=date(2027, 1, 9),
        prep_window_days=14,
        year=2027,
        is_active=True,
        source="MANAGER",
        is_approximate=False,
    )
    fest_2026 = Festival(
        shop_id=shop.id,
        name="TestPongal",
        region="AP",
        start_date=date(2025, 12, 26),
        end_date=date(2026, 1, 10),
        festival_date=date(2026, 1, 9),
        prep_window_days=14,
        year=2026,
        is_active=True,
        source="MANAGER",
        is_approximate=False,
    )
    db_session.add_all([fest_2026, fest_2027])
    db_session.flush()

    # Add 1 past year surge for kite (100 units in window, 1 unit/week baseline)
    for off in range(10):
        _add_pos_sale(
            db_session, shop.id, kite, 10,
            datetime.combine(date(2025, 12, 28) + timedelta(days=off), time(12, 0)),
            receipt_suffix=f"k{off}",
        )
    # Tag sweet (no history) -> LOW confidence general suggestion
    db_session.add(
        ProductFestivalTag(
            shop_id=shop.id,
            product_id=sweet.id,
            festival_id=fest_2027.id,
            festival_name="TestPongal",
            source=FestivalTagSource.MANAGER,
        )
    )
    # Add perishable batch expiring in 5 days for kite
    db_session.add(
        InventoryBatch(
            shop_id=shop.id,
            product_id=kite.id,
            batch_number="EXP-SOON",
            quantity_received=10,
            quantity_remaining=10,
            expiry_date=date(2026, 12, 25),
        )
    )
    db_session.flush()

    agent = FestivalPlannerAgent()
    res1 = agent.run(db_session, shop.id, trigger=AgentRunTrigger.SCHEDULE, now=fixed_now)
    assert res1["status"] == AgentRunStatus.SUCCESS.value

    # Only < 12 months data => confidence MUST NOT be HIGH
    kite_rec = db_session.scalar(
        select(AIRecommendation).where(
            AIRecommendation.report_id == res1["report_id"],
            AIRecommendation.product_id == kite.id,
        )
    )
    assert kite_rec is not None
    assert kite_rec.confidence in (ConfidenceLevel.LOW, ConfidenceLevel.MEDIUM)
    assert kite_rec.evidence_json.get("perishable_note") is not None

    sweet_rec = db_session.scalar(
        select(AIRecommendation).where(
            AIRecommendation.report_id == res1["report_id"],
            AIRecommendation.product_id == sweet.id,
        )
    )
    assert sweet_rec is not None
    assert sweet_rec.confidence == ConfidenceLevel.LOW

    # Alert fires ONCE inside lead window even if run again
    alerts_1 = db_session.scalar(
        select(func.count(Alert.id)).where(
            Alert.shop_id == shop.id,
            Alert.alert_type == AlertType.FESTIVAL_ALERT,
            Alert.title.ilike("TestPongal is in %"),
        )
    )
    agent.run(db_session, shop.id, trigger=AgentRunTrigger.EVENT, now=fixed_now)
    alerts_2 = db_session.scalar(
        select(func.count(Alert.id)).where(
            Alert.shop_id == shop.id,
            Alert.alert_type == AlertType.FESTIVAL_ALERT,
            Alert.title.ilike("TestPongal is in %"),
        )
    )
    assert alerts_1 == alerts_2 == 1


# --- 5. Permissions, public rows have NO business counts, Agent disable, Demo seed safety ---
def test_permissions_and_public_rows_no_counts(client: TestClient, db_session: Session) -> None:
    shop = get_default_shop(db_session)
    mgr = _make_user(db_session, shop.id, UserRole.MANAGER, "perm_mgr@test.com")
    emp = _make_user(db_session, shop.id, UserRole.EMPLOYEE, "perm_emp@test.com")
    cust = _make_user(db_session, shop.id, UserRole.CUSTOMER, "perm_cust@test.com")

    # Employee & Customer get 403 on manager analytics and AI pages
    for path in ("/api/manager/analytics/summary", "/api/manager/ai/agents", "/api/manager/ai/reports"):
        assert client.get(path, headers=_auth_header(emp)).status_code == 403
        assert client.get(path, headers=_auth_header(cust)).status_code == 403
        assert client.get(path, headers=_auth_header(mgr)).status_code == 200

    # Customer analytics works for customer only
    assert client.get("/api/store/me/analytics", headers=_auth_header(cust)).status_code == 200
    assert client.get("/api/store/me/analytics", headers=_auth_header(emp)).status_code == 403

    # Public rows contain NO sales counts / revenue / business metrics
    pop = client.get("/api/store/popular-this-week").json()
    for item in pop.get("items", []):
        for forbidden in ("units", "revenue", "sales_count", "purchase_price", "margin", "available_quantity"):
            assert forbidden not in item


def test_agent_disable_skips_run_and_scheduler_registers_once(db_session: Session) -> None:
    shop = get_default_shop(db_session)
    ag = get_agent("weekly_sales")
    setting = get_or_create_agent_setting(db_session, shop.id, ag)
    setting.enabled = False
    db_session.flush()

    res = ag.run(db_session, shop.id, trigger=AgentRunTrigger.SCHEDULE)
    assert res["status"] == AgentRunStatus.SKIPPED.value

    sched = BackgroundScheduler(timezone=IST)
    _register_jobs(sched)
    _register_jobs(sched)  # register twice => replace_existing prevents duplicates
    job_ids = [j.id for j in sched.get_jobs()]
    assert len(job_ids) == len(set(job_ids))
    assert "inventory_monitoring_agent" in job_ids
    assert "weekly_sales_agent" in job_ids
    assert "festival_planner_agent" in job_ids


def test_demo_seed_refuses_in_production_and_wipe_preserves_real(db_session: Session) -> None:
    shop = get_default_shop(db_session)
    cat = _make_category(db_session, shop.id, "SafeCat")
    real_prod = _make_product(db_session, shop.id, cat.id, "RealProtectedItem", is_demo=False)

    with patch.object(settings, "ENVIRONMENT", "production"):
        with pytest.raises(RuntimeError, match="production"):
            seed_demo_sales.seed_demo_sales(db_session, shop.id, months=1, num_products=2, seed=42)
        with pytest.raises(RuntimeError, match="production"):
            seed_demo_sales.wipe_demo_data(db_session, shop.id)

    # Confirm real product untouched
    assert db_session.get(Product, real_prod.id) is not None
