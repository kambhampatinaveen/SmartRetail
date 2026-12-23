"""Manager & Customer analytics calculations using SQL + Pandas (store timezone).

Reuses the exact sale-qualification rules from `app.services.sales_query`:
- Store (POS) sales: COMPLETED and REFUNDED sales, minus refunded payments / returned qty.
- Online orders: CONFIRMED or later (excludes PENDING and CANCELLED), minus refunded payments.
- Dates and hours are grouped in `settings.STORE_TIMEZONE` (`Asia/Kolkata`).
- Excludes `is_demo = true` rows by default on EVERY calculation.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal, Optional

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.agents.inventory_agent import compute_sellable, compute_stock_status
from app.core.config import settings
from app.models.catalog import Category, Product
from app.models.ecommerce import Order, OrderItem, Payment
from app.models.enums import OrderStatus, PaymentStatus, ProductStatus, SaleStatus
from app.models.inventory import Inventory
from app.models.sales import Sale, SaleItem
from app.services.sales_query import (
    CONFIRMED_ONLINE_STATUSES,
    date_bounds_utc,
    q_money,
    query_unified_sales,
    store_tz,
    today_in_store_tz,
)

RangePreset = Literal["today", "7d", "30d", "90d", "12m", "custom"]

# In-process cache (TTL 60s) keyed by shop + params; cleared on writes / refresh
_CACHE_TTL_SECONDS = 60.0
_CACHE_LOCK = threading.Lock()
_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


def clear_analytics_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


def _cache_get(key: str) -> Optional[dict[str, Any]]:
    now_mono = time.monotonic()
    with _CACHE_LOCK:
        entry = _CACHE.get(key)
        if entry is None:
            return None
        expires_at, data = entry
        if now_mono > expires_at:
            _CACHE.pop(key, None)
            return None
        return data


def _cache_set(key: str, data: dict[str, Any]) -> None:
    with _CACHE_LOCK:
        if len(_CACHE) > 256:
            _CACHE.clear()
        _CACHE[key] = (time.monotonic() + _CACHE_TTL_SECONDS, data)


def compute_etag(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return f'"{hashlib.sha256(raw).hexdigest()[:20]}"'


def resolve_date_range(
    range_preset: RangePreset,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    now: Optional[datetime] = None,
) -> tuple[date, date]:
    today = today_in_store_tz(now)
    if range_preset == "custom" and date_from and date_to:
        if date_from > date_to:
            raise ValueError("'from' date cannot be after 'to' date.")
        return date_from, min(date_to, today)
    if date_from and date_to:
        if date_from > date_to:
            raise ValueError("'from' date cannot be after 'to' date.")
        return date_from, min(date_to, today)
    if range_preset == "today":
        return today, today
    if range_preset == "7d":
        return today - timedelta(days=6), today
    if range_preset == "30d":
        return today - timedelta(days=29), today
    if range_preset == "90d":
        return today - timedelta(days=89), today
    if range_preset == "12m":
        return today - timedelta(days=364), today
    return today - timedelta(days=29), today


def _load_fact_rows(
    db: Session,
    shop_id: int,
    date_from: date,
    date_to: date,
    *,
    include_demo: bool = False,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load unified line-item rows and header rows into Pandas DataFrames (store TZ).

    Returns `(headers_df, lines_df)`:
    - headers_df columns: channel, record_id, ts_local, local_date, hour, weekday,
                          payment_method, gross_total, refund_amount, net_total, item_count
    - lines_df columns: channel, record_id, local_date, product_id, product_name,
                        category_id, category_name, qty, revenue, cost, profit
    """
    tz = store_tz()
    res = query_unified_sales(
        db,
        shop_id,
        date_from=date_from,
        date_to=date_to,
        channel="all",
        include_demo=include_demo,
    )

    # Pre-fetch product category & purchase_price map in one query
    prod_ids: set[int] = set()
    for sr in res.store_rows:
        for li in sr.items:
            prod_ids.add(li.product_id)
    for ol in res.online_rows:
        for li in ol.items:
            prod_ids.add(li.product_id)

    prod_meta: dict[int, tuple[int, str, float]] = {}
    if prod_ids:
        rows = db.execute(
            select(Product.id, Product.category_id, Category.name, Product.purchase_price)
            .join(Category, Category.id == Product.category_id)
            .where(Product.id.in_(list(prod_ids)))
        ).all()
        for pid, cid, cname, pcost in rows:
            prod_meta[pid] = (cid, cname, float(pcost or 0))

    headers: list[dict[str, Any]] = []
    lines: list[dict[str, Any]] = []

    for sr in res.store_rows:
        dt_local = sr.sold_at.astimezone(tz)
        headers.append(
            {
                "channel": "STORE",
                "record_id": sr.sale_id,
                "ts_local": dt_local,
                "local_date": dt_local.date(),
                "hour": dt_local.hour,
                "weekday": dt_local.weekday(),
                "payment_method": sr.payment_method,
                "gross_total": float(sr.gross_total),
                "refund_amount": float(sr.refund_amount),
                "net_total": float(sr.net_total),
                "item_count": sr.item_count,
            }
        )
        for li in sr.items:
            net_qty = max(0, li.quantity - li.returned_quantity)
            if net_qty <= 0:
                continue
            cid, cname, pcost = prod_meta.get(li.product_id, (0, "Other", 0.0))
            rev = float(q_money(li.unit_price * net_qty))
            cost = round(pcost * net_qty, 2)
            lines.append(
                {
                    "channel": "STORE",
                    "record_id": sr.sale_id,
                    "local_date": dt_local.date(),
                    "product_id": li.product_id,
                    "product_name": li.product_name,
                    "category_id": cid,
                    "category_name": cname,
                    "qty": net_qty,
                    "revenue": rev,
                    "cost": cost,
                    "profit": round(rev - cost, 2),
                }
            )

    for ol in res.online_rows:
        dt_local = ol.confirmed_at.astimezone(tz)
        headers.append(
            {
                "channel": "ONLINE",
                "record_id": ol.order_id,
                "ts_local": dt_local,
                "local_date": dt_local.date(),
                "hour": dt_local.hour,
                "weekday": dt_local.weekday(),
                "payment_method": ol.payment_method,
                "gross_total": float(ol.gross_total),
                "refund_amount": float(ol.refund_amount),
                "net_total": float(ol.net_total),
                "item_count": ol.item_count,
            }
        )
        for li in ol.items:
            cid, cname, pcost = prod_meta.get(li.product_id, (0, "Other", 0.0))
            rev = float(li.line_total)
            cost = round(pcost * li.quantity, 2)
            lines.append(
                {
                    "channel": "ONLINE",
                    "record_id": ol.order_id,
                    "local_date": dt_local.date(),
                    "product_id": li.product_id,
                    "product_name": li.product_name,
                    "category_id": cid,
                    "category_name": cname,
                    "qty": li.quantity,
                    "revenue": rev,
                    "cost": cost,
                    "profit": round(rev - cost, 2),
                }
            )

    headers_df = pd.DataFrame(headers)
    lines_df = pd.DataFrame(lines)
    return headers_df, lines_df


