from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel

from app.models.enums import AlertSeverity, AlertType


class NotificationResponse(BaseModel):
    """Manager notification backed by the alerts table."""

    id: int
    alert_type: AlertType
    severity: AlertSeverity
    title: str
    message: str
    product_id: Optional[int] = None
    product_name: Optional[str] = None
    is_read: bool
    is_resolved: bool
    resolved_at: Optional[datetime] = None
    created_at: datetime


class NotificationListResponse(BaseModel):
    """Paginated notification feed with unread count."""

    items: List[NotificationResponse]
    total: int
    unread_count: int
    page: int
    page_size: int
    total_pages: int


class UnreadCountResponse(BaseModel):
    """Unread notifications badge count."""

    unread_count: int


class MarkReadResponse(BaseModel):
    """Confirmation after marking one or all notifications read."""

    updated_count: int
    unread_count: int
