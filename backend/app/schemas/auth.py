import re
from typing import Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.models.enums import UserRole
from app.models.user import User

_PHONE_RE = re.compile(r"^\+?[\d\s\-()]{10,20}$")
_PINCODE_RE = re.compile(r"^\d{6}$")


def validate_email_normalized(value: str) -> str:
    return value.strip().lower()


def validate_phone(value: str) -> str:
    cleaned = value.strip()
    digits = re.sub(r"\D", "", cleaned)
    if not _PHONE_RE.match(cleaned) or len(digits) < 10 or len(digits) > 15:
        raise ValueError("Enter a valid phone number (10 to 15 digits).")
    return cleaned


def validate_strong_password(value: str) -> str:
    if len(value) < 8:
        raise ValueError("Password must be at least 8 characters.")
    if len(value) > 72:
        raise ValueError("Password must be at most 72 characters.")
    if not re.search(r"[A-Za-z]", value) or not re.search(r"\d", value):
        raise ValueError("Password must contain at least one letter and one number.")
    return value


def validate_pincode(value: str) -> str:
    cleaned = value.strip()
    if not _PINCODE_RE.match(cleaned):
        raise ValueError("Pincode must be exactly 6 digits.")
    return cleaned


def _strip_required(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Field cannot be blank.")
    return cleaned


class ShopBrief(BaseModel):
    """Minimal shop summary attached to staff user responses."""

    id: int
    name: str
    slug: str


class CustomerRegisterRequest(BaseModel):
    """Public customer registration. Role is always forced to 'customer'."""

    model_config = ConfigDict(extra="ignore")

    full_name: str = Field(..., min_length=2, max_length=150)
    email: EmailStr
    phone: str = Field(..., min_length=10, max_length=30)
    password: str = Field(..., min_length=8, max_length=72)
    confirm_password: str = Field(..., min_length=8, max_length=72)

    _clean_name = field_validator("full_name")(_strip_required)
    _clean_email = field_validator("email", mode="before")(
        lambda v: v.strip() if isinstance(v, str) else v
    )
    _lower_email = field_validator("email")(validate_email_normalized)
    _check_phone = field_validator("phone")(validate_phone)
    _check_password = field_validator("password")(validate_strong_password)

    @model_validator(mode="after")
    def passwords_match(self) -> "CustomerRegisterRequest":
        if self.password != self.confirm_password:
            raise ValueError("Passwords do not match.")
        return self


class LoginRequest(BaseModel):
    """Unified login payload for all roles."""

    email: EmailStr
    password: str = Field(..., min_length=1, max_length=72)

    _clean_email = field_validator("email", mode="before")(
        lambda v: v.strip() if isinstance(v, str) else v
    )
    _lower_email = field_validator("email")(validate_email_normalized)


class ChangePasswordRequest(BaseModel):
    """Change password payload (also clears must_change_password)."""

    current_password: str = Field(..., min_length=1, max_length=72)
    new_password: str = Field(..., min_length=8, max_length=72)
    confirm_password: str = Field(..., min_length=8, max_length=72)

    _check_password = field_validator("new_password")(validate_strong_password)

    @model_validator(mode="after")
    def passwords_match(self) -> "ChangePasswordRequest":
        if self.new_password != self.confirm_password:
            raise ValueError("New passwords do not match.")
        if self.new_password == self.current_password:
            raise ValueError("New password must be different from your current password.")
        return self


class CreateEmployeeRequest(BaseModel):
    """Manager-only payload for creating an employee inside their own shop."""

    model_config = ConfigDict(extra="ignore")

    full_name: str = Field(..., min_length=2, max_length=150)
    email: EmailStr
    phone: str = Field(..., min_length=10, max_length=30)
    password: str = Field(..., min_length=8, max_length=72)

    _clean_name = field_validator("full_name")(_strip_required)
    _clean_email = field_validator("email", mode="before")(
        lambda v: v.strip() if isinstance(v, str) else v
    )
    _lower_email = field_validator("email")(validate_email_normalized)
    _check_phone = field_validator("phone")(validate_phone)
    _check_password = field_validator("password")(validate_strong_password)


class ResetEmployeePasswordRequest(BaseModel):
    """Manager-only payload to reset an employee's temporary password."""

    temporary_password: str = Field(..., min_length=8, max_length=72)
    _check_password = field_validator("temporary_password")(validate_strong_password)


class UserPublic(BaseModel):
    """Safe user representation that never includes password_hash."""

    id: int
    name: str
    email: EmailStr
    role: UserRole
    must_change_password: bool = False
    shop_id: Optional[int] = None
    shop_name: Optional[str] = None
    shop_slug: Optional[str] = None

    @classmethod
    def from_user(cls, user: User) -> "UserPublic":
        shop = user.shop if getattr(user, "shop", None) is not None else None
        return cls(
            id=user.id,
            name=user.full_name,
            email=user.email,
            role=user.role,
            must_change_password=user.must_change_password,
            shop_id=user.shop_id,
            shop_name=shop.name if shop else None,
            shop_slug=shop.slug if shop else None,
        )


class UserMeResponse(UserPublic):
    """Extended profile returned by GET /api/auth/me and employee endpoints."""

    phone: Optional[str] = None
    is_active: bool
    auth_provider: str = "password"
    email_verified: bool = False
    shop: Optional[ShopBrief] = None
    invite_email_status: Optional[str] = None
    invite_email_message: Optional[str] = None

    @classmethod
    def from_user(cls, user: User) -> "UserMeResponse":
        shop = user.shop if getattr(user, "shop", None) is not None else None
        return cls(
            id=user.id,
            name=user.full_name,
            email=user.email,
            role=user.role,
            must_change_password=user.must_change_password,
            shop_id=user.shop_id,
            shop_name=shop.name if shop else None,
            shop_slug=shop.slug if shop else None,
            phone=user.phone,
            is_active=user.is_active,
            auth_provider=getattr(user, "auth_provider", "password") or "password",
            email_verified=bool(getattr(user, "email_verified", False)),
            shop=ShopBrief(id=shop.id, name=shop.name, slug=shop.slug) if shop else None,
        )


class ResendInviteResponse(UserMeResponse):
    """One-time response after resending an employee invite with a new temp password."""

    temporary_password: str


class TokenResponse(BaseModel):
    """Response payload for login and registration endpoints."""

    access_token: str
    token_type: str = "bearer"
    user: UserPublic


class GoogleExchangeRequest(BaseModel):
    ticket: str = Field(..., min_length=16, max_length=256)


class GoogleLinkRequest(BaseModel):
    ticket: str = Field(..., min_length=16, max_length=256)
    password: str = Field(..., min_length=1, max_length=72)


class GoogleSessionResponse(TokenResponse):
    needs_profile_completion: bool = False
    next_path: str = "/shop"


class GoogleLinkInfoResponse(BaseModel):
    email: EmailStr
    full_name: str


class CompleteProfileRequest(BaseModel):
    """Short step shown after Google sign-up when phone is missing."""

    full_name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    phone: str = Field(..., min_length=10, max_length=30)

    _check_phone = field_validator("phone")(validate_phone)
    _clean_name = field_validator("full_name")(
        lambda v: _strip_required(v) if isinstance(v, str) else v
    )