def _pct_change(current: float, previous: float) -> Optional[float]:
    if previous <= 0:
        return None if current == 0 else 100.0
    return round(((current - previous) / previous) * 100.0, 1)


def get_summary(
    db: Session,
    shop_id: int,
    date_from: date,
    date_to: date,
    *,
    include_demo: bool = False,
) -> dict[str, Any]:
    cache_key = f"summary:{shop_id}:{date_from}:{date_to}:{include_demo}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    span_days = (date_to - date_from).days + 1
    prev_to = date_from - timedelta(days=1)
    prev_from = prev_to - timedelta(days=span_days - 1)

    headers_df, lines_df = _load_fact_rows(db, shop_id, date_from, date_to, include_demo=include_demo)
    prev_headers_df, prev_lines_df = _load_fact_rows(
        db, shop_id, prev_from, prev_to, include_demo=include_demo
    )

    total_sales = float(round(headers_df["net_total"].sum(), 2)) if not headers_df.empty else 0.0
    total_refunds = float(round(headers_df["refund_amount"].sum(), 2)) if not headers_df.empty else 0.0
    total_count = int(len(headers_df))
    items_sold = int(headers_df["item_count"].sum()) if not headers_df.empty else 0
    avg_bill = round(total_sales / total_count, 2) if total_count > 0 else 0.0
    gross_profit = float(round(lines_df["profit"].sum(), 2)) if not lines_df.empty else 0.0

    store_df = headers_df[headers_df["channel"] == "STORE"] if not headers_df.empty else pd.DataFrame()
    online_df = headers_df[headers_df["channel"] == "ONLINE"] if not headers_df.empty else pd.DataFrame()
    store_sales = float(round(store_df["net_total"].sum(), 2)) if not store_df.empty else 0.0
    online_sales = float(round(online_df["net_total"].sum(), 2)) if not online_df.empty else 0.0

    prev_sales = float(round(prev_headers_df["net_total"].sum(), 2)) if not prev_headers_df.empty else 0.0
    prev_count = int(len(prev_headers_df))
    prev_items = int(prev_headers_df["item_count"].sum()) if not prev_headers_df.empty else 0
    prev_profit = float(round(prev_lines_df["profit"].sum(), 2)) if not prev_lines_df.empty else 0.0

    data = {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "prev_from": prev_from.isoformat(),
        "prev_to": prev_to.isoformat(),
        "timezone": settings.STORE_TIMEZONE,
        "includes_demo": include_demo,
        "total_sales": round(total_sales, 2),
        "total_refunds": round(total_refunds, 2),
        "orders_count": total_count,
        "items_sold": items_sold,
        "avg_bill_value": avg_bill,
        "gross_profit": round(gross_profit, 2),
        "store_sales": round(store_sales, 2),
        "store_bills": int(len(store_df)),
        "online_sales": round(online_sales, 2),
        "online_orders": int(len(online_df)),
        "previous_period": {
            "total_sales": round(prev_sales, 2),
            "orders_count": prev_count,
            "items_sold": prev_items,
            "gross_profit": round(prev_profit, 2),
        },
        "change_pct": {
            "total_sales": _pct_change(total_sales, prev_sales),
            "orders_count": _pct_change(total_count, prev_count),
            "items_sold": _pct_change(items_sold, prev_items),
            "gross_profit": _pct_change(gross_profit, prev_profit),
        },
    }
    _cache_set(cache_key, data)
    return data


