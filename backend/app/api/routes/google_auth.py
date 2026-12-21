"""Customer-only Google OAuth 2.0 Authorization Code flow.

Endpoints (mounted under /api/auth/google):
- GET  /api/auth/google/config          -> Public {enabled} check (no secrets)
- GET  /api/auth/google/login           -> Redirects to Google with random CSRF state
- GET  /api/auth/google/callback        -> Verifies state, exchanges code, verifies ID token
- POST /api/auth/google/exchange        -> Exchanges single-use 60s ticket for JWT TokenResponse
- GET  /api/auth/google/link-info       -> Safe email preview for pending password-link ticket
- POST /api/auth/google/link            -> Verifies existing password once, links Google sub, returns JWT
- POST /api/auth/google/complete-profile -> Authenticated customer saves required phone number

Security guarantees:
- Customers ONLY. Any manager or employee email/account is strictly refused.
- Never puts a JWT or long-lived token in redirect URLs (uses hashed, single-use opaque tickets).
- Never auto-links a Google account to an existing password-based account.
- Never exposes GOOGLE_CLIENT_SECRET to the frontend.
- Verifies Google ID token signature, issuer, audience, expiry, and `email_verified == True`.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import quote, urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.api.deps import require_roles
from app.core.audit import log_audit
from app.core.config import settings
from app.core.security import create_access_token, verify_password
from app.db.session import get_db
from app.models.enums import UserRole
from app.models.user import OAuthPendingFlow, User
from app.schemas.auth import (
    CompleteProfileRequest,
    GoogleExchangeRequest,
    GoogleLinkInfoResponse,
    GoogleLinkRequest,
    GoogleSessionResponse,
    UserMeResponse,
    UserPublic,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth/google", tags=["auth-google"])

_GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
_STATE_COOKIE_NAME = "sr_google_oauth_state"
_STATE_TTL = timedelta(minutes=10)
_SESSION_TICKET_TTL = timedelta(seconds=60)
_LINK_TICKET_TTL = timedelta(minutes=10)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _safe_next_path(next_path: Optional[str]) -> str:
    if next_path and next_path.startswith("/") and not next_path.startswith("//"):
        return next_path
    return "/shop"


def _frontend_base() -> str:
    return (settings.FRONTEND_URL or "http://localhost:5173").rstrip("/")


def _is_google_configured() -> bool:
    return bool(
        (settings.GOOGLE_CLIENT_ID or "").strip()
        and (settings.GOOGLE_CLIENT_SECRET or "").strip()
    )


def _clear_state_cookie(response: RedirectResponse) -> RedirectResponse:
    response.delete_cookie(key=_STATE_COOKIE_NAME, path="/api/auth/google")
    return response


def _redirect_error(code: str) -> RedirectResponse:
    resp = RedirectResponse(
        url=f"{_frontend_base()}/login?google_error={quote(code)}",
        status_code=status.HTTP_302_FOUND,
    )
    return _clear_state_cookie(resp)


def _create_pending_flow(
    db: Session,
    *,
    kind: str,
    ttl: timedelta,
    user_id: Optional[int] = None,
    email: Optional[str] = None,
    full_name: Optional[str] = None,
    google_sub: Optional[str] = None,
    next_path: Optional[str] = None,
) -> str:
    raw = secrets.token_urlsafe(32)
    flow = OAuthPendingFlow(
        kind=kind,
        token_hash=_hash_token(raw),
        user_id=user_id,
        email=email,
        full_name=full_name,
        google_sub=google_sub,
        next_path=_safe_next_path(next_path),
        expires_at=_now_utc() + ttl,
        used_at=None,
    )
    db.add(flow)
    db.flush()
    return raw


def _get_valid_flow(db: Session, *, raw_token: str, kind: str) -> Optional[OAuthPendingFlow]:
    now = _now_utc()
    flow = db.scalar(
        select(OAuthPendingFlow).where(
            OAuthPendingFlow.token_hash == _hash_token(raw_token),
            OAuthPendingFlow.kind == kind,
            OAuthPendingFlow.used_at.is_(None),
        )
    )
    if flow is None:
        return None
    expires = flow.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires < now:
        return None
    return flow


def _exchange_code_with_google(code: str) -> dict:
    """Exchange authorization code for Google tokens (server-to-server)."""
    with httpx.Client(timeout=10.0) as client:
        resp = client.post(
            _GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.GOOGLE_CLIENT_ID.strip(),  # type: ignore[union-attr]
                "client_secret": settings.GOOGLE_CLIENT_SECRET.strip(),  # type: ignore[union-attr]
                "redirect_uri": settings.GOOGLE_REDIRECT_URI.strip(),
                "grant_type": "authorization_code",
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        resp.raise_for_status()
        return resp.json()


def _verify_google_id_token(raw_id_token: str) -> dict:
    """Verify signature, issuer, audience, and expiry of Google's ID token."""
    return google_id_token.verify_oauth2_token(
        raw_id_token,
        google_requests.Request(),
        settings.GOOGLE_CLIENT_ID.strip(),  # type: ignore[union-attr]
    )


