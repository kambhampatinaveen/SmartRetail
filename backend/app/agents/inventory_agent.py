"""Deterministic Inventory Monitoring Agent (no LLM).

Monitors active products for:
1. LOW STOCK: 0 < sellable <= min_stock -> creates ONE alert until resolved by restock.
2. OUT OF STOCK cycle (sellable == 0):
   - immediately (0h): out_of_stock_since = now, notification #1
   - >= 24h: notification #2 (2 days left)
   - >= 48h: notification #3 (1 day left)
   - >= 72h: moves product to PAST status (past_since = now), final notification
3. Restock before 72h cancels the cycle, clears counters, and resolves open alerts.

Every function accepts an optional `now: datetime | None` for deterministic testing.
"""

from __future__ import annotations

import logging
import math
import os
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.audit import log_audit
from app.core.config import settings
from app.db.session import SessionLocal
from app.models.analytics import Alert
from app.models.catalog import Product
from app.models.enums import AlertSeverity, AlertType, ProductStatus
from app.models.inventory import Inventory
from app.services.event_bus import schedule_event

logger = logging.getLogger(__name__)

StockStatusLabel = Literal["in_stock", "low_stock", "out_of_stock"]

_OOS_REMOVAL_HOURS = 72
_scheduler: BackgroundScheduler | None = None


