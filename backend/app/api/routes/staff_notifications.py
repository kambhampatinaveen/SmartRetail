"""Employee/staff in-app order notifications (/api/staff/notifications)."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_shop_id, require_roles
from app.db.session import get_db
from app.models.analytics import EmployeeNotification
from app.models.enums import UserRole
from app.models.user import User

router = APIRouter(prefix="/staff/notifications", tags=["staff-notifications"])


def _unread_count(db: Session, shop_id: int, user_id: int) -> int:
    return int(
        db.scalar(
            select(func.count(EmployeeNotification.id)).where(
                EmployeeNotification.shop_id == shop_id,
                EmployeeNotification.user_id == user_id,
                EmployeeNotification.is_read.is_(False),
            )
        )
        or 0
    )


@router.get("")
def list_staff_notifications(
    limit: int = Query(default=20, ge=1, le=50),
    staff: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict:
    rows = db.scalars(
        select(EmployeeNotification)
        .where(
            EmployeeNotification.shop_id == shop_id,
            EmployeeNotification.user_id == staff.id,
        )
        .order_by(EmployeeNotification.created_at.desc(), EmployeeNotification.id.desc())
        .limit(limit)
    ).all()
    return {
        "unread_count": _unread_count(db, shop_id, staff.id),
        "items": [
            {
                "id": n.id,
                "order_id": n.order_id,
                "title": n.title,
                "message": n.message,
                "is_read": n.is_read,
                "created_at": n.created_at.isoformat(),
            }
            for n in rows
        ],
    }


@router.post("/{notification_id}/read")
def mark_staff_notification_read(
    notification_id: int,
    staff: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict:
    n = db.scalar(
        select(EmployeeNotification).where(
            EmployeeNotification.id == notification_id,
            EmployeeNotification.shop_id == shop_id,
            EmployeeNotification.user_id == staff.id,
        )
    )
    if n is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found.")
    if not n.is_read:
        n.is_read = True
        n.read_at = datetime.now(timezone.utc)
        db.commit()
    return {"id": n.id, "is_read": True, "unread_count": _unread_count(db, shop_id, staff.id)}


@router.post("/mark-all-read")
def mark_all_staff_notifications_read(
    staff: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict:
    now = datetime.now(timezone.utc)
    rows = db.scalars(
        select(EmployeeNotification).where(
            EmployeeNotification.shop_id == shop_id,
            EmployeeNotification.user_id == staff.id,
            EmployeeNotification.is_read.is_(False),
        )
    ).all()
    for n in rows:
        n.is_read = True
        n.read_at = now
    db.commit()
    return {"updated": len(rows), "unread_count": 0}
