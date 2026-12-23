"""Reusable Festival Stock Alert analysis service.

Reuses existing:
- `Festival` & `ProductFestivalTag` database models (no hardcoded festival dates)
- `load_daily_product_sales_df` from `app.services.analytics_service`
- `compute_sellable` from `app.agents.inventory_agent`
- `generate_narrative` from `app.services.llm_client` (optional explanation only)

All numbers are calculated deterministically in Python/SQL from the database.
AI-written text may only explain the computed facts and is rejected if it invents numbers.
"""

from __future__ import annotations

import math
import threading
import time as monotonic_time
from datetime import date, timedelta
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.agents.inventory_agent import compute_sellable
from app.models.analytics import Festival, ProductFestivalTag
from app.models.catalog import Category, Product
from app.models.enums import ProductStatus
from app.services.analytics_service import load_daily_product_sales_df
from app.services.llm_client import generate_narrative
from app.services.sales_query import today_in_store_tz

ALERT_WINDOW_DAYS = 10
BASELINE_WINDOW_DAYS = 60

# Daily cache for active festival stock alerts so page refreshes never rerun Pandas.
_ALERT_CACHE_LOCK = threading.Lock()
_ALERT_CACHE: dict[tuple[int, int, str, bool], tuple[float, list[dict[str, Any]]]] = {}
_ALERT_CACHE_TTL_SECONDS = 24 * 60 * 60.0


def clear_festival_alert_cache() -> None:
    """Clear cached festival alert analyses after festival/tag/sales changes."""
    with _ALERT_CACHE_LOCK:
        _ALERT_CACHE.clear()


def resolve_last_year_date(db: Session, shop_id: int, festival: Festival) -> Optional[date]:
    """Return the festival's configured last_year_date, or the matching DB entry from year-1."""
    if festival.last_year_date is not None:
        return festival.last_year_date
    prior = db.scalar(
        select(Festival)
        .where(
            Festival.shop_id == shop_id,
            func.lower(Festival.name) == festival.name.strip().lower(),
            Festival.year == festival.year - 1,
        )
        .limit(1)
    )
    return prior.festival_date if prior is not None else None


def _get_festival_tags(
    db: Session, shop_id: int, festival: Festival
) -> tuple[set[int], set[int]]:
    """Return (tagged_product_ids, tagged_category_ids) for a festival."""
    tags = db.scalars(
        select(ProductFestivalTag).where(
            ProductFestivalTag.shop_id == shop_id,
            (
                (ProductFestivalTag.festival_id == festival.id)
                | (func.lower(ProductFestivalTag.festival_name) == festival.name.strip().lower())
            ),
        )
    ).all()
    p_ids = {t.product_id for t in tags if t.product_id is not None}
    c_ids = {t.category_id for t in tags if t.category_id is not None and t.product_id is None}
    return p_ids, c_ids


def _template_alert_message(
    festival_name: str,
    days_until: int,
    has_past_data: bool,
    top_categories: list[str],
    recommended_count: int,
) -> str:
    when_txt = "today" if days_until == 0 else f"in {days_until} day{'s' if days_until != 1 else ''}"
    if not has_past_data:
        return f"{festival_name} is {when_txt}. Not enough past data to estimate festival demand."

    if top_categories:
        cat_text = " and ".join(top_categories[:2]).lower()
        return (
            f"{festival_name} is {when_txt}. Last year, demand for {cat_text} increased. "
            f"Recommended action: prepare festival inventory ({recommended_count} product"
            f"{'s' if recommended_count != 1 else ''} reviewed)."
        )
    return (
        f"{festival_name} is {when_txt}. Last year's festival sales show {recommended_count} "
        f"product{'s' if recommended_count != 1 else ''} to review. "
        f"Recommended action: prepare festival inventory."
    )


