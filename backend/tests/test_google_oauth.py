"""Tests for customer-only Google OAuth 2.0 Authorization Code flow.

All Google HTTP and ID token verification calls are mocked (no internet needed).
"""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password
from app.models.enums import UserRole
from app.models.user import User


def _extract_state(location: str) -> str:
    return parse_qs(urlparse(location).query)["state"][0]


def _extract_fragment_param(location: str, key: str) -> str:
    return parse_qs(urlparse(location).fragment)[key][0]


def _enable_google():
    return (
        patch.object(settings, "GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com"),
        patch.object(settings, "GOOGLE_CLIENT_SECRET", "test-client-secret"),
        patch.object(settings, "GOOGLE_REDIRECT_URI", "http://127.0.0.1:8001/api/auth/google/callback"),
        patch.object(settings, "FRONTEND_URL", "http://localhost:5173"),
    )


def test_google_config_and_unconfigured_redirect(client: TestClient) -> None:
    with (
        patch.object(settings, "GOOGLE_CLIENT_ID", ""),
        patch.object(settings, "GOOGLE_CLIENT_SECRET", ""),
    ):
        cfg = client.get("/api/auth/google/config")
        assert cfg.status_code == 200
        assert cfg.json() == {"enabled": False}

        resp = client.get("/api/auth/google/login", follow_redirects=False)
        assert resp.status_code == 302
        assert "google_error=not_configured" in resp.headers["location"]


def test_google_login_redirect_scopes_and_state_checks(client: TestClient) -> None:
    p1, p2, p3, p4 = _enable_google()
    with p1, p2, p3, p4:
        cfg = client.get("/api/auth/google/config")
        assert cfg.json() == {"enabled": True}

        login_resp = client.get("/api/auth/google/login?next=/shop/cart", follow_redirects=False)
        assert login_resp.status_code == 302
        loc = login_resp.headers["location"]
        qs = parse_qs(urlparse(loc).query)
        assert "https://accounts.google.com/o/oauth2/v2/auth" in loc
        assert qs["scope"] == ["openid email profile"]
        assert qs["response_type"] == ["code"]
        assert qs["client_id"] == ["test-client-id.apps.googleusercontent.com"]
        assert len(qs["state"][0]) >= 20
        assert "sr_google_oauth_state" in login_resp.cookies

        # Cancelled by user
        cancel_resp = client.get(
            "/api/auth/google/callback",
            params={"error": "access_denied", "state": qs["state"][0]},
            follow_redirects=False,
        )
        assert cancel_resp.status_code == 302
        assert "google_error=cancelled" in cancel_resp.headers["location"]

        # Mismatched state rejected
        bad_state = client.get(
            "/api/auth/google/callback",
            params={"code": "abc", "state": "wrong-state"},
            follow_redirects=False,
        )
        assert bad_state.status_code == 302
        assert "google_error=invalid_state" in bad_state.headers["location"]


def test_google_new_customer_and_returning_customer_and_complete_profile(
    client: TestClient, db_session: Session
) -> None:
    p1, p2, p3, p4 = _enable_google()
    fake_claims = {
        "sub": "google-sub-new-123",
        "email": "newgoogle@example.com",
        "email_verified": True,
        "name": "Priya Rao",
    }
    with (
        p1,
        p2,
        p3,
        p4,
        patch("app.api.routes.google_auth._exchange_code_with_google", return_value={"id_token": "tok"}),
        patch("app.api.routes.google_auth._verify_google_id_token", return_value=fake_claims),
    ):
        # 1. New customer signup
        start = client.get("/api/auth/google/login?next=/shop", follow_redirects=False)
        state = _extract_state(start.headers["location"])
        cb = client.get(
            "/api/auth/google/callback",
            params={"code": "ok-code", "state": state},
            follow_redirects=False,
        )
        assert cb.status_code == 302
        cb_loc = cb.headers["location"]
        assert "/auth/google/complete#ticket=" in cb_loc
        # Ensure no JWT ever placed in URL (JWTs have 2 dots like eyJ...)
        ticket = _extract_fragment_param(cb_loc, "ticket")
        assert ticket.count(".") == 0

        # Replay of same state fails
        replay_state = client.get(
            "/api/auth/google/callback",
            params={"code": "ok-code", "state": state},
            follow_redirects=False,
        )
        assert "google_error=invalid_state" in replay_state.headers["location"]

        # Exchange opaque ticket for normal JWT
        ex = client.post("/api/auth/google/exchange", json={"ticket": ticket})
        assert ex.status_code == 200
        ex_body = ex.json()
        assert ex_body["access_token"]
        assert ex_body["user"]["role"] == "customer"
        assert ex_body["needs_profile_completion"] is True

        # Replay of same ticket fails
        assert client.post("/api/auth/google/exchange", json={"ticket": ticket}).status_code == 400

        # Complete profile with phone number
        cp = client.post(
            "/api/auth/google/complete-profile",
            json={"phone": "9876543210"},
            headers={"Authorization": f"Bearer {ex_body['access_token']}"},
        )
        assert cp.status_code == 200
        assert cp.json()["phone"] == "9876543210"

        # Google-only account cannot log in with password
        pw_login = client.post(
            "/api/auth/login",
            json={"email": "newgoogle@example.com", "password": "anything"},
        )
        assert pw_login.status_code == 401

        # 2. Returning Google user (identified by `sub`) logs in cleanly with no duplicate
        start2 = client.get("/api/auth/google/login?next=/shop/orders", follow_redirects=False)
        state2 = _extract_state(start2.headers["location"])
        cb2 = client.get(
            "/api/auth/google/callback",
            params={"code": "ok-code-2", "state": state2},
            follow_redirects=False,
        )
        ticket2 = _extract_fragment_param(cb2.headers["location"], "ticket")
        ex2 = client.post("/api/auth/google/exchange", json={"ticket": ticket2})
        assert ex2.status_code == 200
        assert ex2.json()["needs_profile_completion"] is False
        assert ex2.json()["next_path"] == "/shop/orders"

        count = db_session.scalar(
            select(func.count(User.id)).where(User.google_sub == "google-sub-new-123")
        )
        assert count == 1


