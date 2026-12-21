"""Adapter registering the existing deterministic Inventory Monitoring Agent in the registry.

Does NOT alter `inventory_agent.py` behavior in any way.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.agents.base import BaseAgent, register_agent
from app.agents.inventory_agent import run_scheduled_check
from app.core.config import settings
from app.models.analytics import AgentRun
from app.models.enums import AgentRunTrigger


class InventoryMonitoringAgent(BaseAgent):
    agent_key = "inventory_monitoring"
    display_name = "Inventory Monitoring Agent"
    description = (
        "Watches active stock levels for low stock, out-of-stock reminders, "
        "and moves items out of stock for 72h to Past Products."
    )
    default_schedule = {
        "type": "interval",
        "interval_minutes": int(settings.INVENTORY_AGENT_INTERVAL_MINUTES),
    }
    default_params = {
        "interval_minutes": int(settings.INVENTORY_AGENT_INTERVAL_MINUTES),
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
        stats = run_scheduled_check(db=db, now=now)
        summary = (
            f"Checked {stats['checked']} active products: "
            f"{stats['notifications_created']} alerts, "
            f"{stats['moved_to_past']} moved to past, "
            f"{stats['resolved']} resolved."
        )
        return summary, {"stats": stats}


inventory_monitoring_agent = register_agent(InventoryMonitoringAgent())
