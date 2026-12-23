"""Manager-only Festival Calendar & AI Festival Stock Alert routes.

Mounted under /api/manager/festival-alerts.
Reuses the existing `festivals` and `product_festival_tags` tables and
`festival_stock_alert_service` (no duplicate tables or hardcoded dates).
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_shop_id, require_roles
from app.db.session import get_db
from app.models.analytics import Festival, ProductFestivalTag
from app.models.enums import FestivalTagSource, UserRole
from app.models.user import User
from app.services.festival_stock_alert_service import (
    ALERT_WINDOW_DAYS,
    analyze_festival_stock,
    clear_festival_alert_cache,
    get_active_festival_alerts,
    serialize_festival_with_tags,
    serialize_festivals_bulk,
)
from app.services.sales_query import today_in_store_tz

router = APIRouter(prefix="/manager/festival-alerts", tags=["manager-festival-alerts"])


class FestivalCalendarCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=150)
    festival_date: date
    last_year_date: Optional[date] = None
    is_active: bool = True
    notes: Optional[str] = Field(default=None, max_length=500)
    product_ids: list[int] = Field(default_factory=list)
    category_ids: list[int] = Field(default_factory=list)


class FestivalCalendarUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    festival_date: Optional[date] = None
    last_year_date: Optional[date] = None
    is_active: Optional[bool] = None
    notes: Optional[str] = Field(default=None, max_length=500)
    product_ids: Optional[list[int]] = None
    category_ids: Optional[list[int]] = None


def _sync_festival_tags(
    db: Session,
    shop_id: int,
    festival: Festival,
    product_ids: Optional[list[int]],
    category_ids: Optional[list[int]],
) -> None:
    if product_ids is None and category_ids is None:
        return
    # Replace manager tags attached to this festival_id
    db.execute(
        delete(ProductFestivalTag).where(
            ProductFestivalTag.shop_id == shop_id,
            ProductFestivalTag.festival_id == festival.id,
        )
    )
    for pid in set(product_ids or []):
        db.add(
            ProductFestivalTag(
                shop_id=shop_id,
                product_id=pid,
                festival_id=festival.id,
                festival_name=festival.name,
                source=FestivalTagSource.MANAGER,
            )
        )
    for cid in set(category_ids or []):
        db.add(
            ProductFestivalTag(
                shop_id=shop_id,
                category_id=cid,
                festival_id=festival.id,
                festival_name=festival.name,
                source=FestivalTagSource.MANAGER,
            )
        )


@router.get("/active")
def get_active_alerts(
    within_days: int = Query(default=ALERT_WINDOW_DAYS, ge=0, le=60),
    include_demo: bool = Query(default=False),
    refresh: bool = Query(default=False),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Return cached daily festival alerts (pass ?refresh=true to force recalculation)."""
    return get_active_festival_alerts(
        db,
        shop_id,
        today=today_in_store_tz(),
        within_days=within_days,
        include_demo=include_demo,
        force_refresh=refresh,
    )


@router.get("/festivals")
def list_calendar_festivals(
    include_past: bool = Query(default=False),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    today = today_in_store_tz()
    filters = [Festival.shop_id == shop_id]
    if not include_past:
        filters.append(Festival.festival_date >= today - timedelta(days=30))
    fests = db.scalars(
        select(Festival).where(*filters).order_by(Festival.festival_date.asc(), Festival.name.asc())
    ).all()
    return serialize_festivals_bulk(db, shop_id, fests, today=today)


@router.post("/festivals", status_code=status.HTTP_201_CREATED)
def create_calendar_festival(
    payload: FestivalCalendarCreate,
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    clean_name = payload.name.strip()
    existing = db.scalar(
        select(Festival).where(
            Festival.shop_id == shop_id,
            Festival.name == clean_name,
            Festival.year == payload.festival_date.year,
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{clean_name} for {payload.festival_date.year} already exists. Edit it instead.",
        )

    fest = Festival(
        shop_id=shop_id,
        name=clean_name,
        region="IN",
        festival_date=payload.festival_date,
        last_year_date=payload.last_year_date,
        start_date=payload.festival_date - timedelta(days=ALERT_WINDOW_DAYS),
        end_date=payload.festival_date,
        prep_window_days=ALERT_WINDOW_DAYS,
        year=payload.festival_date.year,
        is_active=payload.is_active,
        source="MANAGER",
        is_approximate=False,
        notes=payload.notes.strip() if payload.notes else None,
    )
    db.add(fest)
    db.flush()
    _sync_festival_tags(db, shop_id, fest, payload.product_ids, payload.category_ids)
    db.commit()
    clear_festival_alert_cache()
    db.refresh(fest)
    return serialize_festival_with_tags(db, shop_id, fest, today=today_in_store_tz())


@router.put("/festivals/{festival_id}")
def update_calendar_festival(
    festival_id: int,
    payload: FestivalCalendarUpdate,
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    fest = db.scalar(
        select(Festival).where(Festival.id == festival_id, Festival.shop_id == shop_id)
    )
    if fest is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Festival not found.")

    data = payload.model_dump(exclude_unset=True)
    product_ids = data.pop("product_ids", None)
    category_ids = data.pop("category_ids", None)

    if "name" in data and data["name"]:
        fest.name = data["name"].strip()
    if "festival_date" in data and data["festival_date"]:
        fest.festival_date = data["festival_date"]
        fest.year = data["festival_date"].year
        fest.start_date = data["festival_date"] - timedelta(days=fest.prep_window_days or ALERT_WINDOW_DAYS)
        fest.end_date = data["festival_date"]
    if "last_year_date" in data:
        fest.last_year_date = data["last_year_date"]
    if "is_active" in data and data["is_active"] is not None:
        fest.is_active = bool(data["is_active"])
    if "notes" in data:
        fest.notes = data["notes"].strip() if isinstance(data["notes"], str) and data["notes"].strip() else None
    fest.is_approximate = False

    _sync_festival_tags(db, shop_id, fest, product_ids, category_ids)
    db.commit()
    clear_festival_alert_cache()
    db.refresh(fest)
    return serialize_festival_with_tags(db, shop_id, fest, today=today_in_store_tz())


@router.get("/festivals/{festival_id}/analysis")
def preview_festival_analysis(
    festival_id: int,
    include_demo: bool = Query(default=False),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    fest = db.scalar(
        select(Festival).where(Festival.id == festival_id, Festival.shop_id == shop_id)
    )
    if fest is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Festival not found.")
    return analyze_festival_stock(
        db, shop_id, fest, today=today_in_store_tz(), include_demo=include_demo
    )
