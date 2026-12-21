"""Agent 2: Festival and Season Planner (advisory only, deterministic Pandas).

Reads festival dates from the `festivals` DB table (never hardcoded dates in logic).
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
from app.models.analytics import (
    AIRecommendation,
    AIReport,
    AgentRun,
    Alert,
    Festival,
    ProductFestivalTag,
)
from app.models.catalog import Product
from app.models.enums import (
    AgentRunTrigger,
    AlertSeverity,
    AlertType,
    ConfidenceLevel,
    FestivalTagSource,
    ProductStatus,
    RecommendationStatus,
    RecommendationType,
    ReportStatus,
)
from app.models.inventory import InventoryBatch
from app.services.analytics_service import load_daily_product_sales_df
from app.services.event_bus import schedule_event
from app.services.festival_calendar import keyword_match_festival, seed_festivals_for_shop
from app.services.llm_client import generate_narrative
from app.services.sales_query import today_in_store_tz


def _months_span(df: pd.DataFrame) -> int:
    if df.empty:
        return 0
    return int(df["sale_date"].apply(lambda d: (d.year, d.month)).nunique())


def _window_dates(festival: Festival) -> tuple[date, date]:
    w_start = festival.festival_date - timedelta(days=max(1, festival.prep_window_days))
    w_end = festival.end_date if festival.end_date and festival.end_date >= festival.festival_date else festival.festival_date
    return w_start, w_end


def _compute_store_trend_factor(df: pd.DataFrame, today: date) -> tuple[float, float | None]:
    """Return `(clipped_trend_factor, raw_yoy_growth_pct)` clipped to [0.8, 1.3]."""
    if df.empty:
        return 1.0, None
    last_365_start = today - timedelta(days=364)
    prev_365_start = today - timedelta(days=729)
    prev_365_end = today - timedelta(days=365)

    cur_units = float(df[df["sale_date"] >= last_365_start]["units"].sum())
    prev_units = float(
        df[(df["sale_date"] >= prev_365_start) & (df["sale_date"] <= prev_365_end)]["units"].sum()
    )
    if prev_units <= 0:
        return 1.0, None
    raw_ratio = cur_units / prev_units
    raw_pct = round((raw_ratio - 1.0) * 100.0, 1)
    clipped = round(min(1.3, max(0.8, raw_ratio)), 3)
    return clipped, raw_pct


def _build_template_narrative(facts: dict[str, Any]) -> str:
    months_used = facts.get("months_of_data", 0)
    upcoming = facts.get("upcoming_festivals") or []
    if not upcoming:
        return "No upcoming festivals are scheduled in the calendar. Add or enable festivals to plan stock."

    first = upcoming[0]
    days_away = first["days_until"]
    plans = first.get("recommendations") or []
    if months_used < 12:
        return (
            f"Only {months_used} month(s) of sales history were found, so festival suggestions "
            f"are marked LOW confidence and based on manager tags or general festival picks. "
            f"{first['name']} is in {days_away} days with {len(plans)} item(s) to review."
        )

    if plans:
        top = plans[0]
        ev = top.get("evidence") or {}
        ly = ev.get("last_year_units", 0)
        msg = (
            f"{first['name']} is in {days_away} days. "
            f"Based on {months_used} months of sales, {top['product_name']} sold {ly} units "
            f"last year around {first['name']}. "
            f"Suggested stock to add: {top['suggested_quantity']} units"
        )
        carry = ev.get("carry_over_festival")
        if carry:
            msg += f". If some remain, it also sold well during {carry}."
        else:
            msg += "; order conservatively as no other peak festival was found."
        return msg + f" Overall, {len(plans)} product(s) are flagged for {first['name']}."

    return (
        f"{first['name']} is in {days_away} days. "
        f"Based on {months_used} months of sales data, no strong festival surge products need extra stock right now."
    )


class FestivalPlannerAgent(BaseAgent):
    agent_key = "festival_planner"
    display_name = "Festival and Season Planner"
    description = (
        "Analyzes past-year sales around Andhra Pradesh & India festivals, estimates "
        "demand uplift, leftover risk, carry-over festivals, and monthly seasonality."
    )
    default_schedule = {
        "type": "cron",
        "day": 1,
        "hour": 9,
        "minute": 0,
    }
    default_params = {
        "lead_time_alert_days": 30,
        "supplier_lead_time_days": 7,
        "extra_buffer_pct": 15,
        "min_uplift": 1.5,
        "min_window_units": 10,
        "carry_over_uplift": 1.2,
    }

    def check_due_reminders(
        self,
        db: Session,
        shop_id: int,
        *,
        today: date,
    ) -> int:
        """Send STOCK_PLAN_DUE reminders for accepted plan items due within 3 days."""
        upcoming_due = db.scalars(
            select(AIRecommendation).where(
                AIRecommendation.shop_id == shop_id,
                AIRecommendation.status == RecommendationStatus.ACCEPTED,
                AIRecommendation.plan_done.is_(False),
                AIRecommendation.reminder_sent.is_(False),
                AIRecommendation.due_date.is_not(None),
                AIRecommendation.due_date <= today + timedelta(days=3),
            )
        ).all()
        sent = 0
        for rec in upcoming_due:
            db.add(
                Alert(
                    shop_id=shop_id,
                    product_id=rec.product_id,
                    alert_type=AlertType.STOCK_PLAN_DUE,
                    severity=AlertSeverity.WARNING,
                    title=f"Stock plan due: {rec.title or 'Planned item'}",
                    message=(
                        f"Accepted stock plan for {rec.suggested_quantity or 0} unit(s) "
                        f"is due on {rec.due_date.isoformat() if rec.due_date else 'soon'}."
                    ),
                    is_read=False,
                    is_resolved=False,
                )
            )
            rec.reminder_sent = True
            sent += 1
        return sent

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
        today = today_in_store_tz(now)
        lead_days = max(1, int(params.get("lead_time_alert_days", 30)))
        supplier_lead = max(0, int(params.get("supplier_lead_time_days", 7)))
        extra_buffer_pct = max(0.0, float(params.get("extra_buffer_pct", 15)))
        min_uplift = max(1.0, float(params.get("min_uplift", 1.5)))
        min_window_units = max(1, int(params.get("min_window_units", 10)))
        carry_uplift = max(1.0, float(params.get("carry_over_uplift", 1.2)))

        # Ensure calendar exists (only seeds missing years; never overwrites manager edits)
        seed_festivals_for_shop(db, shop_id, base_year=today.year)

        all_festivals = db.scalars(
            select(Festival)
            .where(Festival.shop_id == shop_id, Festival.is_active.is_(True))
            .order_by(Festival.festival_date.asc())
        ).all()

        upcoming_festivals = [
            f for f in all_festivals if f.festival_date >= today and f.festival_date <= today + timedelta(days=365)
        ]

        # Historical sales up to 36 months
        lookback_start = today - timedelta(days=365 * 3)
        df = load_daily_product_sales_df(
            db, shop_id, lookback_start, today, include_demo=include_demo
        )
        months_of_data = _months_span(df)
        trend_factor, yoy_growth_pct = _compute_store_trend_factor(df, today)

        # Load active products + stock + expiry batches
        prod_filters = [Product.shop_id == shop_id, Product.status == ProductStatus.ACTIVE]
        if not include_demo:
            prod_filters.append(Product.is_demo.is_(False))
        products = db.scalars(
            select(Product)
            .options(joinedload(Product.inventory), joinedload(Product.category))
            .where(*prod_filters)
        ).all()
        prod_map = {p.id: p for p in products}

        expiry_rows = db.execute(
            select(InventoryBatch.product_id, func.min(InventoryBatch.expiry_date))
            .where(
                InventoryBatch.shop_id == shop_id,
                InventoryBatch.quantity_remaining > 0,
                InventoryBatch.expiry_date.is_not(None),
                InventoryBatch.expiry_date >= today,
            )
            .group_by(InventoryBatch.product_id)
        ).all()
        next_expiry_map: dict[int, date] = {int(pid): exp for pid, exp in expiry_rows if exp}

        # Existing manager tags & dismissed reasons
        existing_tags = db.scalars(
            select(ProductFestivalTag).where(ProductFestivalTag.shop_id == shop_id)
        ).all()
        manager_product_tags: dict[str, set[int]] = {}
        manager_category_tags: dict[str, set[int]] = {}
        for t in existing_tags:
            fname_low = t.festival_name.strip().lower()
            if t.product_id:
                manager_product_tags.setdefault(fname_low, set()).add(t.product_id)
            if t.category_id:
                manager_category_tags.setdefault(fname_low, set()).add(t.category_id)

        dismissed_notes = {
            (r.product_id, r.festival_id): r.dismiss_reason
            for r in db.scalars(
                select(AIRecommendation).where(
                    AIRecommendation.shop_id == shop_id,
                    AIRecommendation.agent_key == self.agent_key,
                    AIRecommendation.status == RecommendationStatus.DISMISSED,
                    AIRecommendation.dismiss_reason.is_not(None),
                )
            ).all()
            if r.dismiss_reason
        }

        # Precompute all past festival windows to exclude them from baseline
        past_festivals = [f for f in all_festivals if f.festival_date < today]
        all_windows: list[tuple[date, date]] = [_window_dates(f) for f in all_festivals]

        def _is_in_any_festival_window(d: date) -> bool:
            return any(ws <= d <= we for ws, we in all_windows)

        # Build uplift matrix: (festival_name_low, product_id) -> list of yearly stats
        uplift_by_fest_prod: dict[tuple[str, int], list[dict[str, Any]]] = {}
        prod_peak_festivals: dict[int, list[tuple[str, float]]] = {}

        if not df.empty and past_festivals:
            non_fest_mask = ~df["sale_date"].apply(_is_in_any_festival_window)
            df_baseline_pool = df[non_fest_mask]

            for pf in past_festivals:
                w_start, w_end = _window_dates(pf)
                w_days = max(1, (w_end - w_start).days + 1)
                w_df = df[(df["sale_date"] >= w_start) & (df["sale_date"] <= w_end)]
                if w_df.empty:
                    continue

                # Baseline = surrounding 60 days excluding any festival window
                b_start = w_start - timedelta(days=60)
                b_end = w_end + timedelta(days=60)
                b_pool = df_baseline_pool[
                    (df_baseline_pool["sale_date"] >= b_start)
                    & (df_baseline_pool["sale_date"] <= b_end)
                ]
                # Count available non-festival days inside [b_start, b_end]
                b_days = 0
                cur = b_start
                while cur <= min(b_end, today):
                    if not _is_in_any_festival_window(cur):
                        b_days += 1
                    cur += timedelta(days=1)
                b_days = max(1, b_days)

                b_units_by_prod = (
                    b_pool.groupby("product_id")["units"].sum().to_dict()
                    if not b_pool.empty
                    else {}
                )
                w_units_by_prod = w_df.groupby("product_id")["units"].sum().to_dict()
                fname_low = pf.name.strip().lower()

                for pid, wu in w_units_by_prod.items():
                    pid_i = int(pid)
                    if pid_i not in prod_map:
                        continue
                    wu_f = float(wu)
                    w_rate = wu_f / w_days
                    b_rate = float(b_units_by_prod.get(pid_i, 0.0)) / b_days
                    uplift = round(w_rate / b_rate, 2) if b_rate > 0 else round(w_rate, 2)
                    uplift_by_fest_prod.setdefault((fname_low, pid_i), []).append(
                        {
                            "year": pf.year,
                            "festival_date": pf.festival_date.isoformat(),
                            "window_units": int(wu_f),
                            "window_days": w_days,
                            "window_daily_rate": round(w_rate, 2),
                            "baseline_daily_rate": round(b_rate, 2),
                            "uplift": uplift,
                        }
                    )
                    if uplift >= carry_uplift:
                        prod_peak_festivals.setdefault(pid_i, []).append((pf.name, uplift))

        # Order upcoming festival names for carry-over lookup
        upcoming_order = [f.name for f in upcoming_festivals]

        def _find_carry_over(pid: int, current_festival: Festival) -> tuple[str | None, str]:
            cur_low = current_festival.name.strip().lower()
            candidates: set[str] = set()
            for fname, _ in prod_peak_festivals.get(pid, []):
                if fname.strip().lower() != cur_low:
                    candidates.add(fname)
            for fname_low, pids in manager_product_tags.items():
                if fname_low != cur_low and pid in pids:
                    candidates.add(fname_low.title())
            p_obj = prod_map.get(pid)
            if p_obj:
                for fname_low, cids in manager_category_tags.items():
                    if fname_low != cur_low and p_obj.category_id in cids:
                        candidates.add(fname_low.title())
            # Pick the NEXT upcoming festival among candidates
            for up_name in upcoming_order:
                if up_name.strip().lower() != cur_low and any(
                    c.strip().lower() == up_name.strip().lower() for c in candidates
                ):
                    return up_name, f"If unsold, can sell during {up_name}."
            if candidates:
                pick = sorted(candidates)[0]
                return pick, f"If unsold, can sell during {pick}."
            return None, "No other festival found in your data; order conservatively."

        # Generate recommendations for upcoming festivals
        festival_summaries: list[dict[str, Any]] = []
        recs_to_add: list[AIRecommendation] = []
        alerts_created = 0
        learned_tags_added = 0
        existing_learned = {
            (t.product_id, t.festival_name.strip().lower())
            for t in existing_tags
            if t.product_id is not None
        }

        for fest in upcoming_festivals[:8]:
            days_until = (fest.festival_date - today).days
            fname_low = fest.name.strip().lower()
            fest_recs_json: list[dict[str, Any]] = []
            due_dt = max(today, fest.festival_date - timedelta(days=supplier_lead))

            for p in products:
                stats = sorted(
                    uplift_by_fest_prod.get((fname_low, p.id), []),
                    key=lambda s: s["year"],
                )
                sellable = compute_sellable(p.inventory)
                is_tagged = (
                    p.id in manager_product_tags.get(fname_low, set())
                    or p.category_id in manager_category_tags.get(fname_low, set())
                )
                is_kw_match = keyword_match_festival(
                    p.name, p.category.name if p.category else "", fest.name
                )

                qualifies_from_data = any(
                    s["uplift"] >= min_uplift and s["window_units"] >= min_window_units
                    for s in stats
                )

                # Case A: Historical data supports festival sensitivity
                if qualifies_from_data and months_of_data >= 1:
                    # Save agent-learned tag
                    if (p.id, fname_low) not in existing_learned:
                        db.add(
                            ProductFestivalTag(
                                shop_id=shop_id,
                                product_id=p.id,
                                category_id=p.category_id,
                                festival_id=fest.id,
                                festival_name=fest.name,
                                source=FestivalTagSource.AGENT_LEARNED,
                            )
                        )
                        existing_learned.add((p.id, fname_low))
                        learned_tags_added += 1

                    # Weighted average (recent years weigh more: 1, 2, 3...)
                    weights = list(range(1, len(stats) + 1))
                    weighted_units = sum(w * s["window_units"] for w, s in zip(weights, stats)) / sum(weights)
                    last_year_units = stats[-1]["window_units"]
                    weakest_year_units = min(s["window_units"] for s in stats)

                    carry_name, carry_msg = _find_carry_over(p.id, fest)
                    forecast_raw = weighted_units * trend_factor
                    target_with_buffer = math.ceil(forecast_raw * (1.0 + extra_buffer_pct / 100.0))

                    # If no carry-over festival exists, lower suggestion towards weakest year
                    if carry_name is None:
                        conservative_cap = math.ceil(weakest_year_units * (1.0 + (extra_buffer_pct / 200.0)))
                        target_with_buffer = min(target_with_buffer, max(conservative_cap, int(math.ceil(weakest_year_units))))

                    # Perishable cap based on earliest expiry batch
                    next_exp = next_expiry_map.get(p.id)
                    perishable_note = None
                    if next_exp is not None:
                        days_to_exp = max(1, (next_exp - today).days)
                        est_daily = max(0.5, weighted_units / max(1, fest.prep_window_days))
                        max_sellable_before_exp = int(math.floor(est_daily * days_to_exp))
                        if target_with_buffer > max_sellable_before_exp:
                            target_with_buffer = max(0, max_sellable_before_exp)
                            perishable_note = (
                                f"Capped for expiry risk (earliest batch expires {next_exp.isoformat()})."
                            )

                    suggested_qty = max(0, int(target_with_buffer) - sellable)
                    leftover_risk = max(0, int(target_with_buffer) - weakest_year_units)

                    # Confidence rules: <12m NEVER HIGH; 1yr max MEDIUM; 2+ consistent HIGH
                    years_count = len(stats)
                    consistent = years_count >= 2 and all(s["uplift"] >= min_uplift for s in stats)
                    if months_of_data < 12:
                        conf = ConfidenceLevel.LOW
                    elif years_count >= 2 and consistent:
                        conf = ConfidenceLevel.HIGH
                    else:
                        conf = ConfidenceLevel.MEDIUM

                    evidence = {
                        "festival_name": fest.name,
                        "festival_date": fest.festival_date.isoformat(),
                        "days_until": days_until,
                        "months_of_data": months_of_data,
                        "past_years": stats,
                        "years_observed": years_count,
                        "last_year_units": last_year_units,
                        "weakest_year_units": weakest_year_units,
                        "weighted_avg_units": round(weighted_units, 1),
                        "store_trend_factor": trend_factor,
                        "store_yoy_growth_pct": yoy_growth_pct,
                        "forecast_units": round(forecast_raw, 1),
                        "extra_buffer_pct": extra_buffer_pct,
                        "target_stock": int(target_with_buffer),
                        "current_stock": sellable,
                        "suggested_quantity": suggested_qty,
                        "leftover_risk_units": leftover_risk,
                        "carry_over_festival": carry_name,
                        "carry_over_note": carry_msg,
                        "perishable_note": perishable_note,
                        "formula": (
                            f"ceil({weighted_units:.1f} × {trend_factor:.2f} × "
                            f"(1 + {extra_buffer_pct:.0f}%)) − {sellable} = {suggested_qty}"
                        ),
                    }
                    if (p.id, fest.id) in dismissed_notes:
                        evidence["previous_dismiss_reason"] = dismissed_notes[(p.id, fest.id)]

                    reason = (
                        f"Sold {last_year_units} units around {fest.name} last year "
                        f"(uplift {stats[-1]['uplift']:.1f}×). Suggested stock to add: {suggested_qty}. {carry_msg}"
                    )
                    if perishable_note:
                        reason += f" {perishable_note}"

                    rec = AIRecommendation(
                        shop_id=shop_id,
                        agent_key=self.agent_key,
                        product_id=p.id,
                        category_id=p.category_id,
                        festival_id=fest.id,
                        type=RecommendationType.FESTIVAL_STOCK,
                        title=f"{fest.name}: {p.name}",
                        suggested_quantity=suggested_qty,
                        current_stock=sellable,
                        reason_text=reason,
                        evidence_json=evidence,
                        confidence=conf,
                        status=RecommendationStatus.NEW,
                        due_date=due_dt,
                    )
                    recs_to_add.append(rec)
                    fest_recs_json.append(
                        {
                            "product_id": p.id,
                            "product_name": p.name,
                            "suggested_quantity": suggested_qty,
                            "current_stock": sellable,
                            "last_year_units": last_year_units,
                            "forecast_units": round(forecast_raw, 1),
                            "confidence": conf.value,
                            "carry_over_festival": carry_name,
                            "evidence": evidence,
                        }
                    )

                # Case B: Thin data (<12 months) fallback via manager tags or keyword table
                elif (months_of_data < 12 or not stats) and (is_tagged or is_kw_match):
                    if len(fest_recs_json) >= 8:
                        continue
                    source_label = "manager tag" if is_tagged else "general festival keyword match"
                    carry_name, carry_msg = _find_carry_over(p.id, fest)
                    evidence = {
                        "festival_name": fest.name,
                        "festival_date": fest.festival_date.isoformat(),
                        "days_until": days_until,
                        "months_of_data": months_of_data,
                        "last_year_units": None,
                        "suggested_quantity": None,
                        "current_stock": sellable,
                        "source": source_label,
                        "carry_over_festival": carry_name,
                        "carry_over_note": carry_msg,
                        "note": "General festival suggestion, not from your sales yet.",
                    }
                    reason = (
                        f"General festival suggestion, not from your sales yet ({source_label}). "
                        f"Review stock for {p.name} before {fest.name} (current: {sellable})."
                    )
                    rec = AIRecommendation(
                        shop_id=shop_id,
                        agent_key=self.agent_key,
                        product_id=p.id,
                        category_id=p.category_id,
                        festival_id=fest.id,
                        type=RecommendationType.FESTIVAL_STOCK,
                        title=f"{fest.name}: {p.name} (General pick)",
                        suggested_quantity=None,
                        current_stock=sellable,
                        reason_text=reason,
                        evidence_json=evidence,
                        confidence=ConfidenceLevel.LOW,
                        status=RecommendationStatus.NEW,
                        due_date=due_dt,
                    )
                    recs_to_add.append(rec)
                    fest_recs_json.append(
                        {
                            "product_id": p.id,
                            "product_name": p.name,
                            "suggested_quantity": None,
                            "current_stock": sellable,
                            "last_year_units": None,
                            "forecast_units": None,
                            "confidence": ConfidenceLevel.LOW.value,
                            "carry_over_festival": carry_name,
                            "evidence": evidence,
                        }
                    )

            fest_recs_json.sort(
                key=lambda x: (x["suggested_quantity"] or 0, x["last_year_units"] or 0),
                reverse=True,
            )
            festival_summaries.append(
                {
                    "festival_id": fest.id,
                    "name": fest.name,
                    "region": fest.region,
                    "festival_date": fest.festival_date.isoformat(),
                    "start_date": fest.start_date.isoformat(),
                    "end_date": fest.end_date.isoformat() if fest.end_date else fest.festival_date.isoformat(),
                    "prep_window_days": fest.prep_window_days,
                    "is_approximate": fest.is_approximate,
                    "days_until": days_until,
                    "recommendations_count": len(fest_recs_json),
                    "recommendations": fest_recs_json[:12],
                }
            )

            # Fire FESTIVAL_ALERT ONCE per festival inside lead window
            if 0 <= days_until <= lead_days and fest_recs_json:
                alert_title = f"{fest.name} is in {days_until} days: {len(fest_recs_json)} product(s) to plan"
                already_alerted = db.scalar(
                    select(Alert.id).where(
                        Alert.shop_id == shop_id,
                        Alert.alert_type == AlertType.FESTIVAL_ALERT,
                        Alert.title.ilike(f"{fest.name} is in %"),
                        Alert.created_at >= datetime.combine(
                            today - timedelta(days=lead_days),
                            datetime.min.time(),
                        ).astimezone(now.tzinfo),
                    )
                )
                if already_alerted is None:
                    db.add(
                        Alert(
                            shop_id=shop_id,
                            alert_type=AlertType.FESTIVAL_ALERT,
                            severity=AlertSeverity.INFO,
                            title=alert_title,
                            message=(
                                f"Prepare stock for {fest.name} ({fest.festival_date.isoformat()}). "
                                f"Open AI Insights → Festivals & Seasons to review {len(fest_recs_json)} suggestion(s)."
                            ),
                            is_read=False,
                            is_resolved=False,
                        )
                    )
                    alerts_created += 1

        # Also check due reminders for accepted stock plan items
        reminders_sent = self.check_due_reminders(db, shop_id, today=today)

        report_conf = (
            ConfidenceLevel.LOW
            if months_of_data < 12
            else ConfidenceLevel.HIGH
            if months_of_data >= 24
            else ConfidenceLevel.MEDIUM
        )

        facts_json = {
            "generated_on": today.isoformat(),
            "months_of_data": months_of_data,
            "store_trend_factor": trend_factor,
            "store_yoy_growth_pct": yoy_growth_pct,
            "includes_demo": include_demo,
            "confidence": report_conf.value,
            "upcoming_festivals": festival_summaries,
            "params": {
                "lead_time_alert_days": lead_days,
                "supplier_lead_time_days": supplier_lead,
                "extra_buffer_pct": extra_buffer_pct,
                "min_uplift": min_uplift,
                "min_window_units": min_window_units,
                "carry_over_uplift": carry_uplift,
            },
        }
        template_text = _build_template_narrative(facts_json)
        narrative, provider_used = generate_narrative(facts_json, template_text)

        report = AIReport(
            shop_id=shop_id,
            agent_key=self.agent_key,
            title=f"Festival & Season Plan ({today.strftime('%b %Y')})",
            report_type="festival_planner",
            summary=narrative,
            narrative=narrative,
            facts_json=facts_json,
            content_json=facts_json,
            llm_provider_used=provider_used,
            confidence=report_conf,
            includes_demo=include_demo,
            status=ReportStatus.GENERATED,
            period_start=today,
            period_end=today + timedelta(days=365),
        )
        db.add(report)
        db.flush()

        # Replace previous NEW (undecided) festival recommendations for same festival/product
        # so re-runs stay clean while ACCEPTED/DISMISSED decisions are ALWAYS preserved!
        if recs_to_add:
            fest_ids = list({r.festival_id for r in recs_to_add if r.festival_id is not None})
            if fest_ids:
                old_new = db.scalars(
                    select(AIRecommendation).where(
                        AIRecommendation.shop_id == shop_id,
                        AIRecommendation.agent_key == self.agent_key,
                        AIRecommendation.status == RecommendationStatus.NEW,
                        AIRecommendation.festival_id.in_(fest_ids),
                    )
                ).all()
                for o in old_new:
                    db.delete(o)
                db.flush()

        for rec in recs_to_add:
            rec.report_id = report.id
            db.add(rec)

        schedule_event(db, "ai_report_ready", shop_id=shop_id, entity_id=report.id)
        db.flush()

        summary = (
            f"Plan #{report.id}: {len(upcoming_festivals)} upcoming festivals, "
            f"{len(recs_to_add)} suggestions, {learned_tags_added} tags learned, "
            f"{alerts_created} festival alert(s), {reminders_sent} due reminder(s)."
        )
        return summary, {
            "report_id": report.id,
            "recommendations_created": len(recs_to_add),
            "festival_alerts_created": alerts_created,
            "due_reminders_sent": reminders_sent,
            "months_of_data": months_of_data,
            "llm_provider_used": provider_used,
        }


festival_planner_agent = register_agent(FestivalPlannerAgent())
