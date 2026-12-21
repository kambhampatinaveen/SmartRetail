"""AI Intelligence service powered by the pre-trained XGBoost demand model (.joblib).

Design & safety rules:
- Loads `backend/ai_data/smartretail_demand_model.joblib` ONCE (never retrains).
- Uses recursive day-by-day forecasting with exact features (lags 1/7/14/28,
  rolling means 7/14/28, date fields with Monday=0, is_promotion=0,
  festival_or_event="None", and season mapped by month).
- Analyses sample history strictly as of its latest date (2025-12-31) and
  labels all outputs "Demo based on sample data".
- NEVER orders stock, modifies inventory, sends emails, or leaks API keys.
- Reuses existing `sales`, `products`, `inventory`, `alerts`, and `llm_client`.
"""

from __future__ import annotations

import ctypes
import math
import threading
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional

import joblib
import numpy as np
import pandas as pd
import xgboost as xgb
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.analytics import Alert
from app.models.catalog import Product
from app.models.enums import AlertSeverity, AlertType, ProductStatus
from app.models.inventory import Inventory
from app.services.llm_client import generate_narrative, get_llm_status
from app.services.sales_query import query_unified_sales, today_in_store_tz

AI_DATA_DIR = Path(__file__).resolve().parents[2] / "ai_data"
MODEL_PATH = AI_DATA_DIR / "smartretail_demand_model.joblib"
HISTORY_CSV_PATH = AI_DATA_DIR / "smartretail_sales_history.csv"
FORECAST_REF_CSV_PATH = AI_DATA_DIR / "smartretail_forecast_30d.csv"

DEMO_LABEL = "Demo based on sample data"
MODEL_SCORES = {
    "mae": 3.99,
    "rmse": 5.77,
    "wape": 18.81,
    "wape_display": "18.81%",
}
SEASON_MAP = {
    12: "Winter",
    1: "Winter",
    2: "Winter",
    3: "Summer",
    4: "Summer",
    5: "Summer",
    6: "Summer",
    7: "Monsoon",
    8: "Monsoon",
    9: "Monsoon",
    10: "Post-Monsoon",
    11: "Post-Monsoon",
}
NON_FESTIVAL_LABELS = {"Summer", "Monsoon", "Winter", "Post-Monsoon", "None", ""}

_LOCK = threading.Lock()
_CACHED_BUNDLE: Optional[dict[str, Any]] = None
_CACHED_HISTORY: Optional[pd.DataFrame] = None
_CACHED_FORECAST_30D: Optional[pd.DataFrame] = None
_SETSTATE_PATCHED = False


def _ensure_xgb_compat_patch() -> None:
    """Surgical compat shim so XGBoost 3.4.1 on Windows loads the pickled UBJSON Model slice."""
    global _SETSTATE_PATCHED
    if _SETSTATE_PATCHED:
        return
    orig_setstate = xgb.core.Booster.__setstate__

    def _compat_setstate(self, state):  # type: ignore[no-untyped-def]
        try:
            orig_setstate(self, state)
        except xgb.core.XGBoostError:
            h = state.get("handle") if isinstance(state, dict) else None
            if not isinstance(h, (bytes, bytearray)):
                raise
            raw = bytes(h)
            m_idx = raw.find(b"\x05Model{")
            if m_idx == -1:
                raise
            m_bytes = raw[m_idx + 6 : -1]
            handle = ctypes.c_void_p()
            xgb.core._check_call(xgb.core._LIB.XGBoosterCreate(None, 0, ctypes.byref(handle)))
            mbuf = (ctypes.c_char * len(m_bytes)).from_buffer_copy(m_bytes)
            xgb.core._check_call(
                xgb.core._LIB.XGBoosterLoadModelFromBuffer(
                    handle, mbuf, ctypes.c_size_t(len(m_bytes))
                )
            )
            self.handle = handle

    xgb.core.Booster.__setstate__ = _compat_setstate  # type: ignore[method-assign]
    _SETSTATE_PATCHED = True


def _get_model_bundle() -> dict[str, Any]:
    global _CACHED_BUNDLE
    with _LOCK:
        if _CACHED_BUNDLE is None:
            _ensure_xgb_compat_patch()
            _CACHED_BUNDLE = joblib.load(MODEL_PATH)
        return _CACHED_BUNDLE