def get_sales_trend(
    db: Session,
    shop_id: int,
    date_from: date,
    date_to: date,
    *,
    include_demo: bool = False,
) -> dict[str, Any]:
    headers_df, _ = _load_fact_rows(db, shop_id, date_from, date_to, include_demo=include_demo)
    span_days = (date_to - date_from).days + 1
    granularity = "month" if span_days > 180 else "week" if span_days > 62 else "day"

    buckets: dict[str, dict[str, Any]] = {}
    cursor = date_from
    while cursor <= date_to:
        if granularity == "month":
            key = cursor.strftime("%Y-%m")
            label = cursor.strftime("%b %y")
        elif granularity == "week":
            week_start = cursor - timedelta(days=cursor.weekday())
            key = week_start.isoformat()
            label = week_start.strftime("%d %b")
        else:
            key = cursor.isoformat()
            label = cursor.strftime("%d %b")
        if key not in buckets:
            buckets[key] = {
                "bucket": key,
                "label": label,
                "store": 0.0,
                "online": 0.0,
                "total": 0.0,
                "count": 0,
            }
        cursor += timedelta(days=1)

    if not headers_df.empty:
        for row in headers_df.itertuples(index=False):
            d: date = row.local_date
            if granularity == "month":
                key = d.strftime("%Y-%m")
            elif granularity == "week":
                key = (d - timedelta(days=d.weekday())).isoformat()
            else:
                key = d.isoformat()
            if key in buckets:
                val = float(row.net_total)
                if row.channel == "STORE":
                    buckets[key]["store"] = round(buckets[key]["store"] + val, 2)
                else:
                    buckets[key]["online"] = round(buckets[key]["online"] + val, 2)
                buckets[key]["total"] = round(buckets[key]["total"] + val, 2)
                buckets[key]["count"] += 1

    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "granularity": granularity,
        "points": list(buckets.values()),
    }


