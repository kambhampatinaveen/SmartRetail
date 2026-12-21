"""Unified single-instance APScheduler using STORE_TIMEZONE (Asia/Kolkata).

Ensures no duplicate jobs on uvicorn reload and respects Agent Control settings.
"""

from __future__ import annotations

import logging
import os
from typing import Any
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import select

from app.agents.base import get_agent, get_or_create_agent_setting
from app.agents.festival_planner_agent import festival_planner_agent
from app.agents.inventory_adapter import inventory_monitoring_agent
from app.agents.weekly_sales_agent import weekly_sales_agent
from app.core.bootstrap import get_default_shop
from app.core.config import settings
from app.db.session import SessionLocal
from app.models.analytics import AIReport
from app.models.enums import AgentRunTrigger

logger = logging.getLogger(__name__)

_scheduler: BackgroundScheduler | None = None


def _run_agent_job(agent_key: str, trigger: AgentRunTrigger = AgentRunTrigger.SCHEDULE) -> None:
    db = SessionLocal()
    try:
        shop = get_default_shop(db)
        agent = get_agent(agent_key)
        res = agent.run(db, shop.id, trigger=trigger)
        db.commit()
        logger.info("[scheduler] %s finished: %s", agent_key, res.get("status"))
    except Exception as exc:  # pragma: no cover - defensive scheduler guard
        db.rollback()
        logger.exception("[scheduler] %s failed: %s", agent_key, exc)
    finally:
        db.close()


def _bootstrap_first_weekly_report_if_missing() -> None:
    """Automatic first run of Agent 1 if no weekly report exists yet."""
    db = SessionLocal()
    try:
        shop = get_default_shop(db)
        existing = db.scalar(
            select(AIReport.id).where(
                AIReport.shop_id == shop.id,
                AIReport.agent_key == weekly_sales_agent.agent_key,
            )
        )
        if existing is None:
            weekly_sales_agent.run(db, shop.id, trigger=AgentRunTrigger.SCHEDULE)
            db.commit()
    except Exception as exc:  # pragma: no cover
        db.rollback()
        logger.warning("[scheduler] Initial weekly report skipped: %s", exc)
    finally:
        db.close()


def _register_jobs(scheduler: BackgroundScheduler) -> None:
    tz = ZoneInfo(settings.STORE_TIMEZONE)
    inv_interval = max(1, int(settings.INVENTORY_AGENT_INTERVAL_MINUTES))
    wk_sched: dict[str, Any] = dict(weekly_sales_agent.default_schedule)
    fest_sched: dict[str, Any] = dict(festival_planner_agent.default_schedule)

    db = SessionLocal()
    try:
        shop = get_default_shop(db)
        inv_s = get_or_create_agent_setting(db, shop.id, inventory_monitoring_agent)
        if inv_s.schedule_config and inv_s.schedule_config.get("interval_minutes"):
            inv_interval = max(1, int(inv_s.schedule_config["interval_minutes"]))
        wk_s = get_or_create_agent_setting(db, shop.id, weekly_sales_agent)
        if wk_s.schedule_config:
            wk_sched.update(wk_s.schedule_config)
        fest_s = get_or_create_agent_setting(db, shop.id, festival_planner_agent)
        if fest_s.schedule_config:
            fest_sched.update(fest_s.schedule_config)
        db.commit()
    except Exception:
        db.rollback()
    finally:
        db.close()

    scheduler.add_job(
        _run_agent_job,
        args=["inventory_monitoring", AgentRunTrigger.SCHEDULE],
        trigger="interval",
        minutes=inv_interval,
        id="inventory_monitoring_agent",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        _run_agent_job,
        args=["weekly_sales", AgentRunTrigger.SCHEDULE],
        trigger="cron",
        day_of_week=str(wk_sched.get("day_of_week", "mon")),
        hour=int(wk_sched.get("hour", 9)),
        minute=int(wk_sched.get("minute", 0)),
        timezone=tz,
        id="weekly_sales_agent",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        _run_agent_job,
        args=["festival_planner", AgentRunTrigger.SCHEDULE],
        trigger="cron",
        day=int(fest_sched.get("day", 1)),
        hour=int(fest_sched.get("hour", 9)),
        minute=int(fest_sched.get("minute", 0)),
        timezone=tz,
        id="festival_planner_agent",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        _run_agent_job,
        args=["festival_planner", AgentRunTrigger.EVENT],
        trigger="cron",
        hour=9,
        minute=5,
        timezone=tz,
        id="festival_planner_daily_check",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )


def get_scheduler() -> BackgroundScheduler | None:
    return _scheduler


def start_scheduler() -> None:
    """Start the single BackgroundScheduler instance (safe across uvicorn reloads)."""
    global _scheduler
    if not settings.ENABLE_SCHEDULER:
        return
    if os.getenv("PYTEST_CURRENT_TEST"):
        return
    if _scheduler is not None and _scheduler.running:
        return

    tz = ZoneInfo(settings.STORE_TIMEZONE)
    scheduler = BackgroundScheduler(timezone=tz)
    _register_jobs(scheduler)
    scheduler.start()
    _scheduler = scheduler
    _bootstrap_first_weekly_report_if_missing()
    print(f"[scheduler] Started single APScheduler instance ({settings.STORE_TIMEZONE}).")


def reschedule_agent(agent_key: str, schedule_config: dict[str, Any]) -> None:
    """Update a live scheduler job when Agent Control settings change."""
    if _scheduler is None or not _scheduler.running:
        return
    tz = ZoneInfo(settings.STORE_TIMEZONE)
    if agent_key == "inventory_monitoring":
        interval = max(1, int(schedule_config.get("interval_minutes", settings.INVENTORY_AGENT_INTERVAL_MINUTES)))
        _scheduler.add_job(
            _run_agent_job,
            args=["inventory_monitoring", AgentRunTrigger.SCHEDULE],
            trigger="interval",
            minutes=interval,
            id="inventory_monitoring_agent",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
    elif agent_key == "weekly_sales":
        _scheduler.add_job(
            _run_agent_job,
            args=["weekly_sales", AgentRunTrigger.SCHEDULE],
            trigger="cron",
            day_of_week=str(schedule_config.get("day_of_week", "mon")),
            hour=int(schedule_config.get("hour", 9)),
            minute=int(schedule_config.get("minute", 0)),
            timezone=tz,
            id="weekly_sales_agent",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
    elif agent_key == "festival_planner":
        _scheduler.add_job(
            _run_agent_job,
            args=["festival_planner", AgentRunTrigger.SCHEDULE],
            trigger="cron",
            day=int(schedule_config.get("day", 1)),
            hour=int(schedule_config.get("hour", 9)),
            minute=int(schedule_config.get("minute", 0)),
            timezone=tz,
            id="festival_planner_agent",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        if _scheduler.running:
            _scheduler.shutdown(wait=False)
        _scheduler = None