def _get_history_df() -> pd.DataFrame:
    global _CACHED_HISTORY
    with _LOCK:
        if _CACHED_HISTORY is None:
            df = pd.read_csv(HISTORY_CSV_PATH)
            df["date"] = pd.to_datetime(df["date"])
            df["product_id"] = df["product_id"].astype(str).str.strip().str.upper()
            _CACHED_HISTORY = df.sort_values(["product_id", "date"]).reset_index(drop=True)
        return _CACHED_HISTORY


def get_analysis_as_of() -> str:
    df = _get_history_df()
    return df["date"].max().strftime("%Y-%m-%d")


def _get_forecast_30d_df() -> pd.DataFrame:
    """Run recursive 30-day forecast ONCE using the pre-trained model and cache in memory."""
    global _CACHED_BUNDLE, _CACHED_HISTORY, _CACHED_FORECAST_30D
    with _LOCK:
        if _CACHED_FORECAST_30D is not None:
            return _CACHED_FORECAST_30D

        bundle = _CACHED_BUNDLE
        if bundle is None:
            _ensure_xgb_compat_patch()
            bundle = joblib.load(MODEL_PATH)
            _CACHED_BUNDLE = bundle

        model = bundle["model"]
        feature_cols: list[str] = list(bundle["feature_columns"])
        hist = _CACHED_HISTORY
        if hist is None:
            df = pd.read_csv(HISTORY_CSV_PATH)
            df["date"] = pd.to_datetime(df["date"])
            df["product_id"] = df["product_id"].astype(str).str.strip().str.upper()
            hist = df.sort_values(["product_id", "date"]).reset_index(drop=True)
            _CACHED_HISTORY = hist

        last_date = hist["date"].max()
        meta = (
            hist.groupby("product_id", as_index=False)
            .last()[["product_id", "product_name", "category", "supplier_lead_time_days"]]
            .sort_values("product_id")
            .to_dict(orient="records")
        )

        series: dict[str, list[float]] = {}
        for pid, grp in hist.groupby("product_id"):
            series[str(pid)] = list(grp["units_sold"].astype(float).values[-60:])

        rows_out: list[dict[str, Any]] = []
        for step in range(1, 31):
            dt = last_date + timedelta(days=step)
            dow = dt.weekday()  # Monday=0
            feat_rows: list[dict[str, Any]] = []
            for m in meta:
                vals = series[m["product_id"]]
                feat_rows.append(
                    {
                        "day_of_week": dow,
                        "month": dt.month,
                        "day_of_year": dt.timetuple().tm_yday,
                        "is_weekend": 1 if dow >= 5 else 0,
                        "is_promotion": 0,
                        "supplier_lead_time_days": int(m["supplier_lead_time_days"]),
                        "lag_1": vals[-1],
                        "lag_7": vals[-7],
                        "lag_14": vals[-14],
                        "lag_28": vals[-28],
                        "rolling_mean_7": float(np.mean(vals[-7:])),
                        "rolling_mean_14": float(np.mean(vals[-14:])),
                        "rolling_mean_28": float(np.mean(vals[-28:])),
                        "product_id": m["product_id"],
                        "product_name": m["product_name"],
                        "category": m["category"],
                        "season": SEASON_MAP[dt.month],
                        "festival_or_event": "None",
                    }
                )
            X = pd.DataFrame(feat_rows)[feature_cols]
            yhat = np.maximum(0.0, model.predict(X))
            for m, pred_val in zip(meta, yhat):
                val_f = float(pred_val)
                series[m["product_id"]].append(val_f)
                rows_out.append(
                    {
                        "date": dt.strftime("%Y-%m-%d"),
                        "product_id": m["product_id"],
                        "product_name": m["product_name"],
                        "category": m["category"],
                        "supplier_lead_time_days": int(m["supplier_lead_time_days"]),
                        "predicted_units_sold": round(val_f, 2),
                    }
                )

        _CACHED_FORECAST_30D = pd.DataFrame(rows_out)
        return _CACHED_FORECAST_30D


