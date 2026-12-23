"""Tests for Task 1: Customer Account profile (GET/PUT /api/customer/profile)."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import create_access_token
from app.models.enums import UserRole
from app.models.user import User


def _auth_header(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user.id, user.role.value)}"}


def test_customer_profile_get_put_and_validation(client: TestClient, db_session: Session) -> None:
    cust = User(
        full_name="Test Shopper",
        email="shopper_profile@example.com",
        phone=None,
        role=UserRole.CUSTOMER,
        auth_provider="google",
        google_sub="google-sub-profile-123",
        email_verified=True,
        is_active=True,
    )
    db_session.add(cust)
    db_session.commit()
    db_session.refresh(cust)

    headers = _auth_header(cust)

    # Initial GET
    res = client.get("/api/customer/profile", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["email"] == "shopper_profile@example.com"
    assert body["name"] == "Test Shopper"
    assert body["default_address"] is None

    # Invalid phone rejected
    bad_phone = client.put(
        "/api/customer/profile",
        headers=headers,
        json={"name": "Test Shopper", "phone": "12345"},
    )
    assert bad_phone.status_code == 422

    # Invalid age rejected (0 and decimal)
    bad_age = client.put(
        "/api/customer/profile",
        headers=headers,
        json={"name": "Test Shopper", "phone": "9876543210", "age": 0},
    )
    assert bad_age.status_code == 422

    bad_age_float = client.put(
        "/api/customer/profile",
        headers=headers,
        json={"name": "Test Shopper", "phone": "9876543210", "age": 25.5},
    )
    assert bad_age_float.status_code == 422

    # Valid PUT updates profile + saves default address; attempted email change is ignored
    ok = client.put(
        "/api/customer/profile",
        headers=headers,
        json={
            "name": "Edited Name",
            "email": "hacked@evil.com",
            "phone": "+91 98765-43210",
            "age": 28,
            "gender": "female",
            "address": {
                "line1": "12 MG Road",
                "line2": "Near Park",
                "city": "Vijayawada",
                "state": "Andhra Pradesh",
                "pincode": "520001",
            },
        },
    )
    assert ok.status_code == 200
    updated = ok.json()
    assert updated["name"] == "Edited Name"
    assert updated["email"] == "shopper_profile@example.com"
    assert updated["phone"] == "9876543210"
    assert updated["age"] == 28
    assert updated["gender"] == "female"
    assert updated["default_address"]["line1"] == "12 MG Road"
    assert updated["default_address"]["pincode"] == "520001"

    # Returning Google login MUST NOT overwrite the customer's edits
    with (
        patch.object(settings, "GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com"),
        patch.object(settings, "GOOGLE_CLIENT_SECRET", "test-client-secret"),
        patch.object(
            settings,
            "GOOGLE_REDIRECT_URI",
            "http://127.0.0.1:8001/api/auth/google/callback",
        ),
        patch.object(settings, "FRONTEND_URL", "http://localhost:5173"),
        patch(
            "app.api.routes.google_auth._exchange_code_with_google",
            return_value={"id_token": "fake"},
        ),
        patch(
            "app.api.routes.google_auth._verify_google_id_token",
            return_value={
                "sub": "google-sub-profile-123",
                "email": "shopper_profile@example.com",
                "email_verified": True,
                "name": "Google Original Name",
            },
        ),
    ):
        login_resp = client.get("/api/auth/google/login", follow_redirects=False)
        assert login_resp.status_code == 302
        state = parse_qs(urlparse(login_resp.headers["location"]).query)["state"][0]
        cb = client.get(
            f"/api/auth/google/callback?code=abc&state={state}",
            follow_redirects=False,
        )
    assert cb.status_code == 302
    assert "#ticket=" in cb.headers["location"]

    db_session.expire_all()
    refreshed = db_session.scalar(select(User).where(User.id == cust.id))
    assert refreshed is not None
    assert refreshed.full_name == "Edited Name"
    assert refreshed.phone == "9876543210"
    assert refreshed.age == 28
    assert refreshed.gender == "female"


def test_customer_profile_blocks_staff(client: TestClient, db_session: Session) -> None:
    mgr = db_session.scalar(select(User).where(User.role == UserRole.MANAGER).limit(1))
    assert mgr is not None
    res = client.get("/api/customer/profile", headers=_auth_header(mgr))
    assert res.status_code == 403
