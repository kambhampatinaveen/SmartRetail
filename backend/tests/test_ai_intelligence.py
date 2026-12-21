"""Tests for AI Intelligence (model verification, manager-only perms, reorder formula, dedup alerts, calendar, chatbot)."""

from __future__ import annotations

import math
from decimal import Decimal
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.bootstrap import get_default_shop
from app.core.security import create_access_token, hash_password
from app.models.analytics import Alert
from app.models.catalog import Product
from app.models.enums import UserRole
from app.models.inventory import Inventory
from app.models.user import User


def _auth(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user.id, user.role.value)}"}


def _make_user(db: Session, shop_id: int | None, role: UserRole, email: str) -> User:
    u = User(
        full_name=f"AI {role.value}",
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


def test_ai_intelligence_manager_only_permissions(
    client: TestClient, db_session: Session
) -> None:
    shop = get_default_shop(db_session)
    emp = _make_user(db_session, shop.id, UserRole.EMPLOYEE, "ai_emp@test.com")
    cust = _make_user(db_session, None, UserRole.CUSTOMER, "ai_cust@test.com")
    db_session.commit()

    endpoints = [
        ("GET", "/api/manager/ai-intelligence/summary"),
        ("GET", "/api/manager/ai-intelligence/forecasts?days=7"),
        ("GET", "/api/manager/ai-intelligence/reorder"),
        ("GET", "/api/manager/ai-intelligence/notifications"),
        ("POST", "/api/manager/ai-intelligence/notifications/sync"),
        ("GET", "/api/manager/ai-intelligence/sales-calendar"),
        ("GET", "/api/manager/ai-intelligence/verify-csv"),
    ]
    for method, url in endpoints:
        for actor in (emp, cust):
            r = client.request(method, url, headers=_auth(actor))
            assert r.status_code == 403, f"{method} {url} allowed {actor.role}: {r.status_code}"

    assert client.post("/api/manager/ai-intelligence/chat", json={"question": "top 5"}, headers=_auth(emp)).status_code == 403
    assert client.post("/api/manager/ai-intelligence/chat", json={"question": "top 5"}, headers=_auth(cust)).status_code == 403


def test_ai_intelligence_model_csv_match_summary_reorder_calendar_alerts_chatbot(
    client: TestClient, db_session: Session
) -> None:
    shop = get_default_shop(db_session)
    mgr = _make_user(db_session, shop.id, UserRole.MANAGER, "ai_mgr@test.com")
    db_session.commit()

    # 1. Model predictions match attached 30-day CSV within 0.01 (900/900)
    vr = client.get("/api/manager/ai-intelligence/verify-csv", headers=_auth(mgr))
    assert vr.status_code == 200
    v = vr.json()
    assert v["available"] is True
    assert v["total_rows"] == 900
    assert v["within_0_01"] == 900
    assert v["max_abs_diff"] <= 0.01
    assert v["passed"] is True

    # 2. Summary contains scores, label, as-of date, and real today's sales separately
    sr = client.get("/api/manager/ai-intelligence/summary", headers=_auth(mgr))
    assert sr.status_code == 200
    s = sr.json()
    assert s["label"] == "Demo based on sample data"
    assert s["analysis_as_of"] == "2025-12-31"
    assert s["model_scores"]["mae"] == 3.99
    assert s["model_scores"]["rmse"] == 5.77
    assert s["model_scores"]["wape"] == 18.81
    assert s["history_stats"]["products"] == 30
    assert s["history_stats"]["days"] == 1096
    assert "real_today_sales" in s

    # 3. Forecasts 7d & 30d with product filter
    f7 = client.get("/api/manager/ai-intelligence/forecasts?days=7&product_id=SRF001", headers=_auth(mgr))
    assert f7.status_code == 200
    assert len(f7.json()["rows"]) == 7
    f30 = client.get("/api/manager/ai-intelligence/forecasts?days=30", headers=_auth(mgr))
    assert f30.status_code == 200
    assert len(f30.json()["rows"]) == 900

    # 4. Reorder formula & non-destructive guarantee
    inv_before = db_session.scalar(select(func.count(Inventory.id)))
    rr = client.get("/api/manager/ai-intelligence/reorder?safety_pct=25", headers=_auth(mgr))
    assert rr.status_code == 200
    r_data = rr.json()
    assert r_data["total_products"] == 30
    for it in r_data["items"]:
        expected = max(0, math.ceil(it["demand_during_lead_time"] + it["safety_stock"] - it["current_stock"]))
        assert it["suggested_reorder_qty"] == expected
        assert it["suggested_reorder_qty"] >= 0
        assert it["reason"]
    assert db_session.scalar(select(func.count(Inventory.id))) == inv_before

    # 5. Notifications deduplication
    n1 = client.post("/api/manager/ai-intelligence/notifications/sync", headers=_auth(mgr))
    assert n1.status_code == 200
    count_after_first = n1.json()["total"]
    n2 = client.post("/api/manager/ai-intelligence/notifications/sync", headers=_auth(mgr))
    assert n2.status_code == 200
    assert n2.json()["created"] == 0
    assert n2.json()["total"] == count_after_first

    # 6. Sales calendar strictly past observed windows (no 2026 guessed dates)
    cr = client.get("/api/manager/ai-intelligence/sales-calendar", headers=_auth(mgr))
    assert cr.status_code == 200
    events = cr.json()["events"]
    assert len(events) >= 7
    for ev in events:
        for w in ev["observed_windows"]:
            assert w["year"] in (2023, 2024, 2025)

    # 7. Chatbot grounded answers (LLM disabled -> deterministic facts)
    with patch("app.services.ai_intelligence_service.get_llm_status", return_value={"provider": "none", "configured": False, "model": None, "label": "none"}):
        c1 = client.post("/api/manager/ai-intelligence/chat", json={"question": "Forecast for Rice 5 kg"}, headers=_auth(mgr))
        assert c1.status_code == 200
        assert "Rice 5 kg" in c1.json()["answer"]
        c2 = client.post("/api/manager/ai-intelligence/chat", json={"question": "Show model accuracy scores"}, headers=_auth(mgr))
        assert c2.status_code == 200
        assert "3.99" in c2.json()["answer"] and "5.77" in c2.json()["answer"] and "18.81" in c2.json()["answer"]
        c3 = client.post("/api/manager/ai-intelligence/chat", json={"question": "How did Diwali perform?"}, headers=_auth(mgr))
        assert c3.status_code == 200
        assert "Diwali" in c3.json()["answer"]
        c4 = client.post("/api/manager/ai-intelligence/chat", json={"question": "What is our real today's sales?"}, headers=_auth(mgr))
        assert c4.status_code == 200
        assert "Real sales today" in c4.json()["answer"]
