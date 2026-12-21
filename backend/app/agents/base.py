"""Small advisory agent framework: BaseAgent, AgentSettings helpers, and Registry."""

from __future__ import annotations

import logging
import traceback
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.analytics import AgentRun, AgentSetting
from app.models.enums import AgentRunStatus, AgentRunTrigger

logger = logging.getLogger(__name__)


def utc_now(now: Optional[datetime] = None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def get_or_create_agent_setting(
    db: Session,
    shop_id: int,
    agent: "BaseAgent",
) -> AgentSetting:
    row = db.scalar(
        select(AgentSetting).where(
            AgentSetting.shop_id == shop_id,
            AgentSetting.agent_key == agent.agent_key,
        )
    )
    if row is None:
        row = AgentSetting(
            shop_id=shop_id,
            agent_key=agent.agent_key,
            enabled=True,
            schedule_config=dict(agent.default_schedule),
            params_json=dict(agent.default_params),
        )
        db.add(row)
        db.flush()
    return row


class BaseAgent(ABC):
    """Minimal base class wrapping every agent execution with an `agent_runs` audit row."""

    agent_key: str
    display_name: str
    description: str
    default_schedule: dict[str, Any] = {}
    default_params: dict[str, Any] = {}

    def merged_params(
        self,
        setting: AgentSetting,
        override: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        merged = dict(self.default_params)
        if setting.params_json:
            merged.update(setting.params_json)
        if override:
            merged.update(override)
        return merged

    @abstractmethod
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
        """Execute agent logic. Returns `(summary_text, metadata_dict)`."""

    def run(
        self,
        db: Session,
        shop_id: int,
        trigger: AgentRunTrigger | str = AgentRunTrigger.MANUAL,
        *,
        now: Optional[datetime] = None,
        params_override: Optional[dict[str, Any]] = None,
        include_demo: bool = False,
        respect_enabled: bool = True,
    ) -> dict[str, Any]:
        ref = utc_now(now)
        trig = (
            trigger
            if isinstance(trigger, AgentRunTrigger)
            else AgentRunTrigger(str(trigger).upper())
        )
        setting = get_or_create_agent_setting(db, shop_id, self)
        params = self.merged_params(setting, params_override)
        params_recorded = {**params, "include_demo": bool(include_demo)}

        run_row = AgentRun(
            shop_id=shop_id,
            agent_key=self.agent_key,
            trigger=trig,
            status=AgentRunStatus.RUNNING,
            started_at=ref,
            params_json=params_recorded,
        )
        db.add(run_row)
        db.flush()

        if respect_enabled and not setting.enabled:
            run_row.status = AgentRunStatus.SKIPPED
            run_row.finished_at = utc_now(now)
            run_row.summary = f"{self.display_name} is disabled in Agent Control."
            db.flush()
            return {
                "run_id": run_row.id,
                "agent_key": self.agent_key,
                "status": run_row.status.value,
                "summary": run_row.summary,
                "error": None,
            }

        try:
            summary, extra = self.execute(
                db,
                shop_id,
                trigger=trig,
                now=ref,
                params=params,
                include_demo=include_demo,
                run_record=run_row,
            )
            run_row.status = AgentRunStatus.SUCCESS
            run_row.summary = summary
            run_row.finished_at = utc_now(now)
            db.flush()
            return {
                "run_id": run_row.id,
                "agent_key": self.agent_key,
                "status": run_row.status.value,
                "summary": summary,
                "error": None,
                **(extra or {}),
            }
        except Exception as exc:
            logger.exception("[%s] run failed: %s", self.agent_key, exc)
            run_row.status = AgentRunStatus.FAILED
            run_row.error = f"{type(exc).__name__}: {exc}"
            run_row.summary = f"Run failed: {exc}"
            run_row.finished_at = utc_now(now)
            db.flush()
            return {
                "run_id": run_row.id,
                "agent_key": self.agent_key,
                "status": run_row.status.value,
                "summary": run_row.summary,
                "error": run_row.error,
                "traceback": traceback.format_exc(),
            }


_REGISTRY: dict[str, BaseAgent] = {}


def register_agent(agent: BaseAgent) -> BaseAgent:
    _REGISTRY[agent.agent_key] = agent
    return agent


def get_agent(agent_key: str) -> BaseAgent:
    if agent_key not in _REGISTRY:
        raise KeyError(f"Unknown agent_key: {agent_key}")
    return _REGISTRY[agent_key]


def list_agents() -> list[BaseAgent]:
    return list(_REGISTRY.values())