def verify_predictions_against_csv() -> dict[str, Any]:
    """Verify live recursive predictions match the attached 30-day forecast CSV within 0.01."""
    pred_df = _get_forecast_30d_df()
    if not FORECAST_REF_CSV_PATH.is_file():
        return {"available": False, "reason": "Reference forecast CSV not found."}
    ref_df = pd.read_csv(FORECAST_REF_CSV_PATH)
    merged = ref_df.merge(
        pred_df[["date", "product_id", "predicted_units_sold"]],
        on=["date", "product_id"],
        suffixes=("_csv", "_model"),
        how="outer",
    )
    merged["abs_diff"] = (
        merged["predicted_units_sold_csv"] - merged["predicted_units_sold_model"]
    ).abs()
    max_diff = float(merged["abs_diff"].max())
    within = int((merged["abs_diff"] <= 0.01).sum())
    return {
        "available": True,
        "total_rows": int(len(merged)),
        "within_0_01": within,
        "max_abs_diff": round(max_diff, 6),
        "mean_abs_diff": round(float(merged["abs_diff"].mean()), 6),
        "passed": within == len(merged) and max_diff <= 0.01,
    }


def _live_stock_by_sku(db: Session, shop_id: int) -> dict[str, tuple[Optional[int], int]]:
    """Map product SKU (e.g. SRF001) -> (db_product_id, sellable_stock)."""
    rows = db.execute(
        select(Product.sku, Product.id, Inventory.available_quantity, Inventory.reserved_quantity)
        .outerjoin(Inventory, Inventory.product_id == Product.id)
        .where(Product.shop_id == shop_id, Product.sku.is_not(None))
    ).all()
    out: dict[str, tuple[Optional[int], int]] = {}
    for sku, pid, avail, resv in rows:
        key = str(sku).strip().upper()
        sellable = max(0, int(avail or 0) - int(resv or 0))
        out[key] = (int(pid), sellable)
    return out


def compute_reorder_suggestions(
    db: Session,
    shop_id: int,
    *,
    safety_buffer_pct: float = 25.0,
) -> dict[str, Any]:
    """Compute reorder advice: demand during lead time + safety stock - current stock (min 0)."""
    fc = _get_forecast_30d_df()
    stock_map = _live_stock_by_sku(db, shop_id)
    buf_ratio = max(0.0, min(1.0, float(safety_buffer_pct) / 100.0))

    items: list[dict[str, Any]] = []
    for sku, grp in fc.sort_values("date").groupby("product_id", sort=True):
        lead_days = max(1, int(grp["supplier_lead_time_days"].iloc[0]))
        lead_slice = grp.head(lead_days)
        demand_lead_time = float(lead_slice["predicted_units_sold"].sum())
        safety_stock = int(math.ceil(demand_lead_time * buf_ratio))
        db_pid, current_stock = stock_map.get(str(sku), (None, 0))
        raw_needed = demand_lead_time + safety_stock - current_stock
        suggested_qty = max(0, int(math.ceil(raw_needed)))
        avg_daily = float(lead_slice["predicted_units_sold"].mean())
        days_of_cover = round(current_stock / avg_daily, 1) if avg_daily > 0 else 999.0

        name = str(grp["product_name"].iloc[0])
        cat = str(grp["category"].iloc[0])
        if suggested_qty > 0:
            reason = (
                f"Forecast demand for {lead_days}-day lead time is {demand_lead_time:.1f} units "
                f"+ {safety_stock} safety stock ({safety_buffer_pct:.0f}%) "
                f"- {current_stock} in stock = {suggested_qty} units to reorder."
            )
            priority = "HIGH" if current_stock == 0 or days_of_cover < max(2, lead_days * 0.5) else "MEDIUM"
        else:
            reason = (
                f"Stock ({current_stock}) covers {lead_days}-day demand ({demand_lead_time:.1f}) "
                f"+ {safety_stock} safety stock ({days_of_cover} days cover). No reorder needed."
            )
            priority = "OK"

        items.append(
            {
                "product_code": str(sku),
                "db_product_id": db_pid,
                "product_name": name,
                "category": cat,
                "supplier_lead_time_days": lead_days,
                "avg_daily_forecast": round(avg_daily, 2),
                "demand_during_lead_time": round(demand_lead_time, 2),
                "safety_stock": safety_stock,
                "current_stock": current_stock,
                "days_of_cover": days_of_cover,
                "suggested_reorder_qty": suggested_qty,
                "priority": priority,
                "reason": reason,
            }
        )

    items.sort(key=lambda x: (-int(x["suggested_reorder_qty"] > 0), -x["suggested_reorder_qty"], x["product_code"]))
    return {
        "label": DEMO_LABEL,
        "analysis_as_of": get_analysis_as_of(),
        "safety_buffer_pct": safety_buffer_pct,
        "formula": "max(0, ceil(demand_during_lead_time + safety_stock - current_stock))",
        "needs_reorder_count": sum(1 for i in items if i["suggested_reorder_qty"] > 0),
        "total_products": len(items),
        "items": items,
    }