def get_top_and_slow_products(
    db: Session,
    shop_id: int,
    date_from: date,
    date_to: date,
    *,
    mode: Literal["top", "slow"] = "top",
    limit: int = 10,
    include_demo: bool = False,
) -> dict[str, Any]:
    _, lines_df = _load_fact_rows(db, shop_id, date_from, date_to, include_demo=include_demo)

    sold_agg: dict[int, dict[str, Any]] = {}
    if not lines_df.empty:
        grouped = (
            lines_df.groupby(["product_id", "product_name", "category_name"], as_index=False)
            .agg(units=("qty", "sum"), revenue=("revenue", "sum"), profit=("profit", "sum"))
        )
        for row in grouped.itertuples(index=False):
            sold_agg[int(row.product_id)] = {
                "product_id": int(row.product_id),
                "product_name": str(row.product_name),
                "category_name": str(row.category_name),
                "units": int(row.units),
                "revenue": round(float(row.revenue), 2),
                "profit": round(float(row.profit), 2),
            }

    if mode == "top":
        items = sorted(
            sold_agg.values(),
            key=lambda x: (x["revenue"], x["units"]),
            reverse=True,
        )[:limit]
    else:
        # Include active products with 0 sales in range
        prod_filters = [Product.shop_id == shop_id, Product.status == ProductStatus.ACTIVE]
        if not include_demo:
            prod_filters.append(Product.is_demo.is_(False))
        prods = db.scalars(
            select(Product).options(joinedload(Product.category)).where(*prod_filters)
        ).all()
        all_items: list[dict[str, Any]] = []
        for p in prods:
            existing = sold_agg.get(p.id)
            if existing:
                all_items.append(existing)
            else:
                all_items.append(
                    {
                        "product_id": p.id,
                        "product_name": p.name,
                        "category_name": p.category.name if p.category else "Other",
                        "units": 0,
                        "revenue": 0.0,
                        "profit": 0.0,
                    }
                )
        items = sorted(all_items, key=lambda x: (x["units"], x["revenue"], x["product_name"]))[:limit]

    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "mode": mode,
        "items": items,
    }


def get_category_share(
    db: Session,
    shop_id: int,
    date_from: date,
    date_to: date,
    *,
    include_demo: bool = False,
) -> dict[str, Any]:
    _, lines_df = _load_fact_rows(db, shop_id, date_from, date_to, include_demo=include_demo)
    if lines_df.empty:
        return {"date_from": date_from.isoformat(), "date_to": date_to.isoformat(), "total_revenue": 0.0, "items": []}

    grouped = (
        lines_df.groupby(["category_id", "category_name"], as_index=False)
        .agg(units=("qty", "sum"), revenue=("revenue", "sum"))
        .sort_values("revenue", ascending=False)
    )
    total_rev = float(grouped["revenue"].sum())
    items = [
        {
            "category_id": int(r.category_id),
            "category_name": str(r.category_name),
            "units": int(r.units),
            "revenue": round(float(r.revenue), 2),
            "share_pct": round((float(r.revenue) / total_rev) * 100.0, 1) if total_rev > 0 else 0.0,
        }
        for r in grouped.itertuples(index=False)
    ]
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "total_revenue": round(total_rev, 2),
        "items": items,
    }


def get_sales_by_hour(
    db: Session,
    shop_id: int,
    date_from: date,
    date_to: date,
    *,
    include_demo: bool = False,
) -> dict[str, Any]:
    headers_df, _ = _load_fact_rows(db, shop_id, date_from, date_to, include_demo=include_demo)
    buckets = [{"hour": h, "label": f"{h:02d}:00", "sales": 0.0, "count": 0} for h in range(24)]
    if not headers_df.empty:
        grouped = headers_df.groupby("hour", as_index=False).agg(
            sales=("net_total", "sum"), count=("record_id", "count")
        )
        for r in grouped.itertuples(index=False):
            h = int(r.hour)
            if 0 <= h < 24:
                buckets[h]["sales"] = round(float(r.sales), 2)
                buckets[h]["count"] = int(r.count)
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "items": buckets,
    }