def _issue_session_response(user: User, next_path: Optional[str]) -> GoogleSessionResponse:
    token = create_access_token(user_id=user.id, role=user.role.value)
    return GoogleSessionResponse(
        access_token=token,
        token_type="bearer",
        user=UserPublic.from_user(user),
        needs_profile_completion=not bool(user.phone and user.phone.strip()),
        next_path=_safe_next_path(next_path),
    )


@router.get("/config")
def google_oauth_config() -> dict[str, bool]:
    """Safe public check indicating whether Google OAuth is configured on the server."""
    return {"enabled": _is_google_configured()}


@router.get("/login")
def google_login(
    next_path: Optional[str] = Query(default="/shop", alias="next"),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    """Redirect the customer browser to Google's OAuth 2.0 consent screen."""
    if not _is_google_configured():
        return _redirect_error("not_configured")

    state = _create_pending_flow(
        db,
        kind="state",
        ttl=_STATE_TTL,
        next_path=_safe_next_path(next_path),
    )
    db.commit()

    params = urlencode(
        {
            "client_id": settings.GOOGLE_CLIENT_ID.strip(),  # type: ignore[union-attr]
            "redirect_uri": settings.GOOGLE_REDIRECT_URI.strip(),
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "prompt": "select_account",
        }
    )
    resp = RedirectResponse(url=f"{_GOOGLE_AUTH_URL}?{params}", status_code=status.HTTP_302_FOUND)
    resp.set_cookie(
        key=_STATE_COOKIE_NAME,
        value=state,
        httponly=True,
        samesite="lax",
        secure=settings.GOOGLE_REDIRECT_URI.lower().startswith("https://"),
        max_age=int(_STATE_TTL.total_seconds()),
        path="/api/auth/google",
    )
    return resp


@router.get("/callback")
def google_callback(
    request: Request,
    code: Optional[str] = Query(default=None),
    state: Optional[str] = Query(default=None),
    error: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    """Handle Google's redirect back with authorization code and CSRF state."""
    if error:
        logger.info("[google_oauth] Returned error from Google: %s", error)
        return _redirect_error("cancelled" if error == "access_denied" else "oauth_failed")

    if not _is_google_configured():
        return _redirect_error("not_configured")

    if not state or not code:
        return _redirect_error("invalid_state")

    # Verify CSRF state against BOTH HttpOnly cookie AND single-use DB record
    cookie_state = request.cookies.get(_STATE_COOKIE_NAME)
    if not cookie_state or not secrets.compare_digest(cookie_state, state):
        return _redirect_error("invalid_state")

    state_flow = _get_valid_flow(db, raw_token=state, kind="state")
    if state_flow is None:
        return _redirect_error("invalid_state")

    state_flow.used_at = _now_utc()
    next_path = _safe_next_path(state_flow.next_path)
    db.commit()

    # Exchange authorization code and verify ID token cryptographically
    try:
        token_data = _exchange_code_with_google(code)
        raw_id_token = token_data.get("id_token")
        if not raw_id_token:
            return _redirect_error("oauth_failed")
        claims = _verify_google_id_token(raw_id_token)
    except Exception as exc:
        logger.warning("[google_oauth] Code exchange / ID token verification failed: %s", type(exc).__name__)
        return _redirect_error("oauth_failed")

    sub = str(claims.get("sub") or "").strip()
    email = str(claims.get("email") or "").strip().lower()
    email_verified = bool(claims.get("email_verified"))
    full_name = str(claims.get("name") or "").strip() or email.split("@")[0][:150]

    if not sub or not email:
        return _redirect_error("oauth_failed")
    if not email_verified:
        return _redirect_error("email_not_verified")

    # 1. Returning Google user (identified strictly by immutable Google `sub`)
    user_by_sub = db.scalar(
        select(User).options(joinedload(User.shop)).where(User.google_sub == sub)
    )
    if user_by_sub is not None:
        if user_by_sub.role != UserRole.CUSTOMER:
            return _redirect_error("staff_not_allowed")
        if not user_by_sub.is_active:
            return _redirect_error("account_disabled")

        user_by_sub.email_verified = True
        ticket = _create_pending_flow(
            db,
            kind="session_ticket",
            ttl=_SESSION_TICKET_TTL,
            user_id=user_by_sub.id,
            next_path=next_path,
        )
        log_audit(
            db,
            actor_id=user_by_sub.id,
            shop_id=None,
            action="auth.google_login",
            entity_type="user",
            entity_id=user_by_sub.id,
            new_values={"provider": "google"},
            request=request,
        )
        db.commit()
        resp = RedirectResponse(
            url=f"{_frontend_base()}/auth/google/complete#ticket={quote(ticket)}",
            status_code=status.HTTP_302_FOUND,
        )
        return _clear_state_cookie(resp)

    # 2. Check existing account by email
    user_by_email = db.scalar(
        select(User).options(joinedload(User.shop)).where(func.lower(User.email) == email)
    )
    if user_by_email is not None:
        # Manager or employee email: strictly refuse Google login
        if user_by_email.role != UserRole.CUSTOMER:
            return _redirect_error("staff_not_allowed")
        if not user_by_email.is_active:
            return _redirect_error("account_disabled")
        if user_by_email.google_sub and user_by_email.google_sub != sub:
            return _redirect_error("google_account_mismatch")

        # Existing password-registered customer: NEVER auto-link! Ask for password once.
        link_ticket = _create_pending_flow(
            db,
            kind="link_ticket",
            ttl=_LINK_TICKET_TTL,
            user_id=user_by_email.id,
            email=user_by_email.email,
            full_name=user_by_email.full_name,
            google_sub=sub,
            next_path=next_path,
        )
        db.commit()
        resp = RedirectResponse(
            url=f"{_frontend_base()}/auth/google/complete#link_ticket={quote(link_ticket)}",
            status_code=status.HTTP_302_FOUND,
        )
        return _clear_state_cookie(resp)

    # 3. Brand-new email: create customer account (phone collected in short follow-up step)
    new_user = User(
        full_name=full_name[:150],
        email=email,
        phone=None,
        password_hash=None,
        google_sub=sub,
        auth_provider="google",
        email_verified=True,
        role=UserRole.CUSTOMER,
        shop_id=None,
        must_change_password=False,
        is_active=True,
    )
    db.add(new_user)
    db.flush()

    ticket = _create_pending_flow(
        db,
        kind="session_ticket",
        ttl=_SESSION_TICKET_TTL,
        user_id=new_user.id,
        next_path=next_path,
    )
    log_audit(
        db,
        actor_id=new_user.id,
        shop_id=None,
        action="auth.google_register_customer",
        entity_type="user",
        entity_id=new_user.id,
        new_values={"email": new_user.email, "role": "customer", "provider": "google"},
        request=request,
    )
    db.commit()

    resp = RedirectResponse(
        url=f"{_frontend_base()}/auth/google/complete#ticket={quote(ticket)}",
        status_code=status.HTTP_302_FOUND,
    )
    return _clear_state_cookie(resp)


@router.post("/exchange", response_model=GoogleSessionResponse)
def exchange_google_ticket(
    payload: GoogleExchangeRequest,
    db: Session = Depends(get_db),
) -> GoogleSessionResponse:
    """Exchange a single-use 60-second opaque ticket for a normal customer JWT."""
    flow = _get_valid_flow(db, raw_token=payload.ticket, kind="session_ticket")
    if flow is None or flow.user_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Sign-in session expired or already used. Please try again.",
        )

    user = db.scalar(
        select(User).options(joinedload(User.shop)).where(User.id == flow.user_id)
    )
    if user is None or user.role != UserRole.CUSTOMER or not user.is_active:
        flow.used_at = _now_utc()
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Google sign-in is only available for active customer accounts.",
        )

    flow.used_at = _now_utc()
    db.commit()
    return _issue_session_response(user, flow.next_path)