def compute_forecasts(
    *,
    days: int = 7,
    product_id: Optional[str] = None,
) -> dict[str, Any]:
    """Return 7-day or 30-day predictions plus last 30 days of historical actuals for charts."""
    horizon = 30 if int(days) >= 30 else 7
    fc = _get_forecast_30d_df()
    hist = _get_history_df()
    last_date = hist["date"].max()
    hist_start = last_date - timedelta(days=29)

    sku = product_id.strip().upper() if product_id and product_id.strip() and product_id.strip().upper() != "ALL" else None
    fc_sub = fc.sort_values(["product_id", "date"])
    if sku:
        fc_sub = fc_sub[fc_sub["product_id"] == sku]
        hist_sub = hist[(hist["product_id"] == sku) & (hist["date"] >= hist_start)]
    else:
        hist_sub = hist[hist["date"] >= hist_start]

    fc_dates = sorted(fc["date"].unique())[:horizon]
    fc_sub = fc_sub[fc_sub["date"].isin(fc_dates)]

    # Chart series: historical daily sum (actual) followed by forecasted daily sum (predicted)
    chart_series: list[dict[str, Any]] = []
    hist_daily = hist_sub.groupby("date")["units_sold"].sum().sort_index()
    for dt, val in hist_daily.items():
        chart_series.append(
            {
                "date": dt.strftime("%Y-%m-%d"),
                "actual": round(float(val), 2),
                "predicted": None,
            }
        )
    fc_daily = fc_sub.groupby("date")["predicted_units_sold"].sum().sort_index()
    for dt_str, val in fc_daily.items():
        chart_series.append(
            {
                "date": str(dt_str),
                "actual": None,
                "predicted": round(float(val), 2),
            }
        )

    products_list = (
        hist[["product_id", "product_name", "category"]]
        .drop_duplicates()
        .sort_values("product_id")
        .to_dict(orient="records")
    )

    table_rows = fc_sub.sort_values(["date", "product_id"]).to_dict(orient="records")
    return {
        "label": DEMO_LABEL,
        "analysis_as_of": get_analysis_as_of(),
        "days": horizon,
        "selected_product": sku or "ALL",
        "total_predicted_units": round(float(fc_sub["predicted_units_sold"].sum()), 2),
        "avg_daily_predicted": round(float(fc_daily.mean()) if len(fc_daily) else 0.0, 2),
        "products": products_list,
        "chart": chart_series,
        "rows": table_rows,
    }


