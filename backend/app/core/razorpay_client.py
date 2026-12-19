"""Razorpay TEST-mode helper for order creation and HMAC-SHA256 verification."""

from __future__ import annotations

import hashlib
import hmac
from decimal import Decimal
from typing import Any

import httpx
from fastapi import HTTPException, status

from app.core.config import settings

RAZORPAY_API_BASE = "https://api.razorpay.com/v1"


def amount_to_paise(amount: Decimal) -> int:
    """Convert an INR Decimal amount to integer paise."""
    return int((amount * Decimal("100")).to_integral_value())


def verify_payment_signature(
    *,
    razorpay_order_id: str,
    razorpay_payment_id: str,
    razorpay_signature: str,
    secret: str | None = None,
) -> bool:
    """Verify Razorpay Checkout payment signature using HMAC-SHA256."""
    signing_secret = secret if secret is not None else settings.RAZORPAY_KEY_SECRET
    if not signing_secret:
        return False
    message = f"{razorpay_order_id}|{razorpay_payment_id}".encode("utf-8")
    expected = hmac.new(
        signing_secret.encode("utf-8"),
        message,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, razorpay_signature)


def verify_webhook_signature(
    *,
    raw_body: bytes,
    signature_header: str,
    secret: str | None = None,
) -> bool:
    """Verify Razorpay webhook X-Razorpay-Signature header using HMAC-SHA256."""
    signing_secret = secret if secret is not None else settings.RAZORPAY_WEBHOOK_SECRET
    if not signing_secret or not signature_header:
        return False
    expected = hmac.new(
        signing_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature_header)


def create_razorpay_order(
    *,
    receipt: str,
    amount_inr: Decimal,
    notes: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Create a Razorpay order in TEST mode via REST API."""
    if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Razorpay TEST mode keys are not configured. Set RAZORPAY_KEY_ID and "
                "RAZORPAY_KEY_SECRET in backend/.env."
            ),
        )

    payload: dict[str, Any] = {
        "amount": amount_to_paise(amount_inr),
        "currency": "INR",
        "receipt": receipt,
        "notes": notes or {},
    }
    try:
        response = httpx.post(
            f"{RAZORPAY_API_BASE}/orders",
            json=payload,
            auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET),
            timeout=15.0,
        )
        response.raise_for_status()
        return response.json()
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to create Razorpay order: {exc}",
        ) from exc
