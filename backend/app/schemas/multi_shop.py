from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.schemas.auth import validate_phone, validate_pincode


class ShopPublicSummary(BaseModel):
    """Public shop card shown on /shops."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str
    city: str
    state: str
    logo_url: Optional[str] = None
    description: Optional[str] = None


class ShopPublicDetail(ShopPublicSummary):
    """Full public storefront metadata for /shops/:slug."""

    phone: str
    email: Optional[str] = None
    address_line1: str
    address_line2: Optional[str] = None
    pincode: str
    opening_hours: Optional[str] = None
    show_popular_this_week: bool = True
    show_festival_picks: bool = True


class ShopListResponse(BaseModel):
    items: List[ShopPublicSummary]
    cities: List[str]
    total: int
    page: int
    page_size: int
    total_pages: int


class ShopProfileResponse(ShopPublicDetail):
    """Manager's editable shop profile."""

    gstin: Optional[str] = None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class ShopProfileUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    phone: Optional[str] = Field(default=None, min_length=10, max_length=30)
    email: Optional[EmailStr] = None
    address_line1: Optional[str] = Field(default=None, min_length=3, max_length=255)
    address_line2: Optional[str] = Field(default=None, max_length=255)
    city: Optional[str] = Field(default=None, min_length=2, max_length=100)
    state: Optional[str] = Field(default=None, min_length=2, max_length=100)
    pincode: Optional[str] = None
    gstin: Optional[str] = Field(default=None, max_length=32)
    description: Optional[str] = Field(default=None, max_length=2000)
    opening_hours: Optional[str] = Field(default=None, max_length=255)
    logo_url: Optional[str] = Field(default=None, max_length=500)
    show_popular_this_week: Optional[bool] = None
    show_festival_picks: Optional[bool] = None

    _check_phone = field_validator("phone")(
        lambda v: validate_phone(v) if isinstance(v, str) else v
    )
    _check_pincode = field_validator("pincode")(
        lambda v: validate_pincode(v) if isinstance(v, str) else v
    )
    _clean_email = field_validator("email", mode="before")(
        lambda v: None if isinstance(v, str) and not v.strip() else (v.strip().lower() if isinstance(v, str) else v)
    )