def compute_sales_calendar() -> dict[str, Any]:
    """Past festival sales calendar strictly from 2023-2025 CSV (NO guessed future dates)."""
    hist = _get_history_df().copy()
    hist["fest_clean"] = hist["festival_or_event"].fillna("").astype(str).str.strip()
    hist["year"] = hist["date"].dt.year

    baseline_rows = hist[hist["fest_clean"].isin(NON_FESTIVAL_LABELS)]
    baseline_daily_total = float(
        baseline_rows.groupby("date")["units_sold"].sum().mean()
    ) if len(baseline_rows) else 1.0

    fest_rows = hist[~hist["fest_clean"].isin(NON_FESTIVAL_LABELS)]
    events: list[dict[str, Any]] = []
    for fname, grp in fest_rows.groupby("fest_clean"):
        total_units = int(grp["units_sold"].sum())
        num_days = int(grp["date"].nunique())
        avg_daily_store = total_units / num_days if num_days else 0.0
        uplift = round(avg_daily_store / baseline_daily_total, 2) if baseline_daily_total > 0 else 1.0

        year_windows = []
        for yr, ygrp in grp.groupby("year"):
            year_windows.append(
                {
                    "year": int(yr),
                    "start_date": ygrp["date"].min().strftime("%Y-%m-%d"),
                    "end_date": ygrp["date"].max().strftime("%Y-%m-%d"),
                    "days": int(ygrp["date"].nunique()),
                    "units_sold": int(ygrp["units_sold"].sum()),
                }
            )
        year_windows.sort(key=lambda w: w["year"])

        top_prods = (
            grp.groupby(["product_id", "product_name", "category"], as_index=False)["units_sold"]
            .sum()
            .sort_values("units_sold", ascending=False)
            .head(5)
            .to_dict(orient="records")
        )
        events.append(
            {
                "festival_name": str(fname),
                "total_units_2023_2025": total_units,
                "observed_days": num_days,
                "avg_daily_units": round(avg_daily_store, 1),
                "baseline_daily_units": round(baseline_daily_total, 1),
                "uplift_multiplier": uplift,
                "observed_windows": year_windows,
                "top_products": top_prods,
            }
        )

    # Sort chronologically by earliest month-day in 2025 window
    events.sort(key=lambda e: e["observed_windows"][-1]["start_date"][5:] if e["observed_windows"] else "99-99")
    return {
        "label": DEMO_LABEL,
        "analysis_as_of": get_analysis_as_of(),
        "note": "Observed from 2023–2025 past sales only. Future festival dates are not guessed.",
        "baseline_daily_store_units": round(baseline_daily_total, 1),
        "events": events,
    }


def _build_alerts_list(
    reorder_data: dict[str, Any],
    fc_7d: pd.DataFrame,
    hist: pd.DataFrame,
) -> list[dict[str, Any]]:
    alerts: list[dict[str, Any]] = []
    # 1. Reorder alerts (high priority first)
    for item in reorder_data["items"]:
        if item["suggested_reorder_qty"] > 0 and item["priority"] == "HIGH":
            alerts.append(
                {
                    "key": f"ai_reorder_{item['product_code']}",
                    "severity": "critical" if item["current_stock"] == 0 else "warning",
                    "type": "REORDER",
                    "title": f"Reorder alert: {item['product_name']} ({item['product_code']})",
                    "message": item["reason"],
                    "product_code": item["product_code"],
                    "suggested_qty": item["suggested_reorder_qty"],
                }
            )
    # 2. Top rising demand alerts vs prior 7-day average
    last_date = hist["date"].max()
    recent_7 = hist[hist["date"] > last_date - timedelta(days=7)]
    prior_avg = recent_7.groupby("product_id")["units_sold"].mean().to_dict()
    fc_avg = fc_7d.groupby(["product_id", "product_name"], as_index=False)["predicted_units_sold"].mean()
    for row in fc_avg.itertuples(index=False):
        prev = float(prior_avg.get(row.product_id, 0.0))
        if prev > 0 and row.predicted_units_sold >= prev * 1.25:
            pct = round(((row.predicted_units_sold - prev) / prev) * 100, 1)
            alerts.append(
                {
                    "key": f"ai_demand_spike_{row.product_id}",
                    "severity": "info",
                    "type": "DEMAND_UP",
                    "title": f"Rising demand: {row.product_name} (+{pct}%)",
                    "message": (
                        f"Predicted 7-day average is {row.predicted_units_sold:.1f} units/day "
                        f"vs {prev:.1f} units/day in the last 7 days of history."
                    ),
                    "product_code": str(row.product_id),
                    "suggested_qty": None,
                }
            )
    # 3. Historical stockout risk products
    if "stockout_flag" in hist.columns:
        so_counts = hist.groupby(["product_id", "product_name"], as_index=False)["stockout_flag"].sum()
        so_top = so_counts[so_counts["stockout_flag"] > 0].sort_values("stockout_flag", ascending=False).head(3)
        for row in so_top.itertuples(index=False):
            alerts.append(
                {
                    "key": f"ai_stockout_hist_{row.product_id}",
                    "severity": "warning",
                    "type": "STOCKOUT_HISTORY",
                    "title": f"Past stockout risk: {row.product_name}",
                    "message": (
                        f"{row.product_name} recorded {int(row.stockout_flag)} stockout days "
                        f"in 2023–2025 sample history. Keep safety stock ready."
                    ),
                    "product_code": str(row.product_id),
                    "suggested_qty": None,
                }
            )
    return alerts


