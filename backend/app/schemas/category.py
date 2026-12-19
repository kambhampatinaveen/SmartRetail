from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _clean_text(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Field cannot be blank")
    return cleaned


class CategoryCreate(BaseModel):
    """Payload to create a product category."""

    name: str = Field(..., min_length=2, max_length=100)
    description: Optional[str] = Field(default=None, max_length=1000)
    parent_id: Optional[int] = None
    is_active: bool = True

    _strip_name = field_validator("name")(_clean_text)


class CategoryUpdate(BaseModel):
    """Payload to update an existing product category."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    description: Optional[str] = Field(default=None, max_length=1000)
    parent_id: Optional[int] = None
    is_active: Optional[bool] = None

    _strip_name = field_validator("name")(
        lambda v: _clean_text(v) if isinstance(v, str) else v
    )


class CategoryResponse(BaseModel):
    """Category representation returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str
    description: Optional[str] = None
    parent_id: Optional[int] = None
    is_active: bool
    product_count: int = 0
    created_at: datetime
    updated_at: datetime
