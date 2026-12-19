from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


def _strip_required(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Field cannot be blank")
    return cleaned


class SupplierCreate(BaseModel):
    """Payload to create a supplier."""

    name: str = Field(..., min_length=2, max_length=150)
    contact_name: Optional[str] = Field(default=None, max_length=150)
    email: Optional[EmailStr] = None
    phone: Optional[str] = Field(default=None, max_length=30)
    address: Optional[str] = Field(default=None, max_length=1000)
    products_supplied: Optional[str] = Field(default=None, max_length=2000)
    delivery_time_days: Optional[int] = Field(default=None, ge=0, le=365)
    is_active: bool = True

    _strip_name = field_validator("name")(_strip_required)
    _clean_email = field_validator("email", mode="before")(
        lambda v: None if isinstance(v, str) and not v.strip() else v
    )


class SupplierUpdate(BaseModel):
    """Payload to update a supplier."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    contact_name: Optional[str] = Field(default=None, max_length=150)
    email: Optional[EmailStr] = None
    phone: Optional[str] = Field(default=None, max_length=30)
    address: Optional[str] = Field(default=None, max_length=1000)
    products_supplied: Optional[str] = Field(default=None, max_length=2000)
    delivery_time_days: Optional[int] = Field(default=None, ge=0, le=365)
    is_active: Optional[bool] = None

    _strip_name = field_validator("name")(
        lambda v: _strip_required(v) if isinstance(v, str) else v
    )
    _clean_email = field_validator("email", mode="before")(
        lambda v: None if isinstance(v, str) and not v.strip() else v
    )


class SupplierResponse(BaseModel):
    """Supplier record returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    contact_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    products_supplied: Optional[str] = None
    delivery_time_days: Optional[int] = None
    is_active: bool
    created_at: datetime
    updated_at: datetime
