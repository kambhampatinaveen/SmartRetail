"""Customer Account profile endpoints (GET/PUT /api/customer/profile).

Security:
- Customers ONLY (`require_roles(UserRole.CUSTOMER)`).
- Always reads/updates the authenticated user identified from the JWT token.
- Email is strictly read-only and ignored if sent in PUT payload.
- Validates Indian 10-digit mobile numbers and positive whole-number ages.
- Reuses the existing `addresses` table for the default delivery address.
"""

from __future__ import annotations

import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.deps import require_roles
from app.core.audit import log_audit
from app.db.session import get_db
from app.models.ecommerce import Address
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.shop import AddressResponse

router = APIRouter(prefix="/customer", tags=["customer-profile"])

_INDIAN_MOBILE_RE = re.compile(r"^[6-9]\d{9}$")
_PINCODE_RE = re.compile(r"^\d{6}$")
_ALLOWED_GENDERS = {"male", "female", "other", "prefer_not_to_say"}


def _normalize_indian_mobile(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    raw = value.strip()
    if not raw:
        return None
    digits = re.sub(r"\D", "", raw)
    # Allow optional +91 / 91 or leading 0 prefix when stripping formatting
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if not _INDIAN_MOBILE_RE.match(digits):
        raise ValueError("Enter a valid 10-digit Indian mobile number starting with 6, 7, 8, or 9.")
    return digits


class ProfileAddressPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    line1: str = Field(..., min_length=2, max_length=255)
    line2: Optional[str] = Field(default=None, max_length=255)
    city: str = Field(..., min_length=2, max_length=100)
    state: str = Field(..., min_length=2, max_length=100)
    pincode: str = Field(..., min_length=6, max_length=10)

    @field_validator("line1", "city", "state")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned

    @field_validator("pincode")
    @classmethod
    def _check_pincode(cls, value: str) -> str:
        cleaned = value.strip()
        if not _PINCODE_RE.match(cleaned):
            raise ValueError("Pincode must be exactly 6 digits.")
        return cleaned


class CustomerProfileResponse(BaseModel):
    id: int
    name: str
    email: EmailStr
    phone: Optional[str] = None
    age: Optional[int] = None
    gender: Optional[str] = None
    auth_provider: str = "password"
    default_address: Optional[AddressResponse] = None


class CustomerProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(..., min_length=2, max_length=150)
    phone: Optional[str] = Field(default=None, max_length=30)
    age: Optional[int] = Field(default=None)
    gender: Optional[str] = Field(default=None, max_length=32)
    address: Optional[ProfileAddressPayload] = None

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Name must be at least 2 characters.")
        return cleaned

    @field_validator("phone")
    @classmethod
    def _check_phone(cls, value: Optional[str]) -> Optional[str]:
        return _normalize_indian_mobile(value)

    @field_validator("age", mode="before")
    @classmethod
    def _check_age(cls, value):
        if value is None or value == "":
            return None
        if isinstance(value, bool):
            raise ValueError("Age must be a positive whole number.")
        if isinstance(value, float) and not value.is_integer():
            raise ValueError("Age must be a positive whole number.")
        try:
            age_int = int(value)
        except (TypeError, ValueError):
            raise ValueError("Age must be a positive whole number.")
        if age_int <= 0 or age_int > 120:
            raise ValueError("Age must be a positive whole number between 1 and 120.")
        return age_int

    @field_validator("gender")
    @classmethod
    def _check_gender(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip().lower().replace(" ", "_")
        if not cleaned:
            return None
        if cleaned not in _ALLOWED_GENDERS:
            raise ValueError("Invalid gender selection.")
        return cleaned


def _get_default_address(db: Session, user_id: int) -> Optional[Address]:
    return db.scalar(
        select(Address)
        .where(Address.user_id == user_id)
        .order_by(Address.is_default.desc(), Address.id.desc())
        .limit(1)
    )


def _build_response(db: Session, user: User) -> CustomerProfileResponse:
    default_addr = _get_default_address(db, user.id)
    return CustomerProfileResponse(
        id=user.id,
        name=user.full_name,
        email=user.email,
        phone=user.phone,
        age=user.age,
        gender=user.gender,
        auth_provider=getattr(user, "auth_provider", "password") or "password",
        default_address=AddressResponse.model_validate(default_addr) if default_addr else None,
    )


@router.get("/profile", response_model=CustomerProfileResponse)
def get_customer_profile(
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> CustomerProfileResponse:
    """Return the logged-in customer's own profile and default delivery address."""
    return _build_response(db, customer)


@router.put("/profile", response_model=CustomerProfileResponse)
def update_customer_profile(
    payload: CustomerProfileUpdateRequest,
    request: Request,
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> CustomerProfileResponse:
    """Update the logged-in customer's profile. Email is read-only and never changed."""
    customer.full_name = payload.name
    if payload.phone is not None:
        customer.phone = payload.phone
    customer.age = payload.age
    customer.gender = payload.gender

    if payload.address is not None:
        existing_default = _get_default_address(db, customer.id)
        addr_phone = customer.phone or (existing_default.phone if existing_default else "")
        if existing_default is not None:
            existing_default.name = payload.name
            if addr_phone:
                existing_default.phone = addr_phone
            existing_default.line1 = payload.address.line1
            existing_default.line2 = payload.address.line2.strip() if payload.address.line2 else None
            existing_default.city = payload.address.city
            existing_default.state = payload.address.state
            existing_default.pincode = payload.address.pincode
            existing_default.is_default = True
        else:
            if not addr_phone:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Please enter a 10-digit Indian mobile number to save your delivery address.",
                )
            db.execute(
                update(Address)
                .where(Address.user_id == customer.id)
                .values(is_default=False)
            )
            db.add(
                Address(
                    user_id=customer.id,
                    name=payload.name,
                    phone=addr_phone,
                    line1=payload.address.line1,
                    line2=payload.address.line2.strip() if payload.address.line2 else None,
                    city=payload.address.city,
                    state=payload.address.state,
                    pincode=payload.address.pincode,
                    is_default=True,
                )
            )

    log_audit(
        db,
        actor_id=customer.id,
        shop_id=None,
        action="customer.profile_updated",
        entity_type="user",
        entity_id=customer.id,
        new_values={
            "name": customer.full_name,
            "phone_set": bool(customer.phone),
            "age_set": customer.age is not None,
            "gender_set": bool(customer.gender),
            "address_updated": payload.address is not None,
        },
        request=request,
    )
    db.commit()
    db.refresh(customer)
    return _build_response(db, customer)