@router.get("/link-info", response_model=GoogleLinkInfoResponse)
def get_google_link_info(
    ticket: str = Query(..., min_length=16, max_length=256),
    db: Session = Depends(get_db),
) -> GoogleLinkInfoResponse:
    """Return safe email/name preview for an existing account waiting to be linked."""
    flow = _get_valid_flow(db, raw_token=ticket, kind="link_ticket")
    if flow is None or not flow.email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This link request has expired. Please continue with Google again.",
        )
    return GoogleLinkInfoResponse(email=flow.email, full_name=flow.full_name or "")


@router.post("/link", response_model=GoogleSessionResponse)
def link_google_account(
    payload: GoogleLinkRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> GoogleSessionResponse:
    """Verify existing password once, link Google `sub` to the customer account, and sign in."""
    flow = _get_valid_flow(db, raw_token=payload.ticket, kind="link_ticket")
    if flow is None or flow.user_id is None or not flow.google_sub:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This link request has expired. Please continue with Google again.",
        )

    user = db.scalar(
        select(User).options(joinedload(User.shop)).where(User.id == flow.user_id)
    )
    if user is None or user.role != UserRole.CUSTOMER:
        flow.used_at = _now_utc()
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Google sign-in is only available for customer accounts.",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated.",
        )
    if user.google_sub and user.google_sub != flow.google_sub:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This account is already linked to a different Google account.",
        )

    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect password. Enter your existing account password to link Google.",
        )

    user.google_sub = flow.google_sub
    user.auth_provider = "both"
    user.email_verified = True
    flow.used_at = _now_utc()

    log_audit(
        db,
        actor_id=user.id,
        shop_id=None,
        action="auth.google_link",
        entity_type="user",
        entity_id=user.id,
        new_values={"email": user.email, "provider": "both"},
        request=request,
    )
    db.commit()
    return _issue_session_response(user, flow.next_path)


@router.post("/complete-profile", response_model=UserMeResponse)
def complete_customer_profile(
    payload: CompleteProfileRequest,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> UserMeResponse:
    """Save required phone number (and optional name update) after Google sign-up."""
    if payload.full_name:
        current_user.full_name = payload.full_name
    current_user.phone = payload.phone
    log_audit(
        db,
        actor_id=current_user.id,
        shop_id=None,
        action="auth.complete_profile",
        entity_type="user",
        entity_id=current_user.id,
        new_values={"phone_set": True},
        request=request,
    )
    db.commit()
    db.refresh(current_user)
    return UserMeResponse.from_user(current_user)
