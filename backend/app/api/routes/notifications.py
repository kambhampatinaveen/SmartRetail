import math
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_current_shop_id, require_roles
from app.db.session import get_db
from app.models.analytics import Alert
from app.models.enums import AlertType, UserRole
from app.models.user import User
from app.schemas.notifications import (
    MarkReadResponse,
    NotificationListResponse,
    NotificationResponse,
    UnreadCountResponse,
)

router = APIRouter(prefix="/manager/notifications", tags=["manager-notifications"])


def _unread_count(db: Session, shop_id: int) -> int:
    return int(
        db.scalar(
            select(func.count(Alert.id)).where(
                Alert.shop_id == shop_id,
                Alert.is_read.is_(False),
            )
        )
        or 0
    )


def _to_response(alert: Alert) -> NotificationResponse:
    return NotificationResponse(
        id=alert.id,
        alert_type=alert.alert_type,
        severity=alert.severity,
        title=alert.title,
        message=alert.message,
        product_id=alert.product_id,
        product_name=alert.product.name if alert.product else None,
        is_read=alert.is_read,
        is_resolved=alert.is_resolved,
        resolved_at=alert.resolved_at,
        created_at=alert.created_at,
    )


@router.get("/unread-count", response_model=UnreadCountResponse)
def get_unread_count(
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> UnreadCountResponse:
    """Return unread notification count for the manager bell badge."""
    return UnreadCountResponse(unread_count=_unread_count(db, shop_id))


@router.get("", response_model=NotificationListResponse)
def list_notifications(
    filter_by: Literal[
        "all",
        "unread",
        "low_stock",
        "out_of_stock",
        "past_product",
        "weekly_report",
        "festival_alert",
        "stock_plan_due",
    ] = Query(default="all", alias="filter"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> NotificationListResponse:
    """List manager notifications newest first with category/unread filters."""
    filters = [Alert.shop_id == shop_id]
    if filter_by == "unread":
        filters.append(Alert.is_read.is_(False))
    elif filter_by == "low_stock":
        filters.append(Alert.alert_type == AlertType.LOW_STOCK)
    elif filter_by == "out_of_stock":
        filters.append(Alert.alert_type == AlertType.OUT_OF_STOCK)
    elif filter_by == "past_product":
        filters.append(Alert.alert_type == AlertType.PAST_PRODUCT)
    elif filter_by == "weekly_report":
        filters.append(Alert.alert_type == AlertType.WEEKLY_REPORT)
    elif filter_by == "festival_alert":
        filters.append(Alert.alert_type == AlertType.FESTIVAL_ALERT)
    elif filter_by == "stock_plan_due":
        filters.append(Alert.alert_type == AlertType.STOCK_PLAN_DUE)

    total = int(db.scalar(select(func.count(Alert.id)).where(*filters)) or 0)
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1

    alerts = db.scalars(
        select(Alert)
        .options(joinedload(Alert.product))
        .where(*filters)
        .order_by(Alert.created_at.desc(), Alert.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    return NotificationListResponse(
        items=[_to_response(a) for a in alerts],
        total=total,
        unread_count=_unread_count(db, shop_id),
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.post("/{notification_id}/mark-read", response_model=NotificationResponse)
def mark_notification_read(
    notification_id: int,
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> NotificationResponse:
    alert = db.scalar(
        select(Alert)
        .options(joinedload(Alert.product))
        .where(Alert.id == notification_id, Alert.shop_id == shop_id)
    )
    if alert is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification not found.",
        )
    if not alert.is_read:
        alert.is_read = True
        alert.read_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(alert)
    return _to_response(alert)


@router.post("/mark-all-read", response_model=MarkReadResponse)
def mark_all_notifications_read(
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> MarkReadResponse:
    now = datetime.now(timezone.utc)
    unread_alerts = db.scalars(
        select(Alert).where(Alert.shop_id == shop_id, Alert.is_read.is_(False))
    ).all()
    for alert in unread_alerts:
        alert.is_read = True
        alert.read_at = now
    db.commit()
    return MarkReadResponse(updated_count=len(unread_alerts), unread_count=0)