def analyze_festival_stock(
    db: Session,
    shop_id: int,
    festival: Festival,
    *,
    today: Optional[date] = None,
    include_demo: bool = False,
    use_llm: bool = True,
) -> dict[str, Any]:
    """Analyse last year's 10-day pre-festival window vs normal 60-day baseline."""
    ref_today = today or today_in_store_tz()
    days_until = (festival.festival_date - ref_today).days
    last_yr_date = resolve_last_year_date(db, shop_id, festival)

    tagged_pids, tagged_cids = _get_festival_tags(db, shop_id, festival)

    # Fetch active shop products with category & inventory
    products = db.scalars(
        select(Product)
        .options(joinedload(Product.category), joinedload(Product.inventory))
        .where(
            Product.shop_id == shop_id,
            Product.status == ProductStatus.ACTIVE,
            Product.is_demo.is_(False) if not include_demo else True,
        )
    ).all()
    product_map = {p.id: p for p in products}

    if last_yr_date is None:
        return {
            "festival_id": festival.id,
            "festival_name": festival.name,
            "festival_date": festival.festival_date.isoformat(),
            "last_year_date": None,
            "days_until": days_until,
            "has_past_data": False,
            "status_text": "Not enough past data",
            "alert_message": _template_alert_message(festival.name, days_until, False, [], 0),
            "llm_provider_used": "template",
            "window_start": None,
            "window_end": None,
            "products": [],
            "tagged_product_ids": sorted(tagged_pids),
            "tagged_category_ids": sorted(tagged_cids),
        }

    # Window: 10 days before last_year_date up to last_year_date (inclusive = 11 days)
    win_start = last_yr_date - timedelta(days=ALERT_WINDOW_DAYS)
    win_end = last_yr_date
    win_days = (win_end - win_start).days + 1

    # Normal baseline: 60 days immediately prior to the festival window
    base_end = win_start - timedelta(days=1)
    base_start = base_end - timedelta(days=BASELINE_WINDOW_DAYS - 1)

    df = load_daily_product_sales_df(
        db,
        shop_id,
        date_from=base_start,
        date_to=win_end,
        include_demo=include_demo,
    )

    if df.empty:
        return {
            "festival_id": festival.id,
            "festival_name": festival.name,
            "festival_date": festival.festival_date.isoformat(),
            "last_year_date": last_yr_date.isoformat(),
            "days_until": days_until,
            "has_past_data": False,
            "status_text": "Not enough past data",
            "alert_message": _template_alert_message(festival.name, days_until, False, [], 0),
            "llm_provider_used": "template",
            "window_start": win_start.isoformat(),
            "window_end": win_end.isoformat(),
            "products": [],
            "tagged_product_ids": sorted(tagged_pids),
            "tagged_category_ids": sorted(tagged_cids),
        }

    win_df = df[(df["sale_date"] >= win_start) & (df["sale_date"] <= win_end)]
    base_df = df[(df["sale_date"] >= base_start) & (df["sale_date"] <= base_end)]

    if win_df.empty:
        return {
            "festival_id": festival.id,
            "festival_name": festival.name,
            "festival_date": festival.festival_date.isoformat(),
            "last_year_date": last_yr_date.isoformat(),
            "days_until": days_until,
            "has_past_data": False,
            "status_text": "Not enough past data",
            "alert_message": _template_alert_message(festival.name, days_until, False, [], 0),
            "llm_provider_used": "template",
            "window_start": win_start.isoformat(),
            "window_end": win_end.isoformat(),
            "products": [],
            "tagged_product_ids": sorted(tagged_pids),
            "tagged_category_ids": sorted(tagged_cids),
        }

    win_totals = win_df.groupby("product_id")["units"].sum().to_dict()
    base_totals = base_df.groupby("product_id")["units"].sum().to_dict() if not base_df.empty else {}

    rows: list[dict[str, Any]] = []
    increased_categories: dict[str, float] = {}

    for pid, raw_win_units in win_totals.items():
        pid_int = int(pid)
        prod = product_map.get(pid_int)
        if prod is None:
            continue

        win_units = float(raw_win_units)
        if win_units <= 0:
            continue

        win_daily = win_units / win_days
        base_units = float(base_totals.get(pid_int, 0.0))
        base_daily = base_units / BASELINE_WINDOW_DAYS if base_units > 0 else 0.0

        is_tagged = pid_int in tagged_pids or prod.category_id in tagged_cids
        has_higher_demand = win_daily > base_daily

        # Include products with higher demand vs normal, OR explicitly tagged by manager
        if not has_higher_demand and not is_tagged:
            continue

        if base_daily > 0:
            increase_pct = round(((win_daily - base_daily) / base_daily) * 100.0, 1)
        else:
            increase_pct = 100.0

        expected_demand = int(math.ceil(win_units))
        current_stock = int(compute_sellable(prod.inventory))
        min_stock = int(prod.min_stock or 0)
        units_to_restock = int(math.ceil(max(0, expected_demand + min_stock - current_stock)))
        cat_name = prod.category.name if prod.category else "General"

        if has_higher_demand:
            increased_categories[cat_name] = increased_categories.get(cat_name, 0.0) + max(
                0.0, win_units - (base_daily * win_days)
            )

        rows.append(
            {
                "product_id": prod.id,
                "product_name": prod.name,
                "category_id": prod.category_id,
                "category_name": cat_name,
                "units_sold_last_year": int(round(win_units)),
                "normal_units_equiv": round(base_daily * win_days, 1),
                "demand_increase_pct": increase_pct,
                "expected_demand": expected_demand,
                "current_stock": current_stock,
                "min_stock": min_stock,
                "units_to_restock": units_to_restock,
                "is_tagged": is_tagged,
            }
        )

    rows.sort(
        key=lambda r: (
            -r["units_to_restock"],
            -r["demand_increase_pct"],
            -r["units_sold_last_year"],
        )
    )

    if not rows:
        return {
            "festival_id": festival.id,
            "festival_name": festival.name,
            "festival_date": festival.festival_date.isoformat(),
            "last_year_date": last_yr_date.isoformat(),
            "days_until": days_until,
            "has_past_data": False,
            "status_text": "Not enough past data",
            "alert_message": _template_alert_message(festival.name, days_until, False, [], 0),
            "llm_provider_used": "template",
            "window_start": win_start.isoformat(),
            "window_end": win_end.isoformat(),
            "products": [],
            "tagged_product_ids": sorted(tagged_pids),
            "tagged_category_ids": sorted(tagged_cids),
        }

    top_cats = [
        name
        for name, _ in sorted(increased_categories.items(), key=lambda kv: -kv[1])
    ]
    template_msg = _template_alert_message(
        festival.name, days_until, True, top_cats, len(rows)
    )

    alert_message = template_msg
    provider_used = "template"
    if use_llm:
        facts_for_llm = {
            "festival_name": festival.name,
            "days_until": days_until,
            "top_categories": top_cats[:3],
            "recommended_count": len(rows),
            "products": [
                {
                    "name": r["product_name"],
                    "units_sold_last_year": r["units_sold_last_year"],
                    "expected_demand": r["expected_demand"],
                    "current_stock": r["current_stock"],
                    "units_to_restock": r["units_to_restock"],
                }
                for r in rows[:10]
            ],
        }
        try:
            alert_message, provider_used = generate_narrative(
                facts_for_llm,
                template_msg,
                system_prompt=(
                    "Explain this festival inventory alert in 2 short plain-English sentences "
                    "using ONLY the exact numbers provided in the JSON. Do not invent any numbers."
                ),
            )
        except Exception:
            alert_message = template_msg
            provider_used = "template"

    return {
        "festival_id": festival.id,
        "festival_name": festival.name,
        "festival_date": festival.festival_date.isoformat(),
        "last_year_date": last_yr_date.isoformat(),
        "days_until": days_until,
        "has_past_data": True,
        "status_text": "Ready",
        "alert_message": alert_message,
        "llm_provider_used": provider_used,
        "window_start": win_start.isoformat(),
        "window_end": win_end.isoformat(),
        "products": rows,
        "tagged_product_ids": sorted(tagged_pids),
        "tagged_category_ids": sorted(tagged_cids),
    }