def compute_summary(db: Session, shop_id: int) -> dict[str, Any]:
    hist = _get_history_df()
    fc = _get_forecast_30d_df()
    fc_dates_7 = sorted(fc["date"].unique())[:7]
    fc_7 = fc[fc["date"].isin(fc_dates_7)]
    reorder_data = compute_reorder_suggestions(db, shop_id)
    alerts = _build_alerts_list(reorder_data, fc_7, hist)

    top_7d = (
        fc_7.groupby(["product_id", "product_name", "category"], as_index=False)["predicted_units_sold"]
        .sum()
        .sort_values("predicted_units_sold", ascending=False)
        .head(8)
    )
    top_7d_list = [
        {
            "product_id": str(r.product_id),
            "product_name": str(r.product_name),
            "category": str(r.category),
            "predicted_units_7d": round(float(r.predicted_units_sold), 2),
        }
        for r in top_7d.itertuples(index=False)
    ]

    # Real today's sales kept strictly SEPARATE (exclude is_demo=True!)
    today_real = query_unified_sales(
        db,
        shop_id,
        date_from=today_in_store_tz(),
        date_to=today_in_store_tz(),
        include_demo=False,
    )

    return {
        "label": DEMO_LABEL,
        "analysis_as_of": get_analysis_as_of(),
        "model_scores": MODEL_SCORES,
        "llm_status": get_llm_status(),
        "history_stats": {
            "date_from": hist["date"].min().strftime("%Y-%m-%d"),
            "date_to": hist["date"].max().strftime("%Y-%m-%d"),
            "days": int(hist["date"].nunique()),
            "products": int(hist["product_id"].nunique()),
            "total_units_sold": int(hist["units_sold"].sum()),
        },
        "forecast_stats": {
            "next_7_days_units": round(float(fc_7["predicted_units_sold"].sum()), 2),
            "next_30_days_units": round(float(fc["predicted_units_sold"].sum()), 2),
            "forecast_start": fc["date"].min(),
            "forecast_end": fc["date"].max(),
        },
        "reorder_needed_count": reorder_data["needs_reorder_count"],
        "alerts_count": len(alerts),
        "alerts": alerts[:15],
        "top_forecast_7d": top_7d_list,
        "real_today_sales": {
            "date": today_in_store_tz().isoformat(),
            "total_amount": float(today_real.combined_total),
            "bills_and_orders": today_real.combined_count,
            "items_sold": today_real.combined_items_count,
        },
    }


def sync_ai_notifications(db: Session, shop_id: int) -> dict[str, Any]:
    """Persist AI Intelligence alerts into existing `alerts` table WITHOUT duplicates."""
    hist = _get_history_df()
    fc = _get_forecast_30d_df()
    fc_7 = fc[fc["date"].isin(sorted(fc["date"].unique())[:7])]
    reorder_data = compute_reorder_suggestions(db, shop_id)
    candidates = _build_alerts_list(reorder_data, fc_7, hist)

    existing_titles = set(
        db.scalars(
            select(Alert.title).where(
                Alert.shop_id == shop_id,
                Alert.is_resolved.is_(False),
            )
        ).all()
    )
    prod_id_map = {
        str(sku).strip().upper(): int(pid)
        for sku, pid in db.execute(
            select(Product.sku, Product.id).where(Product.shop_id == shop_id, Product.sku.is_not(None))
        ).all()
    }

    created = 0
    for c in candidates:
        title = c["title"]
        if title in existing_titles:
            continue
        sev = (
            AlertSeverity.CRITICAL
            if c["severity"] == "critical"
            else AlertSeverity.WARNING
            if c["severity"] == "warning"
            else AlertSeverity.INFO
        )
        db.add(
            Alert(
                shop_id=shop_id,
                product_id=prod_id_map.get(c["product_code"]),
                alert_type=AlertType.ANOMALY if c["type"] == "DEMAND_UP" else AlertType.LOW_STOCK,
                severity=sev,
                title=title,
                message=f"[{DEMO_LABEL}] {c['message']}",
                is_read=False,
                is_resolved=False,
            )
        )
        existing_titles.add(title)
        created += 1

    if created:
        db.commit()
    return list_ai_notifications(db, shop_id, created_count=created)