def get_sales_by_weekday(
    db: Session,
    shop_id: int,
    date_from: date,
    date_to: date,
    *,
    include_demo: bool = False,
) -> dict[str, Any]:
    headers_df, _ = _load_fact_rows(db, shop_id, date_from, date_to, include_demo=include_demo)
    labels = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    buckets = [{"weekday": i, "label": labels[i], "sales": 0.0, "count": 0} for i in range(7)]
    if not headers_df.empty:
        grouped = headers_df.groupby("weekday", as_index=False).agg(
            sales=("net_total", "sum"), count=("record_id", "count")
        )
        for r in grouped.itertuples(index=False):
            wd = int(r.weekday)
            if 0 <= wd < 7:
                buckets[wd]["sales"] = round(float(r.sales), 2)
                buckets[wd]["count"] = int(r.count)
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "items": buckets,
    }


def get_payment_method_split(
    db: Session,
    shop_id: int,
    date_from: date,
    date_to: date,
    *,
    include_demo: bool = False,
) -> dict[str, Any]:
    headers_df, _ = _load_fact_rows(db, shop_id, date_from, date_to, include_demo=include_demo)
    if headers_df.empty:
        return {"date_from": date_from.isoformat(), "date_to": date_to.isoformat(), "items": []}
    grouped = (
        headers_df.groupby("payment_method", as_index=False)
        .agg(sales=("net_total", "sum"), count=("record_id", "count"))
        .sort_values("sales", ascending=False)
    )
    total = float(grouped["sales"].sum())
    items = [
        {
            "method": str(r.payment_method),
            "sales": round(float(r.sales), 2),
            "count": int(r.count),
            "share_pct": round((float(r.sales) / total) * 100.0, 1) if total > 0 else 0.0,
        }
        for r in grouped.itertuples(index=False)
    ]
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "total_sales": round(total, 2),
        "items": items,
    }


def get_inventory_health(
    db: Session,
    shop_id: int,
    *,
    include_demo: bool = False,
) -> dict[str, Any]:
    filters = [Product.shop_id == shop_id]
    if not include_demo:
        filters.append(Product.is_demo.is_(False))
    products = db.scalars(
        select(Product)
        .options(joinedload(Product.inventory), joinedload(Product.category))
        .where(*filters)
    ).all()

    counts = {"in_stock": 0, "low_stock": 0, "out_of_stock": 0, "past": 0}
    closest: list[dict[str, Any]] = []
    for p in products:
        if p.status == ProductStatus.PAST:
            counts["past"] += 1
            continue
        sellable = compute_sellable(p.inventory)
        st = compute_stock_status(sellable, p.min_stock)
        counts[st] += 1
        gap = sellable - p.min_stock
        closest.append(
            {
                "product_id": p.id,
                "product_name": p.name,
                "category_name": p.category.name if p.category else "Other",
                "sellable_quantity": sellable,
                "min_stock": p.min_stock,
                "gap": gap,
                "stock_status": st,
            }
        )

    closest.sort(key=lambda x: (x["gap"], x["sellable_quantity"], x["product_name"]))
    return {
        "counts": counts,
        "total_active": counts["in_stock"] + counts["low_stock"] + counts["out_of_stock"],
        "closest_to_limit": closest[:15],
    }