def get_active_festival_alerts(
    db: Session,
    shop_id: int,
    *,
    today: Optional[date] = None,
    within_days: int = ALERT_WINDOW_DAYS,
    include_demo: bool = False,
    force_refresh: bool = False,
) -> list[dict[str, Any]]:
    """Return cached analyses for active festivals within `within_days` (default 10).

    Cached once per day (keyed by shop, window, date, include_demo); invalidated on
    festival edits or bypassed when the manager clicks Refresh (`force_refresh=True`).
    """
    ref_today = today or today_in_store_tz()
    cache_key = (shop_id, within_days, ref_today.isoformat(), include_demo)
    now_mono = monotonic_time.monotonic()
    if not force_refresh:
        with _ALERT_CACHE_LOCK:
            entry = _ALERT_CACHE.get(cache_key)
            if entry is not None and (now_mono - entry[0]) < _ALERT_CACHE_TTL_SECONDS:
                return entry[1]

    cutoff = ref_today + timedelta(days=within_days)
    festivals = db.scalars(
        select(Festival)
        .where(
            Festival.shop_id == shop_id,
            Festival.is_active.is_(True),
            Festival.festival_date >= ref_today,
            Festival.festival_date <= cutoff,
        )
        .order_by(Festival.festival_date.asc(), Festival.name.asc())
    ).all()

    result = [
        analyze_festival_stock(db, shop_id, fest, today=ref_today, include_demo=include_demo)
        for fest in festivals
    ]
    with _ALERT_CACHE_LOCK:
        _ALERT_CACHE[cache_key] = (now_mono, result)
    return result