def _utc_now(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def compute_sellable(inventory: Inventory | None) -> int:
    """Sellable stock = physical available minus reserved online stock."""
    if inventory is None:
        return 0
    return max(0, inventory.available_quantity - inventory.reserved_quantity)


def compute_stock_status(sellable: int, min_stock: int) -> StockStatusLabel:
    if sellable <= 0:
        return "out_of_stock"
    if sellable <= min_stock:
        return "low_stock"
    return "in_stock"


def days_until_past(
    out_of_stock_since: datetime | None,
    now: datetime | None = None,
) -> int | None:
    """Return whole days remaining before an out-of-stock product moves to PAST."""
    if out_of_stock_since is None:
        return None
    ref = _utc_now(now)
    since = _utc_now(out_of_stock_since)
    deadline = since + timedelta(hours=_OOS_REMOVAL_HOURS)
    remaining_seconds = (deadline - ref).total_seconds()
    if remaining_seconds <= 0:
        return 0
    return math.ceil(remaining_seconds / 86400.0)


def _resolve_open_alerts(
    db: Session,
    product_id: int,
    alert_types: list[AlertType],
    resolved_at: datetime,
) -> int:
    open_alerts = db.scalars(
        select(Alert).where(
            Alert.product_id == product_id,
            Alert.alert_type.in_(alert_types),
            Alert.is_resolved.is_(False),
        )
    ).all()
    for alert in open_alerts:
        alert.is_resolved = True
        alert.resolved_at = resolved_at
    return len(open_alerts)


def _has_open_alert(db: Session, product_id: int, alert_type: AlertType) -> bool:
    return (
        db.scalar(
            select(Alert.id).where(
                Alert.product_id == product_id,
                Alert.alert_type == alert_type,
                Alert.is_resolved.is_(False),
            )
        )
        is not None
    )


def check_product(
    product_id: int,
    db: Session | None = None,
    *,
    now: datetime | None = None,
) -> dict[str, object]:
    """Evaluate a single active product's stock state and emit/resolve alerts.

    Does NOT commit when a caller-provided `db` session is passed (caller owns the tx).
    """
    owns_session = db is None
    session = SessionLocal() if owns_session else db
    ref = _utc_now(now)
    result: dict[str, object] = {
        "product_id": product_id,
        "action": "none",
        "notifications_created": 0,
    }

    try:
        product = session.scalar(
            select(Product)
            .options(joinedload(Product.inventory))
            .where(Product.id == product_id)
        )
        if product is None or product.status != ProductStatus.ACTIVE or product.is_demo:
            result["action"] = "skipped"
            return result

        sellable = compute_sellable(product.inventory)
        status_label = compute_stock_status(sellable, product.min_stock)
        result["sellable"] = sellable
        result["status"] = status_label

        # --- Case 1: OUT OF STOCK (sellable == 0) ---
        if status_label == "out_of_stock":
            # Resolve any stale open low-stock alert once it crosses into out-of-stock.
            _resolve_open_alerts(session, product.id, [AlertType.LOW_STOCK], ref)

            if product.out_of_stock_since is None:
                product.out_of_stock_since = ref
                product.out_of_stock_notifications_sent = 0

            since = _utc_now(product.out_of_stock_since)
            elapsed_hours = (ref - since).total_seconds() / 3600.0

            if elapsed_hours >= _OOS_REMOVAL_HOURS:
                product.status = ProductStatus.PAST
                product.is_active = False
                product.past_since = ref
                _resolve_open_alerts(
                    session,
                    product.id,
                    [AlertType.LOW_STOCK, AlertType.OUT_OF_STOCK],
                    ref,
                )
                session.add(
                    Alert(
                        shop_id=product.shop_id,
                        product_id=product.id,
                        alert_type=AlertType.PAST_PRODUCT,
                        severity=AlertSeverity.CRITICAL,
                        title=f"{product.name} moved to past products",
                        message=(
                            f"{product.name} was moved to past products because it "
                            f"stayed out of stock for 3 days"
                        ),
                        is_read=False,
                        is_resolved=False,
                    )
                )
                log_audit(
                    session,
                    actor_id=None,
                    shop_id=product.shop_id,
                    action="product.auto_past",
                    entity_type="product",
                    entity_id=product.id,
                    old_values={"status": ProductStatus.ACTIVE.value},
                    new_values={
                        "status": ProductStatus.PAST.value,
                        "out_of_stock_since": since.isoformat(),
                    },
                )
                result["action"] = "moved_to_past"
                result["notifications_created"] = 1
                schedule_event(
                    session,
                    "product_status_changed",
                    shop_id=product.shop_id,
                    entity_id=product.id,
                )
                schedule_event(
                    session,
                    "inventory_changed",
                    shop_id=product.shop_id,
                    entity_id=product.id,
                )
            else:
                sent = product.out_of_stock_notifications_sent
                new_sent = sent
                title = ""
                message = ""

                if sent < 1:
                    new_sent = 1
                    title = f"{product.name} is out of stock"
                    message = (
                        f"{product.name} is out of stock. "
                        f"3 days left before it is moved to past products."
                    )
                elif elapsed_hours >= 48 and sent < 3:
                    new_sent = 3
                    title = f"{product.name} still out of stock (Reminder 3/3)"
                    message = (
                        f"{product.name} has been out of stock for 2 days. "
                        f"1 day left before it is moved to past products."
                    )
                elif elapsed_hours >= 24 and sent < 2:
                    new_sent = 2
                    title = f"{product.name} still out of stock (Reminder 2/3)"
                    message = (
                        f"{product.name} has been out of stock for 1 day. "
                        f"2 days left before it is moved to past products."
                    )

                if new_sent > sent:
                    product.out_of_stock_notifications_sent = new_sent
                    session.add(
                        Alert(
                            shop_id=product.shop_id,
                            product_id=product.id,
                            alert_type=AlertType.OUT_OF_STOCK,
                            severity=AlertSeverity.CRITICAL,
                            title=title,
                            message=message,
                            is_read=False,
                            is_resolved=False,
                        )
                    )
                    result["action"] = f"oos_notification_{new_sent}"
                    result["notifications_created"] = 1

        # --- Case 2: LOW STOCK (0 < sellable <= min_stock) ---
        elif status_label == "low_stock":
            if product.out_of_stock_since is not None or product.out_of_stock_notifications_sent > 0:
                product.out_of_stock_since = None
                product.out_of_stock_notifications_sent = 0
                _resolve_open_alerts(session, product.id, [AlertType.OUT_OF_STOCK], ref)

            if not _has_open_alert(session, product.id, AlertType.LOW_STOCK):
                session.add(
                    Alert(
                        shop_id=product.shop_id,
                        product_id=product.id,
                        alert_type=AlertType.LOW_STOCK,
                        severity=AlertSeverity.WARNING,
                        title=f"{product.name} is low on stock",
                        message=(
                            f"{product.name} is low on stock: {sellable} left "
                            f"(minimum {product.min_stock})"
                        ),
                        is_read=False,
                        is_resolved=False,
                    )
                )
                result["action"] = "low_stock_notified"
                result["notifications_created"] = 1

        # --- Case 3: IN STOCK (sellable > min_stock) ---
        else:
            had_cycle = (
                product.out_of_stock_since is not None
                or product.out_of_stock_notifications_sent > 0
            )
            product.out_of_stock_since = None
            product.out_of_stock_notifications_sent = 0
            resolved = _resolve_open_alerts(
                session,
                product.id,
                [AlertType.LOW_STOCK, AlertType.OUT_OF_STOCK],
                ref,
            )
            if had_cycle or resolved > 0:
                result["action"] = "resolved"

        if owns_session:
            session.commit()
        else:
            session.flush()
        return result
    except Exception:
        if owns_session:
            session.rollback()
        raise
    finally:
        if owns_session:
            session.close()


def run_scheduled_check(
    db: Session | None = None,
    *,
    now: datetime | None = None,
) -> dict[str, int]:
    """Run check_product across all ACTIVE products."""
    owns_session = db is None
    session = SessionLocal() if owns_session else db
    ref = _utc_now(now)

    summary = {
        "checked": 0,
        "notifications_created": 0,
        "moved_to_past": 0,
        "resolved": 0,
    }
    try:
        active_ids = session.scalars(
            select(Product.id)
            .where(Product.status == ProductStatus.ACTIVE, Product.is_demo.is_(False))
            .order_by(Product.id.asc())
        ).all()

        for pid in active_ids:
            res = check_product(pid, db=session, now=ref)
            summary["checked"] += 1
            summary["notifications_created"] += int(res.get("notifications_created", 0))
            if res.get("action") == "moved_to_past":
                summary["moved_to_past"] += 1
            elif res.get("action") == "resolved":
                summary["resolved"] += 1

        if owns_session:
            session.commit()
        else:
            session.flush()
        return summary
    except Exception:
        if owns_session:
            session.rollback()
        raise
    finally:
        if owns_session:
            session.close()


def _scheduled_job() -> None:
    try:
        stats = run_scheduled_check()
        logger.info("[inventory_agent] Scheduled check complete: %s", stats)
    except Exception as exc:  # pragma: no cover - defensive scheduler guard
        logger.exception("[inventory_agent] Scheduled check failed: %s", exc)


def start_scheduler() -> None:
    """Start the single BackgroundScheduler instance (safe across uvicorn reloads)."""
    global _scheduler
    if not settings.ENABLE_SCHEDULER:
        return
    if os.getenv("PYTEST_CURRENT_TEST"):
        return
    if _scheduler is not None and _scheduler.running:
        return

    interval = max(1, int(settings.INVENTORY_AGENT_INTERVAL_MINUTES))
    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.add_job(
        _scheduled_job,
        trigger="interval",
        minutes=interval,
        id="inventory_monitoring_agent",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    _scheduler = scheduler
    print(f"[inventory_agent] Scheduler started (interval: every {interval} min).")


def stop_scheduler() -> None:
    """Gracefully stop the scheduler on application shutdown."""
    global _scheduler
    if _scheduler is not None:
        if _scheduler.running:
            _scheduler.shutdown(wait=False)
        _scheduler = None
