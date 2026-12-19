from typing import Optional

from pydantic import BaseModel, EmailStr, Field, field_validator


def _strip_required(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Field cannot be blank")
    return cleaned


class EmployeeUpdateRequest(BaseModel):
    """Manager payload to update an employee account."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    email: Optional[EmailStr] = None
    phone: Optional[str] = Field(default=None, max_length=30)
    password: Optional[str] = Field(default=None, min_length=8, max_length=72)

    _strip_name = field_validator("name")(
        lambda v: _strip_required(v) if isinstance(v, str) else v
    )
    _lower_email = field_validator("email")(
        lambda v: v.strip().lower() if isinstance(v, str) else v
    )


class EmployeeStatusRequest(BaseModel):
    """Manager payload to activate or deactivate an employee account."""

    is_active: bool