def serialize_festivals_bulk(
    db: Session, shop_id: int, festivals: list[Festival], *, today: Optional[date] = None
) -> list[dict[str, Any]]:
    """Serialize many festivals in 3-4 SQL queries total (zero N+1 queries)."""
    if not festivals:
        return []
    ref_today = today or today_in_store_tz()

    all_tags = db.scalars(
        select(ProductFestivalTag).where(ProductFestivalTag.shop_id == shop_id)
    ).all()

    # Build lookup maps in Python instead of querying per festival
    tags_by_fest_id: dict[int, tuple[set[int], set[int]]] = {}
    tags_by_fest_name: dict[str, tuple[set[int], set[int]]] = {}
    all_pids: set[int] = set()
    all_cids: set[int] = set()

    for t in all_tags:
        if t.product_id is not None:
            all_pids.add(t.product_id)
        if t.category_id is not None and t.product_id is None:
            all_cids.add(t.category_id)
        if t.festival_id is not None:
            bucket = tags_by_fest_id.setdefault(t.festival_id, (set(), set()))
            if t.product_id is not None:
                bucket[0].add(t.product_id)
            elif t.category_id is not None:
                bucket[1].add(t.category_id)
        name_key = (t.festival_name or "").strip().lower()
        if name_key:
            bucket = tags_by_fest_name.setdefault(name_key, (set(), set()))
            if t.product_id is not None:
                bucket[0].add(t.product_id)
            elif t.category_id is not None:
                bucket[1].add(t.category_id)

    p_names: dict[int, str] = {}
    if all_pids:
        p_names = {
            int(pid): str(name)
            for pid, name in db.execute(
                select(Product.id, Product.name).where(
                    Product.shop_id == shop_id, Product.id.in_(all_pids)
                )
            ).all()
        }

    c_names: dict[int, str] = {}
    if all_cids:
        c_names = {
            int(cid): str(name)
            for cid, name in db.execute(
                select(Category.id, Category.name).where(
                    Category.shop_id == shop_id, Category.id.in_(all_cids)
                )
            ).all()
        }

    # Preload prior-year festival dates in 1 query for fallback resolution
    prior_dates: dict[tuple[str, int], date] = {
        (name.strip().lower(), int(yr)): fdate
        for name, yr, fdate in db.execute(
            select(Festival.name, Festival.year, Festival.festival_date).where(
                Festival.shop_id == shop_id
            )
        ).all()
    }

    output: list[dict[str, Any]] = []
    for fest in festivals:
        name_key = fest.name.strip().lower()
        by_id_p, by_id_c = tags_by_fest_id.get(fest.id, (set(), set()))
        by_name_p, by_name_c = tags_by_fest_name.get(name_key, (set(), set()))
        tagged_pids = by_id_p | by_name_p
        tagged_cids = by_id_c | by_name_c
        resolved_ly = fest.last_year_date or prior_dates.get((name_key, fest.year - 1))

        output.append(
            {
                "id": fest.id,
                "name": fest.name,
                "festival_date": fest.festival_date.isoformat(),
                "last_year_date": resolved_ly.isoformat() if resolved_ly else None,
                "explicit_last_year_date": (
                    fest.last_year_date.isoformat() if fest.last_year_date else None
                ),
                "year": fest.year,
                "is_active": fest.is_active,
                "is_approximate": fest.is_approximate,
                "notes": fest.notes,
                "days_until": (fest.festival_date - ref_today).days,
                "product_ids": sorted(tagged_pids),
                "category_ids": sorted(tagged_cids),
                "product_names": [p_names[pid] for pid in sorted(tagged_pids) if pid in p_names],
                "category_names": [c_names[cid] for cid in sorted(tagged_cids) if cid in c_names],
            }
        )
    return output


def serialize_festival_with_tags(
    db: Session, shop_id: int, fest: Festival, *, today: Optional[date] = None
) -> dict[str, Any]:
    return serialize_festivals_bulk(db, shop_id, [fest], today=today)[0]
