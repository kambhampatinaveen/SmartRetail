"""Manager-only Analytics endpoints (/api/manager/analytics/*)."""

from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_shop_id, require_roles
from app.core.config import settings
from app.db.session import get_db
from app.models.enums import UserRole
from app.models.user import User
from app.services import analytics_service as svc

router = APIRouter(prefix="/manager/analytics", tags=["manager-analytics"])


def _allow_demo(include_demo: bool) -> bool:
    if not include_demo:
        return False
    return (settings.ENVIRONMENT or "development").lower() != "production"


def _attach_headers(request: Request, response: Response, data: dict) -> dict:
    etag = svc.compute_etag(data)
    response.headers["Cache-Control"] = "no-store"
    response.headers["ETag"] = etag
    return data


def _resolve(
    range_preset: svc.RangePreset,
    date_from: Optional[date],
    date_to: Optional[date],
) -> tuple[date, date]:
    try:
        return svc.resolve_date_range(range_preset, date_from, date_to)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/summary")
def analytics_summary(
    request: Request,
    response: Response,
    range_preset: svc.RangePreset = Query(default="30d", alias="range"),
    date_from: Optional[date] = Query(default=None, alias="from"),
    date_to: Optional[date] = Query(default=None, alias="to"),
    include_demo: bool = Query(default=False),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict:
    f, t = _resolve(range_preset, date_from, date_to)
    data = svc.get_summary(db, shop_id, f, t, include_demo=_allow_demo(include_demo))
    return _attach_headers(request, response, data)


@router.get("/sales-trend")
def analytics_sales_trend(
    request: Request,
    response: Response,
    range_preset: svc.RangePreset = Query(default="30d", alias="range"),
    date_from: Optional[date] = Query(default=None, alias="from"),
    date_to: Optional[date] = Query(default=None, alias="to"),
    include_demo: bool = Query(default=False),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict:
    f, t = _resolve(range_preset, date_from, date_to)
    data = svc.get_sales_trend(db, shop_id, f, t, include_demo=_allow_demo(include_demo))
    return _attach_headers(request, response, data)


@router.get("/top-products")
def analytics_top_products(
    request: Request,
    response: Response,
    range_preset: svc.RangePreset = Query(default="30d", alias="range"),
    date_from: Optional[date] = Query(default=None, alias="from"),
    date_to: Optional[date] = Query(default=None, alias="to"),
    limit: int = Query(default=10, ge=1, le=50),
    include_demo: bool = Query(default=False),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict:
    f, t = _resolve(range_preset, date_from, date_to)
    data = svc.get_top_and_slow_products(
        db, shop_id, f, t, mode="top", limit=limit, include_demo=_allow_demo(include_demo)
    )
    return _attach_headers(request, response, data)


@router.get("/slow-products")
def analytics_slow_products(
    request: Request,
    response: Response,
    range_preset: svc.RangePreset = Query(default="30d", alias="range"),
    date_from: Optional[date] = Query(default=None, alias="from"),
    date_to: Optional[date] = Query(default=None, alias="to"),
    limit: int = Query(default=10, ge=1, le=50),
    include_demo: bool = Query(default=False),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict:
    f, t = _resolve(range_preset, date_from, date_to)
    data = svc.get_top_and_slow_products(
        db, shop_id, f, t, mode="slow", limit=limit, include_demo=_allow_demo(include_demo)
    )
    return _attach_headers(request, response, data)


@router.get("/category-share")
def analytics_category_share(
    request: Request,
    response: Response,
    range_preset: svc.RangePreset = Query(default="30d", alias="range"),
    date_from: Optional[date] = Query(default=None, alias="from"),
    date_to: Optional[date] = Query(default=None, alias="to"),
    include_demo: bool = Query(default=False),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict:
    f, t = _resolve(range_preset, date_from, date_to)
    data = svc.get_category_share(db, shop_id, f, t, include_demo=_allow_demo(include_demo))
    return _attach_headers(request, response, data)


@router.get("/sales-by-hour")
def analytics_sales_by_hour(
    request: Request,
    response: Response,
    range_preset: svc.RangePreset = Query(default="30d", alias="range"),
    date_from: Optional[date] = Query(default=None, alias="from"),
    date_to: Optional[date] = Query(default=None, alias="to"),
    include_demo: bool = Query(default=False),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict:
    f, t = _resolve(range_preset, date_from, date_to)
    data = svc.get_sales_by_hour(db, shop_id, f, t, include_demo=_allow_demo(include_demo))
    return _attach_headers(request, response, data)


@router.get("/sales-by-weekday")
def analytics_sales_by_weekday(
    request: Request,
    response: Response,
    range_preset: svc.RangePreset = Query(default="30d", alias="range"),
    date_from: Optional[date] = Query(default=None, alias="from"),
    date_to: Optional[date] = Query(default=None, alias="to"),
    include_demo: bool = Query(default=False),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict:
    f, t = _resolve(range_preset, date_from, date_to)
    data = svc.get_sales_by_weekday(db, shop_id, f, t, include_demo=_allow_demo(include_demo))
    return _attach_headers(request, response, data)


@router.get("/payment-method-split")
def analytics_payment_split(
    request: Request,
    response: Response,
    range_preset: svc.RangePreset = Query(default="30d", alias="range"),
    date_from: Optional[date] = Query(default=None, alias="from"),
    date_to: Optional[date] = Query(default=None, alias="to"),
    include_demo: bool = Query(default=False),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict:
    f, t = _resolve(range_preset, date_from, date_to)
    data = svc.get_payment_method_split(db, shop_id, f, t, include_demo=_allow_demo(include_demo))
    return _attach_headers(request, response, data)


@router.get("/inventory-health")
def analytics_inventory_health(
    request: Request,
    response: Response,
    include_demo: bool = Query(default=False),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict:
    data = svc.get_inventory_health(db, shop_id, include_demo=_allow_demo(include_demo))
    return _attach_headers(request, response, data)


@router.get("/monthly-seasonality")
def analytics_monthly_seasonality(
    request: Request,
    response: Response,
    months: int = Query(default=24, ge=3, le=36),
    include_demo: bool = Query(default=False),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict:
    data = svc.get_monthly_seasonality(
        db, shop_id, months=months, include_demo=_allow_demo(include_demo)
    )
    return _attach_headers(request, response, data)