def test_google_unverified_email_rejected(client: TestClient) -> None:
    p1, p2, p3, p4 = _enable_google()
    fake_claims = {
        "sub": "google-sub-unv",
        "email": "unverified@example.com",
        "email_verified": False,
        "name": "Unverified",
    }
    with (
        p1,
        p2,
        p3,
        p4,
        patch("app.api.routes.google_auth._exchange_code_with_google", return_value={"id_token": "tok"}),
        patch("app.api.routes.google_auth._verify_google_id_token", return_value=fake_claims),
    ):
        start = client.get("/api/auth/google/login", follow_redirects=False)
        state = _extract_state(start.headers["location"])
        cb = client.get(
            "/api/auth/google/callback",
            params={"code": "code", "state": state},
            follow_redirects=False,
        )
        assert "google_error=email_not_verified" in cb.headers["location"]


def test_google_existing_password_email_requires_password_to_link(
    client: TestClient, db_session: Session
) -> None:
    existing = User(
        full_name="Existing Customer",
        email="existing_pw@example.com",
        phone="9988776655",
        password_hash=hash_password("Secret123"),
        role=UserRole.CUSTOMER,
        is_active=True,
        auth_provider="password",
    )
    db_session.add(existing)
    db_session.flush()

    p1, p2, p3, p4 = _enable_google()
    fake_claims = {
        "sub": "google-sub-link-999",
        "email": "existing_pw@example.com",
        "email_verified": True,
        "name": "Existing Customer",
    }
    with (
        p1,
        p2,
        p3,
        p4,
        patch("app.api.routes.google_auth._exchange_code_with_google", return_value={"id_token": "tok"}),
        patch("app.api.routes.google_auth._verify_google_id_token", return_value=fake_claims),
    ):
        start = client.get("/api/auth/google/login", follow_redirects=False)
        state = _extract_state(start.headers["location"])
        cb = client.get(
            "/api/auth/google/callback",
            params={"code": "code", "state": state},
            follow_redirects=False,
        )
        assert "/auth/google/complete#link_ticket=" in cb.headers["location"]
        link_ticket = _extract_fragment_param(cb.headers["location"], "link_ticket")

        # Must NOT have linked automatically!
        db_session.refresh(existing)
        assert existing.google_sub is None

        # Info endpoint shows email preview
        info = client.get("/api/auth/google/link-info", params={"ticket": link_ticket})
        assert info.status_code == 200
        assert info.json()["email"] == "existing_pw@example.com"

        # Wrong password fails with 401 and does NOT link
        bad = client.post(
            "/api/auth/google/link",
            json={"ticket": link_ticket, "password": "WrongPassword1"},
        )
        assert bad.status_code == 401
        db_session.refresh(existing)
        assert existing.google_sub is None

        # Correct password links Google sub and returns normal JWT session
        ok = client.post(
            "/api/auth/google/link",
            json={"ticket": link_ticket, "password": "Secret123"},
        )
        assert ok.status_code == 200
        assert ok.json()["access_token"]
        db_session.refresh(existing)
        assert existing.google_sub == "google-sub-link-999"
        assert existing.auth_provider == "both"
        assert existing.email_verified is True

        # Ticket cannot be reused
        reuse = client.post(
            "/api/auth/google/link",
            json={"ticket": link_ticket, "password": "Secret123"},
        )
        assert reuse.status_code == 400


def test_google_refuses_manager_and_employee_emails(
    client: TestClient, db_session: Session
) -> None:
    for role, email, sub in (
        (UserRole.MANAGER, "google_mgr@example.com", "sub-mgr-1"),
        (UserRole.EMPLOYEE, "google_emp@example.com", "sub-emp-1"),
    ):
        db_session.add(
            User(
                full_name=f"Staff {role.value}",
                email=email,
                password_hash=hash_password("StaffPass1"),
                role=role,
                is_active=True,
            )
        )
        db_session.flush()

        p1, p2, p3, p4 = _enable_google()
        with (
            p1,
            p2,
            p3,
            p4,
            patch("app.api.routes.google_auth._exchange_code_with_google", return_value={"id_token": "tok"}),
            patch(
                "app.api.routes.google_auth._verify_google_id_token",
                return_value={"sub": sub, "email": email, "email_verified": True, "name": "Staff"},
            ),
        ):
            start = client.get("/api/auth/google/login", follow_redirects=False)
            state = _extract_state(start.headers["location"])
            cb = client.get(
                "/api/auth/google/callback",
                params={"code": "code", "state": state},
                follow_redirects=False,
            )
            assert cb.status_code == 302
            assert "google_error=staff_not_allowed" in cb.headers["location"]
