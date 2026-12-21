"""Agent 1: Weekly Sales Analyst (advisory only).

Computes all metrics deterministically with Pandas from the shared sales rules.
Passes only aggregated product-level JSON (no customer PII) to the optional LLM.
Never modifies stock, prices, products, or orders.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import Any, Optional

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.agents.base import BaseAgent, register_agent
from app.agents.inventory_agent import compute_sellable
from app.models.analytics import AIRecommendation, AIReport, AgentRun, Alert
from app.models.enums import (
    AgentRunTrigger,
    AlertSeverity,
    AlertType,
    ConfidenceLevel,
    ProductStatus,
    RecommendationStatus,
    RecommendationType,
    ReportStatus,
)
from app.models.catalog import Product
from app.models.inventory import InventoryBatch
from app.services.analytics_service import load_daily_product_sales_df
from app.services.event_bus import schedule_event
from app.services.llm_client import generate_narrative
from app.services.sales_query import store_tz, today_in_store_tz


def last_full_week_bounds(now: Optional[datetime] = None) -> tuple[date, date]:
    """Return `(monday, sunday)` of the last completed Mon–Sun week in store timezone."""
    today = today_in_store_tz(now)
    this_monday = today - timedelta(days=today.weekday())
    last_sunday = this_monday - timedelta(days=1)
    last_monday = last_sunday - timedelta(days=6)
    return last_monday, last_sunday


def _build_template_narrative(facts: dict[str, Any]) -> str:
    if facts.get("low_data"):
        days_seen = facts.get("days_with_sales", 0)
        return (
            f"Only {days_seen} day(s) of sales data were found in the last 28 days, "
            f"which is not enough for a full 7-day weekly comparison yet. "
            f"Keep recording store and online sales and next week's report will show "
            f"top sellers, velocity, and restock suggestions. "
            f"No restocking quantities have been guessed."
        )

    parts: list[str] = []
    tot_units = facts["totals"]["units"]
    tot_rev = facts["totals"]["revenue"]
    wow = facts["totals"].get("wow_revenue_growth_pct")
    if wow is not None:
        direction = "up" if wow >= 0 else "down"
        parts.append(
            f"Last week your store sold {tot_units} units worth ₹{tot_rev:,.0f}, "
            f"{direction} {abs(wow):.1f}% compared with the week before."
        )
    else:
        parts.append(f"Last week your store sold {tot_units} units worth ₹{tot_rev:,.0f}.")

    top_u = facts.get("top_by_units") or []
    if top_u:
        leader = top_u[0]
        g = leader.get("wow_growth_pct")
        if g is not None:
            dir_w = "up" if g >= 0 else "down"
            parts.append(
                f"{leader['product_name']} was your best seller with {leader['units']} units, "
                f"{dir_w} {abs(g):.1f}% from last week."
            )
        else:
            parts.append(
                f"{leader['product_name']} was your best seller with {leader['units']} units."
            )

    stock_up = facts.get("stock_up") or []
    if stock_up:
        s0 = stock_up[0]
        doc = s0.get("days_of_cover")
        if doc is not None:
            parts.append(
                f"{s0['product_name']} may run out in {doc:.1f} days at the current speed; "
                f"consider adding {s0['suggested_quantity']} units."
            )
        else:
            parts.append(
                f"Consider adding {s0['suggested_quantity']} units of {s0['product_name']}."
            )
        if len(stock_up) > 1:
            parts.append(f"In total, {len(stock_up)} products need restocking.")
    else:
        parts.append("All active fast-moving products have healthy stock cover right now.")

    slow = facts.get("slow_movers") or []
    if slow:
        sl0 = slow[0]
        parts.append(
            f"{sl0['product_name']} is moving slowly; avoid reordering until stock clears."
        )

    pat = facts.get("day_pattern") or {}
    if pat.get("weekend_avg_units", 0) > 0 or pat.get("weekday_avg_units", 0) > 0:
        parts.append(
            f"Average daily sales were {pat['weekday_avg_units']:.1f} units on weekdays "
            f"and {pat['weekend_avg_units']:.1f} units on weekends."
        )

    return " ".join(parts[:6])


class WeeklySalesAgent(BaseAgent):
    agent_key = "weekly_sales"
    display_name = "Weekly Sales Analyst"
    description = (
        "Reviews last week's sales (Mon–Sun), highlights top sellers, flags items "
        "running low by days of cover, and spots slow movers."
    )
    default_schedule = {
        "type": "cron",
        "day_of_week": "mon",
        "hour": 9,
        "minute": 0,
    }
    default_params = {
        "target_cover_days": 10,
        "safety_buffer_pct": 15,
        "fast_growth_pct": 30,
        "sellout_watch_days": 3,
        "slow_cover_days": 60,
        "slow_no_sale_days": 14,
        "min_sales_for_confidence": 3,
    }

    def execute(
        self,
        db: Session,
        shop_id: int,
        *,
        trigger: AgentRunTrigger,
        now: datetime,
        params: dict[str, Any],
        include_demo: bool = False,
        run_record: AgentRun,
    ) -> tuple[str, dict[str, Any]]:
        period_start, period_end = last_full_week_bounds(now)
        prev_start = period_start - timedelta(days=7)
        prev_end = period_start - timedelta(days=1)
        avg28_start = period_end - timedelta(days=27)

        # Idempotency: skip duplicate SCHEDULE/EVENT reports for the exact same week
        if trigger != AgentRunTrigger.MANUAL:
            existing = db.scalar(
                select(AIReport).where(
                    AIReport.shop_id == shop_id,
                    AIReport.agent_key == self.agent_key,
                    AIReport.period_start == period_start,
                    AIReport.period_end == period_end,
                    AIReport.includes_demo.is_(include_demo),
                )
            )
            if existing is not None:
                return (
                    f"Weekly report for {period_start} to {period_end} already exists (report #{existing.id}).",
                    {"report_id": existing.id, "duplicate_skipped": True},
                )

        target_cover_days = max(1, int(params.get("target_cover_days", 10)))
        safety_buffer_pct = max(0.0, float(params.get("safety_buffer_pct", 15)))
        fast_growth_pct = float(params.get("fast_growth_pct", 30))
        sellout_watch_days = float(params.get("sellout_watch_days", 3))
        slow_cover_days = float(params.get("slow_cover_days", 60))
        slow_no_sale_days = int(params.get("slow_no_sale_days", 14))
        min_sales = max(1, int(params.get("min_sales_for_confidence", 3)))

        # Load active products + stock + earliest expiry batch
        prod_filters = [Product.shop_id == shop_id, Product.status == ProductStatus.ACTIVE]
        if not include_demo:
            prod_filters.append(Product.is_demo.is_(False))
        products = db.scalars(
            select(Product)
            .options(joinedload(Product.inventory), joinedload(Product.category))
            .where(*prod_filters)
        ).all()
        prod_map = {p.id: p for p in products}

        # Earliest future/active expiry per product
        expiry_rows = db.execute(
            select(
                InventoryBatch.product_id,
                func.min(InventoryBatch.expiry_date),
            )
            .where(
                InventoryBatch.shop_id == shop_id,
                InventoryBatch.quantity_remaining > 0,
                InventoryBatch.expiry_date.is_not(None),
            )
            .group_by(InventoryBatch.product_id)
        ).all()
        next_expiry_map: dict[int, date] = {int(pid): exp for pid, exp in expiry_rows if exp}

        # Load 28 days of sales + extra 60d lookback for days_since_last_sale
        lookback_start = period_end - timedelta(days=89)
        df_all = load_daily_product_sales_df(
            db, shop_id, lookback_start, period_end, include_demo=include_demo
        )

        # Last-sale date per product across lookback
        last_sale_map: dict[int, date] = {}
        if not df_all.empty:
            ls_df = df_all.groupby("product_id")["sale_date"].max()
            last_sale_map = {int(pid): d for pid, d in ls_df.items()}

        df_28 = (
            df_all[df_all["sale_date"] >= avg28_start]
            if not df_all.empty
            else pd.DataFrame(columns=df_all.columns)
        )
        df_wk = (
            df_28[df_28["sale_date"] >= period_start]
            if not df_28.empty
            else pd.DataFrame(columns=df_all.columns)
        )
        df_prev = (
            df_28[(df_28["sale_date"] >= prev_start) & (df_28["sale_date"] <= prev_end)]
            if not df_28.empty
            else pd.DataFrame(columns=df_all.columns)
        )

        days_with_sales = int(df_28["sale_date"].nunique()) if not df_28.empty else 0
        low_data = days_with_sales < 7 or df_wk.empty

        # Previous dismissed context for reference
        dismissed_notes = {
            int(r.product_id): r.dismiss_reason
            for r in db.scalars(
                select(AIRecommendation)
                .where(
                    AIRecommendation.shop_id == shop_id,
                    AIRecommendation.agent_key == self.agent_key,
                    AIRecommendation.status == RecommendationStatus.DISMISSED,
                    AIRecommendation.dismiss_reason.is_not(None),
                    AIRecommendation.product_id.is_not(None),
                )
                .order_by(AIRecommendation.decided_at.desc())
            ).all()
            if r.product_id is not None and r.dismiss_reason
        }

        tot_wk_units = int(df_wk["units"].sum()) if not df_wk.empty else 0
        tot_wk_rev = round(float(df_wk["revenue"].sum()), 2) if not df_wk.empty else 0.0
        tot_prev_units = int(df_prev["units"].sum()) if not df_prev.empty else 0
        tot_prev_rev = round(float(df_prev["revenue"].sum()), 2) if not df_prev.empty else 0.0
        wow_rev_pct = (
            round(((tot_wk_rev - tot_prev_rev) / tot_prev_rev) * 100.0, 1)
            if tot_prev_rev > 0
            else None
        )

        # Channel split
        store_rev = round(float(df_wk[df_wk["channel"] == "STORE"]["revenue"].sum()), 2) if not df_wk.empty else 0.0
        online_rev = round(float(df_wk[df_wk["channel"] == "ONLINE"]["revenue"].sum()), 2) if not df_wk.empty else 0.0

        # Weekday vs weekend pattern
        weekday_avg = 0.0
        weekend_avg = 0.0
        if not df_wk.empty:
            daily_totals = df_wk.groupby(["sale_date", "weekday"], as_index=False)["units"].sum()
            wd_rows = daily_totals[daily_totals["weekday"] < 5]
            we_rows = daily_totals[daily_totals["weekday"] >= 5]
            weekday_avg = round(float(wd_rows["units"].sum()) / 5.0, 1)
            weekend_avg = round(float(we_rows["units"].sum()) / 2.0, 1)

        # Aggregate per product
        wk_agg: dict[int, tuple[int, float]] = {}
        if not df_wk.empty:
            for r in df_wk.groupby("product_id", as_index=False).agg(units=("units", "sum"), revenue=("revenue", "sum")).itertuples(index=False):
                wk_agg[int(r.product_id)] = (int(r.units), round(float(r.revenue), 2))
        prev_agg: dict[int, tuple[int, float]] = {}
        if not df_prev.empty:
            for r in df_prev.groupby("product_id", as_index=False).agg(units=("units", "sum"), revenue=("revenue", "sum")).itertuples(index=False):
                prev_agg[int(r.product_id)] = (int(r.units), round(float(r.revenue), 2))
        avg28_agg: dict[int, float] = {}
        if not df_28.empty:
            for r in df_28.groupby("product_id", as_index=False)["units"].sum().itertuples(index=False):
                avg28_agg[int(r.product_id)] = round(float(r.units) / 28.0, 2)

        top_by_units_rows: list[dict[str, Any]] = []
        top_by_rev_rows: list[dict[str, Any]] = []
        stock_up_rows: list[dict[str, Any]] = []
        watch_rows: list[dict[str, Any]] = []
        slow_rows: list[dict[str, Any]] = []
        recs_to_add: list[AIRecommendation] = []

        if not low_data:
            all_wk_items = []
            for pid, (u, rev) in wk_agg.items():
                p = prod_map.get(pid)
                if p is None:
                    continue
                pu, _ = prev_agg.get(pid, (0, 0.0))
                growth_pct = round(((u - pu) / pu) * 100.0, 1) if pu > 0 else None
                vel = round(u / 7.0, 2)
                sellable = compute_sellable(p.inventory)
                doc = round(sellable / vel, 1) if vel > 0 else None
                all_wk_items.append(
                    {
                        "product_id": pid,
                        "product_name": p.name,
                        "category_name": p.category.name if p.category else "Other",
                        "units": u,
                        "revenue": rev,
                        "prev_units": pu,
                        "wow_growth_pct": growth_pct,
                        "velocity_per_day": vel,
                        "avg_28d_per_day": avg28_agg.get(pid, 0.0),
                        "current_stock": sellable,
                        "days_of_cover": doc,
                    }
                )

            top_by_units_rows = sorted(all_wk_items, key=lambda x: (x["units"], x["revenue"]), reverse=True)[:5]
            top_by_rev_rows = sorted(all_wk_items, key=lambda x: (x["revenue"], x["units"]), reverse=True)[:5]
            for rank_i, item in enumerate(top_by_units_rows, start=1):
                item["rank"] = rank_i
            for rank_i, item in enumerate(top_by_rev_rows, start=1):
                item["rank"] = rank_i

            # Evaluate every active product for STOCK_UP, WATCH, REDUCE
            for p in products:
                u, rev = wk_agg.get(p.id, (0, 0.0))
                pu, _ = prev_agg.get(p.id, (0, 0.0))
                vel = u / 7.0
                sellable = compute_sellable(p.inventory)
                doc = (sellable / vel) if vel > 0 else None
                growth_pct = round(((u - pu) / pu) * 100.0, 1) if pu > 0 else None
                last_sale = last_sale_map.get(p.id)
                days_since_sale = (period_end - last_sale).days if last_sale else None
                next_exp = next_expiry_map.get(p.id)

                has_enough_sales = u >= min_sales
                conf = (
                    ConfidenceLevel.HIGH
                    if (days_with_sales >= 21 and u >= 10)
                    else ConfidenceLevel.MEDIUM
                    if (days_with_sales >= 14 and has_enough_sales)
                    else ConfidenceLevel.LOW
                )

                evidence_base: dict[str, Any] = {
                    "units_last_7d": u,
                    "units_prev_7d": pu,
                    "revenue_last_7d": rev,
                    "wow_growth_pct": growth_pct,
                    "velocity_per_day": round(vel, 2),
                    "avg_28d_per_day": avg28_agg.get(p.id, 0.0),
                    "current_stock": sellable,
                    "days_of_cover": round(doc, 1) if doc is not None else None,
                    "target_cover_days": target_cover_days,
                    "safety_buffer_pct": safety_buffer_pct,
                    "days_since_last_sale": days_since_sale,
                    "next_expiry_date": next_exp.isoformat() if next_exp else None,
                }
                if p.id in dismissed_notes:
                    evidence_base["previous_dismiss_reason"] = dismissed_notes[p.id]

                # STOCK_UP rule: days of cover < target_cover_days and enough data
                if has_enough_sales and vel > 0 and doc is not None and doc < target_cover_days:
                    raw_target = vel * target_cover_days * (1.0 + safety_buffer_pct / 100.0)
                    suggested_qty = max(0, int(math.ceil(raw_target)) - sellable)
                    if suggested_qty > 0:
                        ev = {
                            **evidence_base,
                            "formula": (
                                f"ceil({vel:.2f} × {target_cover_days} × "
                                f"(1 + {safety_buffer_pct:.0f}%)) − {sellable} = {suggested_qty}"
                            ),
                            "raw_target_stock": int(math.ceil(raw_target)),
                        }
                        reason = (
                            f"Selling {vel:.1f} units/day with {sellable} in stock "
                            f"({doc:.1f} days of cover, below {target_cover_days}d target). "
                            f"Suggested restock: {suggested_qty} units."
                        )
                        if next_exp:
                            reason += f" Check batch expiry ({next_exp.isoformat()})."
                        stock_up_rows.append(
                            {
                                "product_id": p.id,
                                "product_name": p.name,
                                "units": u,
                                "current_stock": sellable,
                                "days_of_cover": round(doc, 1),
                                "suggested_quantity": suggested_qty,
                                "confidence": conf.value,
                            }
                        )
                        recs_to_add.append(
                            AIRecommendation(
                                shop_id=shop_id,
                                agent_key=self.agent_key,
                                product_id=p.id,
                                category_id=p.category_id,
                                type=RecommendationType.STOCK_UP,
                                title=f"Stock up {p.name}",
                                suggested_quantity=suggested_qty,
                                current_stock=sellable,
                                reason_text=reason,
                                evidence_json=ev,
                                confidence=conf,
                                status=RecommendationStatus.NEW,
                            )
                        )
                        continue

                # WATCH rule: fast growth (>30%) OR selling out within 3 days
                is_fast_growth = has_enough_sales and growth_pct is not None and growth_pct > fast_growth_pct
                is_sellout_soon = has_enough_sales and doc is not None and doc <= sellout_watch_days
                if is_fast_growth or is_sellout_soon:
                    reasons = []
                    if is_fast_growth:
                        reasons.append(f"demand jumped {growth_pct:.1f}% week-over-week ({pu} → {u} units)")
                    if is_sellout_soon and doc is not None:
                        reasons.append(f"only {doc:.1f} days of stock cover left")
                    reason = f"Watch {p.name}: " + "; ".join(reasons) + "."
                    watch_rows.append(
                        {
                            "product_id": p.id,
                            "product_name": p.name,
                            "units": u,
                            "wow_growth_pct": growth_pct,
                            "days_of_cover": round(doc, 1) if doc is not None else None,
                            "confidence": conf.value,
                        }
                    )
                    recs_to_add.append(
                        AIRecommendation(
                            shop_id=shop_id,
                            agent_key=self.agent_key,
                            product_id=p.id,
                            category_id=p.category_id,
                            type=RecommendationType.WATCH,
                            title=f"Watch {p.name}",
                            suggested_quantity=None,
                            current_stock=sellable,
                            reason_text=reason,
                            evidence_json=evidence_base,
                            confidence=conf,
                            status=RecommendationStatus.NEW,
                        )
                    )
                    continue

                # REDUCE / SLOW rule: cover > slow_cover_days OR no sale in slow_no_sale_days
                is_overstocked = sellable > 0 and doc is not None and doc > slow_cover_days
                is_dormant = sellable > 0 and (
                    days_since_sale is None or days_since_sale >= slow_no_sale_days
                )
                if is_overstocked or is_dormant:
                    detail = (
                        f"{doc:.0f} days of stock cover (above {slow_cover_days:.0f}d)"
                        if is_overstocked and doc is not None
                        else (
                            f"no sales in {days_since_sale} days"
                            if days_since_sale is not None
                            else f"no sales in the last 90 days"
                        )
                    )
                    reason = f"Do not reorder {p.name}: {detail}."
                    if next_exp:
                        reason += f" Expiry risk: batch expires {next_exp.isoformat()}."
                    slow_rows.append(
                        {
                            "product_id": p.id,
                            "product_name": p.name,
                            "units": u,
                            "current_stock": sellable,
                            "days_of_cover": round(doc, 1) if doc is not None else None,
                            "days_since_last_sale": days_since_sale,
                            "next_expiry_date": next_exp.isoformat() if next_exp else None,
                        }
                    )
                    recs_to_add.append(
                        AIRecommendation(
                            shop_id=shop_id,
                            agent_key=self.agent_key,
                            product_id=p.id,
                            category_id=p.category_id,
                            type=RecommendationType.REDUCE,
                            title=f"Slow mover: {p.name}",
                            suggested_quantity=0,
                            current_stock=sellable,
                            reason_text=reason,
                            evidence_json=evidence_base,
                            confidence=ConfidenceLevel.MEDIUM if days_with_sales >= 14 else ConfidenceLevel.LOW,
                            status=RecommendationStatus.NEW,
                        )
                    )

        # Cap noisy recommendations to top actionable items
        stock_up_rows.sort(key=lambda x: (x["days_of_cover"] if x["days_of_cover"] is not None else 999))
        slow_rows.sort(key=lambda x: (x["days_since_last_sale"] if x["days_since_last_sale"] is not None else 999), reverse=True)

        report_confidence = (
            ConfidenceLevel.LOW
            if low_data
            else ConfidenceLevel.HIGH
            if days_with_sales >= 21
            else ConfidenceLevel.MEDIUM
        )

        facts_json: dict[str, Any] = {
            "period_start": period_start.isoformat(),
            "period_end": period_end.isoformat(),
            "prev_period_start": prev_start.isoformat(),
            "prev_period_end": prev_end.isoformat(),
            "days_with_sales": days_with_sales,
            "low_data": low_data,
            "confidence": report_confidence.value,
            "includes_demo": include_demo,
            "totals": {
                "units": tot_wk_units,
                "revenue": tot_wk_rev,
                "prev_units": tot_prev_units,
                "prev_revenue": tot_prev_rev,
                "wow_revenue_growth_pct": wow_rev_pct,
            },
            "channel_split": {
                "store_revenue": store_rev,
                "online_revenue": online_rev,
            },
            "day_pattern": {
                "weekday_avg_units": weekday_avg,
                "weekend_avg_units": weekend_avg,
            },
            "top_by_units": top_by_units_rows,
            "top_by_revenue": top_by_rev_rows,
            "stock_up": stock_up_rows[:15],
            "watch": watch_rows[:15],
            "slow_movers": slow_rows[:15],
            "thresholds": {
                "target_cover_days": target_cover_days,
                "safety_buffer_pct": safety_buffer_pct,
                "fast_growth_pct": fast_growth_pct,
                "sellout_watch_days": sellout_watch_days,
                "slow_cover_days": slow_cover_days,
                "slow_no_sale_days": slow_no_sale_days,
                "min_sales_for_confidence": min_sales,
            },
        }

        template_text = _build_template_narrative(facts_json)
        narrative, provider_used = generate_narrative(facts_json, template_text)

        title = f"Weekly Sales Report ({period_start.strftime('%d %b')} – {period_end.strftime('%d %b %Y')})"
        report = AIReport(
            shop_id=shop_id,
            agent_key=self.agent_key,
            title=title,
            report_type="weekly_sales",
            summary=narrative,
            narrative=narrative,
            facts_json=facts_json,
            content_json=facts_json,
            llm_provider_used=provider_used,
            confidence=report_confidence,
            includes_demo=include_demo,
            status=ReportStatus.GENERATED,
            period_start=period_start,
            period_end=period_end,
        )
        db.add(report)
        db.flush()

        for rec in recs_to_add:
            rec.report_id = report.id
            db.add(rec)

        restock_count = len(stock_up_rows)
        if low_data:
            alert_title = "Weekly report ready (limited sales data)"
            alert_msg = f"Only {days_with_sales} day(s) of sales found so far. Keep selling to unlock full weekly insights."
        else:
            alert_title = (
                f"Weekly report is ready: {restock_count} product(s) need restocking"
                if restock_count > 0
                else "Weekly report is ready: stock looks healthy"
            )
            alert_msg = narrative[:240]

        db.add(
            Alert(
                shop_id=shop_id,
                alert_type=AlertType.WEEKLY_REPORT,
                severity=AlertSeverity.WARNING if restock_count > 0 else AlertSeverity.INFO,
                title=alert_title,
                message=alert_msg,
                is_read=False,
                is_resolved=False,
            )
        )
        schedule_event(db, "ai_report_ready", shop_id=shop_id, entity_id=report.id)
        db.flush()

        summary = (
            f"Report #{report.id}: {tot_wk_units} units (₹{tot_wk_rev:,.0f}), "
            f"{restock_count} stock-up, {len(watch_rows)} watch, {len(slow_rows)} slow."
        )
        return summary, {
            "report_id": report.id,
            "recommendations_created": len(recs_to_add),
            "llm_provider_used": provider_used,
        }


weekly_sales_agent = register_agent(WeeklySalesAgent())