def load_daily_product_sales_df(
    db: Session,
    shop_id: int,
    date_from: date,
    date_to: date,
    *,
    include_demo: bool = False,
) -> pd.DataFrame:
    """Fast SQL aggregation of daily net units & revenue per product (store TZ).

    Returns DataFrame with columns:
    `sale_date, product_id, product_name, category_id, category_name, units, revenue, weekday, channel`
    """
    start_utc, end_utc = date_bounds_utc(date_from, date_to)
    tz = store_tz()
    rows: list[dict[str, Any]] = []

    # POS sales
    sale_filters = [
        Sale.shop_id == shop_id,
        Sale.status.in_([SaleStatus.COMPLETED, SaleStatus.REFUNDED]),
        Sale.sold_at >= start_utc,
        Sale.sold_at <= end_utc,
    ]
    if not include_demo:
        sale_filters.append(Sale.is_demo.is_(False))
    pos_q = db.execute(
        select(
            Sale.sold_at,
            SaleItem.product_id,
            Product.name,
            Product.category_id,
            Category.name,
            SaleItem.quantity,
            SaleItem.returned_quantity,
            SaleItem.unit_price,
        )
        .join(SaleItem, SaleItem.sale_id == Sale.id)
        .join(Product, Product.id == SaleItem.product_id)
        .join(Category, Category.id == Product.category_id)
        .where(*sale_filters)
    ).all()
    for sold_at, pid, pname, cid, cname, qty, ret_qty, uprice in pos_q:
        net_qty = max(0, int(qty) - int(ret_qty or 0))
        if net_qty <= 0:
            continue
        dt_local = sold_at.astimezone(tz)
        rows.append(
            {
                "sale_date": dt_local.date(),
                "product_id": int(pid),
                "product_name": str(pname),
                "category_id": int(cid),
                "category_name": str(cname),
                "units": net_qty,
                "revenue": round(float(uprice) * net_qty, 2),
                "weekday": dt_local.weekday(),
                "channel": "STORE",
            }
        )

    # Online orders (confirmed or later, excluding refunded orders)
    order_filters = [
        Order.shop_id == shop_id,
        Order.status.in_(list(CONFIRMED_ONLINE_STATUSES)),
        Order.placed_at >= (start_utc - timedelta(days=7)),
        Order.placed_at <= (end_utc + timedelta(days=1)),
    ]
    if not include_demo:
        order_filters.append(Order.is_demo.is_(False))
    online_q = db.execute(
        select(
            Order.id,
            Order.placed_at,
            OrderItem.product_id,
            Product.name,
            Product.category_id,
            Category.name,
            OrderItem.quantity,
            OrderItem.line_total,
        )
        .join(OrderItem, OrderItem.order_id == Order.id)
        .join(Product, Product.id == OrderItem.product_id)
        .join(Category, Category.id == Product.category_id)
        .where(*order_filters)
    ).all()
    if online_q:
        # Check refunded orders so we subtract/skip them consistently
        order_ids = list({int(r[0]) for r in online_q})
        refunded_ids = set(
            db.scalars(
                select(Payment.order_id).where(
                    Payment.order_id.in_(order_ids),
                    Payment.status == PaymentStatus.REFUNDED,
                )
            ).all()
        )
        for oid, placed_at, pid, pname, cid, cname, qty, ltot in online_q:
            if oid in refunded_ids:
                continue
            dt_local = placed_at.astimezone(tz)
            d_local = dt_local.date()
            if d_local < date_from or d_local > date_to:
                continue
            rows.append(
                {
                    "sale_date": d_local,
                    "product_id": int(pid),
                    "product_name": str(pname),
                    "category_id": int(cid),
                    "category_name": str(cname),
                    "units": int(qty),
                    "revenue": round(float(ltot), 2),
                    "weekday": dt_local.weekday(),
                    "channel": "ONLINE",
                }
            )

    if not rows:
        return pd.DataFrame(
            columns=[
                "sale_date",
                "product_id",
                "product_name",
                "category_id",
                "category_name",
                "units",
                "revenue",
                "weekday",
                "channel",
            ]
        )
    return pd.DataFrame(rows)