def list_ai_notifications(
    db: Session,
    shop_id: int,
    *,
    created_count: Optional[int] = None,
) -> dict[str, Any]:
    rows = db.scalars(
        select(Alert)
        .where(
            Alert.shop_id == shop_id,
            Alert.message.like(f"%[{DEMO_LABEL}]%"),
        )
        .order_by(Alert.is_resolved.asc(), Alert.created_at.desc(), Alert.id.desc())
        .limit(50)
    ).all()
    return {
        "label": DEMO_LABEL,
        "created": created_count,
        "total": len(rows),
        "unread_count": sum(1 for r in rows if not r.is_read and not r.is_resolved),
        "items": [
            {
                "id": r.id,
                "title": r.title,
                "message": r.message,
                "severity": r.severity.value,
                "alert_type": r.alert_type.value,
                "is_read": r.is_read,
                "is_resolved": r.is_resolved,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
    }


def answer_chatbot_question(db: Session, shop_id: int, question: str) -> dict[str, Any]:
    """Grounded manager Q&A using ONLY real DB data and verified model forecast data."""
    q_low = question.strip().lower()
    hist = _get_history_df()
    fc = _get_forecast_30d_df()
    fc_7 = fc[fc["date"].isin(sorted(fc["date"].unique())[:7])]
    reorder = compute_reorder_suggestions(db, shop_id)
    cal = compute_sales_calendar()

    facts: dict[str, Any] = {
        "label": DEMO_LABEL,
        "analysis_as_of": get_analysis_as_of(),
        "question": question.strip(),
    }
    lines: list[str] = []

    # 1. Specific product match (by SRF code or name)
    matched_prod = None
    for row in hist[["product_id", "product_name", "category"]].drop_duplicates().itertuples(index=False):
        if str(row.product_id).lower() in q_low or str(row.product_name).lower() in q_low:
            matched_prod = row
            break

    # 2. Intent routing
    if matched_prod is not None:
        pid = str(matched_prod.product_id)
        pname = str(matched_prod.product_name)
        p7 = round(float(fc_7[fc_7["product_id"] == pid]["predicted_units_sold"].sum()), 2)
        p30 = round(float(fc[fc["product_id"] == pid]["predicted_units_sold"].sum()), 2)
        hist_total = int(hist[hist["product_id"] == pid]["units_sold"].sum())
        r_item = next((x for x in reorder["items"] if x["product_code"] == pid), None)
        facts["product"] = {
            "product_id": pid,
            "product_name": pname,
            "history_total_units_2023_2025": hist_total,
            "forecast_7d_units": p7,
            "forecast_30d_units": p30,
            "current_stock": r_item["current_stock"] if r_item else 0,
            "lead_time_days": r_item["supplier_lead_time_days"] if r_item else 0,
            "suggested_reorder_qty": r_item["suggested_reorder_qty"] if r_item else 0,
        }
        lines.append(
            f"{pname} ({pid}): forecasted {p7} units in the next 7 days and {p30} units in the next 30 days "
            f"(2023–2025 total: {hist_total} units)."
        )
        if r_item:
            lines.append(r_item["reason"])

    elif "today" in q_low or "real sales" in q_low:
        today_real = query_unified_sales(
            db,
            shop_id,
            date_from=today_in_store_tz(),
            date_to=today_in_store_tz(),
            include_demo=False,
        )
        facts["real_today_sales"] = {
            "date": today_in_store_tz().isoformat(),
            "total_amount": float(today_real.combined_total),
            "bills_and_orders": today_real.combined_count,
            "items_sold": today_real.combined_items_count,
        }
        lines.append(
            f"Real sales today ({today_in_store_tz().isoformat()}, excluding imported sample data): "
            f"₹{float(today_real.combined_total):,.2f} across {today_real.combined_count} bill(s)/order(s) "
            f"and {today_real.combined_items_count} item(s)."
        )

    elif "reorder" in q_low or "stock" in q_low or "buy" in q_low or "order" in q_low:
        top_r = reorder["items"][:5]
        facts["reorder_top_5"] = top_r
        facts["needs_reorder_count"] = reorder["needs_reorder_count"]
        lines.append(
            f"{reorder['needs_reorder_count']} of {reorder['total_products']} sample products need reordering "
            f"(using {reorder['safety_buffer_pct']:.0f}% safety buffer)."
        )
        for it in top_r:
            lines.append(
                f"- {it['product_name']}: reorder {it['suggested_reorder_qty']} units "
                f"(stock {it['current_stock']}, {it['supplier_lead_time_days']}d demand {it['demand_during_lead_time']})."
            )

    elif any(ev["festival_name"].lower() in q_low for ev in cal["events"]) or "festival" in q_low:
        matched_ev = next(
            (ev for ev in cal["events"] if ev["festival_name"].lower() in q_low),
            None,
        )
        if matched_ev:
            facts["festival"] = matched_ev
            top_names = ", ".join(
                f"{p['product_name']} ({p['units_sold']} units)" for p in matched_ev["top_products"][:3]
            )
            lines.append(
                f"{matched_ev['festival_name']} (2023–2025 observed data): avg {matched_ev['avg_daily_units']} units/day "
                f"({matched_ev['uplift_multiplier']}x baseline). Top sellers: {top_names}."
            )
        else:
            facts["festivals"] = [
                {"name": e["festival_name"], "uplift": e["uplift_multiplier"], "avg_daily": e["avg_daily_units"]}
                for e in sorted(cal["events"], key=lambda x: -x["uplift_multiplier"])[:5]
            ]
            lines.append("Strongest past festival windows (2023–2025):")
            for e in facts["festivals"]:
                lines.append(f"- {e['name']}: {e['uplift']}x baseline ({e['avg_daily']} units/day).")

    elif "score" in q_low or "accuracy" in q_low or "mae" in q_low or "rmse" in q_low or "wape" in q_low or "model" in q_low:
        facts["model_scores"] = MODEL_SCORES
        lines.append(
            f"Model validation scores: MAE {MODEL_SCORES['mae']}, RMSE {MODEL_SCORES['rmse']}, "
            f"WAPE {MODEL_SCORES['wape_display']}."
        )

    else:
        # Default: top 5 forecasted products for the next 7 days + real today's sales summary
        horizon_df = fc if "30" in q_low or "month" in q_low else fc_7
        horizon_label = "30 days" if horizon_df is fc else "7 days"
        top_fc = (
            horizon_df.groupby(["product_id", "product_name"], as_index=False)["predicted_units_sold"]
            .sum()
            .sort_values("predicted_units_sold", ascending=False)
            .head(5)
        )
        facts["top_forecast"] = [
            {"product_id": str(r.product_id), "product_name": str(r.product_name), "units": round(float(r.predicted_units_sold), 2)}
            for r in top_fc.itertuples(index=False)
        ]
        lines.append(
            f"Top 5 forecasted products for the next {horizon_label} (as of {get_analysis_as_of()}, {DEMO_LABEL}):"
        )
        for item in facts["top_forecast"]:
            lines.append(f"- {item['product_name']}: {item['units']} units")

    template_text = "\n".join(lines)
    narrative, provider_used = generate_narrative(
        facts,
        template_text,
        system_prompt=(
            "You are Sai SmartRetail's manager assistant. Answer in 2 to 5 concise sentences "
            "using ONLY the numbers provided in the JSON facts. Never invent numbers, dates, or advice."
        ),
    )
    return {
        "question": question.strip(),
        "answer": narrative,
        "provider_used": provider_used,
        "label": DEMO_LABEL,
        "analysis_as_of": get_analysis_as_of(),
        "facts": facts,
    }