def get_monthly_seasonality(
    db: Session,
    shop_id: int,
    *,
    months: int = 24,
    include_demo: bool = False,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    today = today_in_store_tz(now)
    # Go back `months` calendar months (approx 31*months clamped to first of month)
    start_year = today.year
    start_month = today.month - (months - 1)
    while start_month <= 0:
        start_month += 12
        start_year -= 1
    date_from = date(start_year, start_month, 1)

    df = load_daily_product_sales_df(db, shop_id, date_from, today, include_demo=include_demo)
    if df.empty:
        return {
            "date_from": date_from.isoformat(),
            "date_to": today.isoformat(),
            "months": months,
            "by_month": [],
            "by_category": [],
            "heatmap": [],
            "top_products": [],
        }

    df["ym"] = df["sale_date"].apply(lambda d: f"{d.year}-{d.month:02d}")
    df["month_num"] = df["sale_date"].apply(lambda d: d.month)

    month_totals = (
        df.groupby("ym", as_index=False)
        .agg(units=("units", "sum"), revenue=("revenue", "sum"))
        .sort_values("ym")
    )
    by_month = [
        {"month": str(r.ym), "units": int(r.units), "revenue": round(float(r.revenue), 2)}
        for r in month_totals.itertuples(index=False)
    ]

    # Category seasonal index heatmap (month 1..12)
    cat_month = df.groupby(["category_id", "category_name", "month_num"], as_index=False).agg(
        units=("units", "sum"), revenue=("revenue", "sum")
    )
    # Average per calendar month across distinct years observed
    df["year"] = df["sale_date"].apply(lambda d: d.year)
    months_observed = (
        df.groupby("month_num")["year"].nunique().to_dict()
    )
    cat_totals = df.groupby(["category_id", "category_name"], as_index=False).agg(
        total_units=("units", "sum"), total_revenue=("revenue", "sum")
    )
    heatmap_rows: list[dict[str, Any]] = []
    by_category: list[dict[str, Any]] = []
    for c_row in cat_totals.sort_values("total_revenue", ascending=False).itertuples(index=False):
        cid = int(c_row.category_id)
        cname = str(c_row.category_name)
        sub = cat_month[cat_month["category_id"] == cid]
        avg_per_month: dict[int, float] = {}
        for m in range(1, 13):
            m_sub = sub[sub["month_num"] == m]
            raw_units = float(m_sub["units"].sum()) if not m_sub.empty else 0.0
            denom = max(1, int(months_observed.get(m, 1)))
            avg_per_month[m] = raw_units / denom
        overall_avg = sum(avg_per_month.values()) / 12.0 if avg_per_month else 0.0
        indices: dict[str, float] = {}
        for m in range(1, 13):
            idx_val = round(avg_per_month[m] / overall_avg, 2) if overall_avg > 0 else 0.0
            indices[str(m)] = idx_val
            heatmap_rows.append(
                {
                    "category_id": cid,
                    "category_name": cname,
                    "month": m,
                    "avg_units": round(avg_per_month[m], 1),
                    "seasonal_index": idx_val,
                }
            )
        ranked = sorted(range(1, 13), key=lambda m: indices[str(m)], reverse=True)
        by_category.append(
            {
                "category_id": cid,
                "category_name": cname,
                "total_units": int(c_row.total_units),
                "total_revenue": round(float(c_row.total_revenue), 2),
                "indices": indices,
                "strongest_months": ranked[:3],
                "weakest_months": list(reversed(ranked[-3:])),
            }
        )

    # Top 12 products monthly series
    prod_totals = (
        df.groupby(["product_id", "product_name"], as_index=False)
        .agg(total_units=("units", "sum"), total_revenue=("revenue", "sum"))
        .sort_values("total_units", ascending=False)
        .head(12)
    )
    ym_labels = sorted(df["ym"].unique().tolist())
    top_products: list[dict[str, Any]] = []
    for p_row in prod_totals.itertuples(index=False):
        pid = int(p_row.product_id)
        p_df = df[df["product_id"] == pid].groupby("ym", as_index=False).agg(
            units=("units", "sum"), revenue=("revenue", "sum")
        )
        p_map = {str(r.ym): (int(r.units), round(float(r.revenue), 2)) for r in p_df.itertuples(index=False)}
        top_products.append(
            {
                "product_id": pid,
                "product_name": str(p_row.product_name),
                "total_units": int(p_row.total_units),
                "series": [
                    {"month": ym, "units": p_map.get(ym, (0, 0.0))[0], "revenue": p_map.get(ym, (0, 0.0))[1]}
                    for ym in ym_labels
                ],
            }
        )

    return {
        "date_from": date_from.isoformat(),
        "date_to": today.isoformat(),
        "months": months,
        "by_month": by_month,
        "by_category": by_category,
        "heatmap": heatmap_rows,
        "top_products": top_products,
    }


def get_customer_analytics(
    db: Session,
    shop_id: int,
    customer_id: int,
    *,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Private analytics for a single logged-in customer (strictly their own orders)."""
    today = today_in_store_tz(now)
    tz = store_tz()
    start_year = today.year
    start_month = today.month - 11
    while start_month <= 0:
        start_month += 12
        start_year -= 1
    first_month_date = date(start_year, start_month, 1)

    orders = db.scalars(
        select(Order)
        .options(
            joinedload(Order.items).joinedload(OrderItem.product).joinedload(Product.category),
            joinedload(Order.items).joinedload(OrderItem.product).joinedload(Product.inventory),
        )
        .where(
            Order.shop_id == shop_id,
            Order.customer_id == customer_id,
            Order.is_demo.is_(False),
        )
        .order_by(Order.placed_at.desc())
    ).unique().all()

    # Build 12 month buckets
    month_buckets: dict[str, dict[str, Any]] = {}
    y, m = start_year, start_month
    for _ in range(12):
        key = f"{y}-{m:02d}"
        month_buckets[key] = {
            "month": key,
            "label": date(y, m, 1).strftime("%b %y"),
            "spending": 0.0,
            "orders": 0,
        }
        m += 1
        if m > 12:
            m = 1
            y += 1

    status_counts: dict[str, int] = {}
    cat_spend: dict[str, float] = {}
    prod_counts: dict[int, dict[str, Any]] = {}
    total_spent = 0.0

    counted_statuses = {
        OrderStatus.CONFIRMED,
        OrderStatus.PACKING,
        OrderStatus.PACKED,
        OrderStatus.SHIPPED,
        OrderStatus.OUT_FOR_DELIVERY,
        OrderStatus.READY_FOR_PICKUP,
        OrderStatus.DELIVERED,
        OrderStatus.COMPLETED,
    }

    for order in orders:
        st_key = order.status.value
        status_counts[st_key] = status_counts.get(st_key, 0) + 1
        if order.status not in counted_statuses:
            continue

        amt = float(order.total_amount)
        total_spent += amt
        local_dt = order.placed_at.astimezone(tz)
        ym = f"{local_dt.year}-{local_dt.month:02d}"
        if ym in month_buckets:
            month_buckets[ym]["spending"] = round(month_buckets[ym]["spending"] + amt, 2)
            month_buckets[ym]["orders"] += 1

        for item in order.items:
            p = item.product
            cname = p.category.name if p and p.category else "Other"
            cat_spend[cname] = round(cat_spend.get(cname, 0.0) + float(item.line_total), 2)
            if p is not None:
                sellable = compute_sellable(p.inventory) if p.is_active and p.status == ProductStatus.ACTIVE else 0
                entry = prod_counts.get(p.id)
                if entry is None:
                    prod_counts[p.id] = {
                        "product_id": p.id,
                        "product_name": p.name,
                        "category_name": cname,
                        "image_url": p.image_url,
                        "price": str(q_money(p.price)),
                        "unit": p.unit,
                        "times_bought": int(item.quantity),
                        "in_stock": sellable > 0,
                    }
                else:
                    entry["times_bought"] += int(item.quantity)

    cat_total = sum(cat_spend.values())
    category_spending = [
        {
            "category_name": cname,
            "amount": round(amt, 2),
            "share_pct": round((amt / cat_total) * 100.0, 1) if cat_total > 0 else 0.0,
        }
        for cname, amt in sorted(cat_spend.items(), key=lambda kv: kv[1], reverse=True)
    ]

    most_bought = sorted(
        prod_counts.values(),
        key=lambda x: x["times_bought"],
        reverse=True,
    )[:8]

    return {
        "total_orders": len(orders),
        "total_spent": round(total_spent, 2),
        "monthly_spending": list(month_buckets.values()),
        "category_spending": category_spending,
        "most_bought": most_bought,
        "status_counts": status_counts,
        "since": first_month_date.isoformat(),
    }
