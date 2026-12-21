"""Manager-only AI Insights, Agent Control, Stock Plan, and Festival Calendar routes."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.base import get_agent, get_or_create_agent_setting, list_agents
from app.agents.festival_planner_agent import festival_planner_agent
from app.agents.inventory_adapter import inventory_monitoring_agent  # noqa: F401
from app.agents.scheduler import reschedule_agent
from app.agents.weekly_sales_agent import weekly_sales_agent
from app.api.deps import get_current_shop_id, require_roles
from app.core.config import settings
from app.db.session import get_db
from app.models.analytics import (
    AIRecommendation,
    AIReport,
    AgentRun,
    AgentSetting,
    Festival,
    ProductFestivalTag,
)
from app.models.catalog import Category, Product
from app.models.enums import (
    AgentRunTrigger,
    FestivalTagSource,
    RecommendationStatus,
    RecommendationType,
    UserRole,
)
from app.models.user import User
from app.services.festival_calendar import seed_festivals_for_shop
from app.services.llm_client import get_llm_status
from app.services.sales_query import today_in_store_tz

router = APIRouter(prefix="/manager/ai", tags=["manager-ai"])


def _is_production() -> bool:
    return (settings.ENVIRONMENT or "development").strip().lower() == "production"


def _allow_demo(include_demo: bool) -> bool:
    return bool(include_demo) and not _is_production()


def _serialize_run(r: AgentRun) -> dict[str, Any]:
    duration_ms = None
    if r.started_at and r.finished_at:
        duration_ms = int((r.finished_at - r.started_at).total_seconds() * 1000)
    return {
        "id": r.id,
        "agent_key": r.agent_key,
        "trigger": r.trigger.value,
        "status": r.status.value,
        "started_at": r.started_at.isoformat(),
        "finished_at": r.finished_at.isoformat() if r.finished_at else None,
        "duration_ms": duration_ms,
        "params_json": r.params_json or {},
        "summary": r.summary,
        "error": r.error,
    }


def _serialize_rec(
    r: AIRecommendation,
    prod_names: dict[int, str],
    fest_names: dict[int, str],
    cat_names: dict[int, str],
) -> dict[str, Any]:
    return {
        "id": r.id,
        "report_id": r.report_id,
        "agent_key": r.agent_key,
        "product_id": r.product_id,
        "product_name": prod_names.get(r.product_id) if r.product_id else None,
        "category_id": r.category_id,
        "category_name": cat_names.get(r.category_id) if r.category_id else None,
        "festival_id": r.festival_id,
        "festival_name": fest_names.get(r.festival_id) if r.festival_id else None,
        "type": r.type.value,
        "title": r.title,
        "suggested_quantity": r.suggested_quantity,
        "current_stock": r.current_stock,
        "reason_text": r.reason_text,
        "evidence_json": r.evidence_json or {},
        "confidence": r.confidence.value if r.confidence else "LOW",
        "status": r.status.value,
        "decided_by": r.decided_by,
        "decided_at": r.decided_at.isoformat() if r.decided_at else None,
        "dismiss_reason": r.dismiss_reason,
        "due_date": r.due_date.isoformat() if r.due_date else None,
        "plan_done": r.plan_done,
        "plan_done_at": r.plan_done_at.isoformat() if r.plan_done_at else None,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


def _name_maps(db: Session, shop_id: int) -> tuple[dict[int, str], dict[int, str], dict[int, str]]:
    prods = {
        int(pid): str(name)
        for pid, name in db.execute(select(Product.id, Product.name).where(Product.shop_id == shop_id)).all()
    }
    fests = {
        int(fid): str(name)
        for fid, name in db.execute(select(Festival.id, Festival.name).where(Festival.shop_id == shop_id)).all()
    }
    cats = {
        int(cid): str(name)
        for cid, name in db.execute(select(Category.id, Category.name).where(Category.shop_id == shop_id)).all()
    }
    return prods, fests, cats


def _serialize_report(r: AIReport) -> dict[str, Any]:
    return {
        "id": r.id,
        "agent_key": r.agent_key,
        "title": r.title,
        "report_type": r.report_type,
        "summary": r.summary,
        "narrative": r.narrative or r.summary,
        "facts_json": r.facts_json or r.content_json or {},
        "llm_provider_used": r.llm_provider_used or "template",
        "confidence": r.confidence.value if r.confidence else "LOW",
        "includes_demo": bool(r.includes_demo),
        "period_start": r.period_start.isoformat() if r.period_start else None,
        "period_end": r.period_end.isoformat() if r.period_end else None,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


# --- Schemas ---
class AgentSettingUpdate(BaseModel):
    enabled: Optional[bool] = None
    schedule_config: Optional[dict[str, Any]] = None
    params_json: Optional[dict[str, Any]] = None


class RunAgentRequest(BaseModel):
    include_demo: bool = False


class DismissRequest(BaseModel):
    reason: Optional[str] = Field(default=None, max_length=500)


class PlanDoneRequest(BaseModel):
    done: bool


class FestivalCreate(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    region: str = Field(default="AP", max_length=64)
    festival_date: date
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    prep_window_days: int = Field(default=14, ge=1, le=90)
    is_active: bool = True
    is_approximate: bool = False
    notes: Optional[str] = Field(default=None, max_length=500)


class FestivalUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    region: Optional[str] = Field(default=None, max_length=64)
    festival_date: Optional[date] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    prep_window_days: Optional[int] = Field(default=None, ge=1, le=90)
    is_active: Optional[bool] = None
    is_approximate: Optional[bool] = None
    notes: Optional[str] = Field(default=None, max_length=500)


class FestivalTagCreate(BaseModel):
    festival_id: Optional[int] = None
    festival_name: str = Field(min_length=2, max_length=150)
    product_ids: list[int] = Field(default_factory=list)
    category_ids: list[int] = Field(default_factory=list)


# --- Overview (Dashboard AI cards) ---
@router.get("/overview")
def get_ai_overview(
    include_demo: bool = Query(default=False),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    use_demo = _allow_demo(include_demo)
    today = today_in_store_tz()

    # Ensure festivals exist so next countdown always works
    seed_festivals_for_shop(db, shop_id, base_year=today.year)
    db.commit()

    latest_weekly = db.scalar(
        select(AIReport)
        .where(
            AIReport.shop_id == shop_id,
            AIReport.agent_key == weekly_sales_agent.agent_key,
            AIReport.includes_demo.is_(use_demo),
        )
        .order_by(AIReport.created_at.desc(), AIReport.id.desc())
        .limit(1)
    )
    best_seller = None
    top_stock_up = None
    if latest_weekly and latest_weekly.facts_json:
        top_u = latest_weekly.facts_json.get("top_by_units") or []
        best_seller = top_u[0] if top_u else None
        su = latest_weekly.facts_json.get("stock_up") or []
        top_stock_up = su[0] if su else None

    next_fest = db.scalar(
        select(Festival)
        .where(
            Festival.shop_id == shop_id,
            Festival.is_active.is_(True),
            Festival.festival_date >= today,
        )
        .order_by(Festival.festival_date.asc())
        .limit(1)
    )
    next_fest_info = None
    if next_fest:
        plan_cnt = len(
            db.scalars(
                select(AIRecommendation.id).where(
                    AIRecommendation.shop_id == shop_id,
                    AIRecommendation.festival_id == next_fest.id,
                    AIRecommendation.status != RecommendationStatus.DISMISSED,
                )
            ).all()
        )
        next_fest_info = {
            "id": next_fest.id,
            "name": next_fest.name,
            "festival_date": next_fest.festival_date.isoformat(),
            "days_until": (next_fest.festival_date - today).days,
            "items_to_plan": plan_cnt,
        }

    return {
        "llm_status": get_llm_status(),
        "is_production": _is_production(),
        "includes_demo": use_demo,
        "best_seller": best_seller,
        "top_stock_up": top_stock_up,
        "next_festival": next_fest_info,
        "latest_weekly_report_id": latest_weekly.id if latest_weekly else None,
        "latest_weekly_report_at": latest_weekly.created_at.isoformat() if latest_weekly else None,
    }


# --- Agents & Control ---
@router.get("/agents")
def list_registered_agents(
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    agents = list_agents()
    out: list[dict[str, Any]] = []
    for ag in agents:
        setting = get_or_create_agent_setting(db, shop_id, ag)
        last_run = db.scalar(
            select(AgentRun)
            .where(AgentRun.shop_id == shop_id, AgentRun.agent_key == ag.agent_key)
            .order_by(AgentRun.started_at.desc(), AgentRun.id.desc())
            .limit(1)
        )
        out.append(
            {
                "agent_key": ag.agent_key,
                "display_name": ag.display_name,
                "description": ag.description,
                "enabled": setting.enabled,
                "schedule_config": setting.schedule_config or ag.default_schedule,
                "params_json": {**ag.default_params, **(setting.params_json or {})},
                "default_params": ag.default_params,
                "last_run": _serialize_run(last_run) if last_run else None,
            }
        )
    db.commit()

    recent_runs = db.scalars(
        select(AgentRun)
        .where(AgentRun.shop_id == shop_id)
        .order_by(AgentRun.started_at.desc(), AgentRun.id.desc())
        .limit(40)
    ).all()

    return {
        "llm_status": get_llm_status(),
        "timezone": settings.STORE_TIMEZONE,
        "is_production": _is_production(),
        "agents": out,
        "recent_runs": [_serialize_run(r) for r in recent_runs],
    }


@router.put("/agents/{agent_key}")
def update_agent_setting(
    agent_key: str,
    payload: AgentSettingUpdate,
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        agent = get_agent(agent_key)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found.") from exc

    setting = get_or_create_agent_setting(db, shop_id, agent)
    if payload.enabled is not None:
        setting.enabled = payload.enabled
    if payload.schedule_config is not None:
        setting.schedule_config = {**(setting.schedule_config or {}), **payload.schedule_config}
        reschedule_agent(agent_key, setting.schedule_config)
    if payload.params_json is not None:
        setting.params_json = {**(setting.params_json or {}), **payload.params_json}
    setting.updated_by = manager.id
    db.commit()
    db.refresh(setting)
    return {
        "agent_key": agent_key,
        "enabled": setting.enabled,
        "schedule_config": setting.schedule_config,
        "params_json": {**agent.default_params, **(setting.params_json or {})},
    }


@router.post("/agents/{agent_key}/run")
def run_agent_manually(
    agent_key: str,
    payload: RunAgentRequest | None = None,
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        agent = get_agent(agent_key)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found.") from exc

    use_demo = _allow_demo(bool(payload.include_demo) if payload else False)
    result = agent.run(
        db,
        shop_id,
        trigger=AgentRunTrigger.MANUAL,
        include_demo=use_demo,
    )
    db.commit()
    return result


@router.get("/runs")
def list_agent_runs(
    agent_key: Optional[str] = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    filters = [AgentRun.shop_id == shop_id]
    if agent_key:
        filters.append(AgentRun.agent_key == agent_key)
    runs = db.scalars(
        select(AgentRun)
        .where(*filters)
        .order_by(AgentRun.started_at.desc(), AgentRun.id.desc())
        .limit(limit)
    ).all()
    return [_serialize_run(r) for r in runs]


# --- Reports ---
@router.get("/reports")
def list_reports(
    agent_key: Optional[str] = Query(default=None),
    include_demo: bool = Query(default=False),
    limit: int = Query(default=20, ge=1, le=50),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    use_demo = _allow_demo(include_demo)
    filters = [AIReport.shop_id == shop_id, AIReport.includes_demo.is_(use_demo)]
    if agent_key:
        filters.append(AIReport.agent_key == agent_key)
    reports = db.scalars(
        select(AIReport)
        .where(*filters)
        .order_by(AIReport.created_at.desc(), AIReport.id.desc())
        .limit(limit)
    ).all()
    return [_serialize_report(r) for r in reports]


@router.get("/reports/{report_id}")
def get_report_detail(
    report_id: int,
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    report = db.scalar(
        select(AIReport).where(AIReport.id == report_id, AIReport.shop_id == shop_id)
    )
    if report is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")
    recs = db.scalars(
        select(AIRecommendation)
        .where(AIRecommendation.report_id == report.id, AIRecommendation.shop_id == shop_id)
        .order_by(AIRecommendation.id.asc())
    ).all()
    p_map, f_map, c_map = _name_maps(db, shop_id)
    return {
        **_serialize_report(report),
        "recommendations": [_serialize_rec(r, p_map, f_map, c_map) for r in recs],
    }


# --- Recommendations & Stock Plan ---
@router.get("/recommendations")
def list_recommendations(
    agent_key: Optional[str] = Query(default=None),
    festival_id: Optional[int] = Query(default=None),
    rec_status: Optional[RecommendationStatus] = Query(default=None, alias="status"),
    rec_type: Optional[RecommendationType] = Query(default=None, alias="type"),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    filters = [AIRecommendation.shop_id == shop_id]
    if agent_key:
        filters.append(AIRecommendation.agent_key == agent_key)
    if festival_id is not None:
        filters.append(AIRecommendation.festival_id == festival_id)
    if rec_status is not None:
        filters.append(AIRecommendation.status == rec_status)
    if rec_type is not None:
        filters.append(AIRecommendation.type == rec_type)

    rows = db.scalars(
        select(AIRecommendation)
        .where(*filters)
        .order_by(AIRecommendation.created_at.desc(), AIRecommendation.id.desc())
        .limit(200)
    ).all()
    p_map, f_map, c_map = _name_maps(db, shop_id)
    return [_serialize_rec(r, p_map, f_map, c_map) for r in rows]


@router.post("/recommendations/{rec_id}/accept")
def accept_recommendation(
    rec_id: int,
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Accept an advisory recommendation into the Stock Plan list (NEVER changes stock or orders)."""
    rec = db.scalar(
        select(AIRecommendation).where(
            AIRecommendation.id == rec_id,
            AIRecommendation.shop_id == shop_id,
        )
    )
    if rec is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recommendation not found.")
    rec.status = RecommendationStatus.ACCEPTED
    rec.decided_by = manager.id
    rec.decided_at = datetime.now(timezone.utc)
    if rec.due_date is None:
        rec.due_date = today_in_store_tz() + timedelta(days=7)
    db.commit()
    p_map, f_map, c_map = _name_maps(db, shop_id)
    return _serialize_rec(rec, p_map, f_map, c_map)


@router.post("/recommendations/{rec_id}/dismiss")
def dismiss_recommendation(
    rec_id: int,
    payload: DismissRequest | None = None,
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rec = db.scalar(
        select(AIRecommendation).where(
            AIRecommendation.id == rec_id,
            AIRecommendation.shop_id == shop_id,
        )
    )
    if rec is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recommendation not found.")
    rec.status = RecommendationStatus.DISMISSED
    rec.decided_by = manager.id
    rec.decided_at = datetime.now(timezone.utc)
    rec.dismiss_reason = payload.reason.strip() if payload and payload.reason and payload.reason.strip() else None
    db.commit()
    p_map, f_map, c_map = _name_maps(db, shop_id)
    return _serialize_rec(rec, p_map, f_map, c_map)


@router.patch("/recommendations/{rec_id}/plan-done")
def toggle_plan_done(
    rec_id: int,
    payload: PlanDoneRequest,
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rec = db.scalar(
        select(AIRecommendation).where(
            AIRecommendation.id == rec_id,
            AIRecommendation.shop_id == shop_id,
        )
    )
    if rec is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recommendation not found.")
    rec.plan_done = payload.done
    rec.plan_done_at = datetime.now(timezone.utc) if payload.done else None
    db.commit()
    p_map, f_map, c_map = _name_maps(db, shop_id)
    return _serialize_rec(rec, p_map, f_map, c_map)


@router.get("/stock-plan")
def get_stock_plan(
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(AIRecommendation)
        .where(
            AIRecommendation.shop_id == shop_id,
            AIRecommendation.status == RecommendationStatus.ACCEPTED,
        )
        .order_by(AIRecommendation.plan_done.asc(), AIRecommendation.due_date.asc().nullslast())
    ).all()
    p_map, f_map, c_map = _name_maps(db, shop_id)
    return [_serialize_rec(r, p_map, f_map, c_map) for r in rows]


# --- Festival Calendar & Tagging ---
@router.get("/festivals")
def list_festivals(
    upcoming_only: bool = Query(default=False),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    today = today_in_store_tz()
    seed_festivals_for_shop(db, shop_id, base_year=today.year)
    db.commit()

    filters = [Festival.shop_id == shop_id]
    if upcoming_only:
        filters.append(Festival.festival_date >= today - timedelta(days=7))
        filters.append(Festival.is_active.is_(True))
    fests = db.scalars(
        select(Festival).where(*filters).order_by(Festival.festival_date.asc())
    ).all()
    return [
        {
            "id": f.id,
            "name": f.name,
            "region": f.region,
            "start_date": f.start_date.isoformat(),
            "end_date": f.end_date.isoformat() if f.end_date else f.festival_date.isoformat(),
            "festival_date": f.festival_date.isoformat(),
            "prep_window_days": f.prep_window_days,
            "year": f.year,
            "is_active": f.is_active,
            "source": f.source,
            "is_approximate": f.is_approximate,
            "notes": f.notes,
            "days_until": (f.festival_date - today).days,
        }
        for f in fests
    ]


@router.post("/festivals", status_code=status.HTTP_201_CREATED)
def create_festival(
    payload: FestivalCreate,
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    start_d = payload.start_date or (payload.festival_date - timedelta(days=payload.prep_window_days))
    fest = Festival(
        shop_id=shop_id,
        name=payload.name.strip(),
        region=payload.region.strip() or "AP",
        start_date=start_d,
        end_date=payload.end_date or payload.festival_date,
        festival_date=payload.festival_date,
        prep_window_days=payload.prep_window_days,
        year=payload.festival_date.year,
        is_active=payload.is_active,
        source="MANAGER",
        is_approximate=payload.is_approximate,
        notes=payload.notes,
    )
    db.add(fest)
    db.commit()
    db.refresh(fest)
    return {
        "id": fest.id,
        "name": fest.name,
        "region": fest.region,
        "festival_date": fest.festival_date.isoformat(),
        "start_date": fest.start_date.isoformat(),
        "end_date": fest.end_date.isoformat() if fest.end_date else fest.festival_date.isoformat(),
        "prep_window_days": fest.prep_window_days,
        "year": fest.year,
        "is_active": fest.is_active,
        "source": fest.source,
        "is_approximate": fest.is_approximate,
        "notes": fest.notes,
    }


@router.put("/festivals/{festival_id}")
def update_festival(
    festival_id: int,
    payload: FestivalUpdate,
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    fest = db.scalar(
        select(Festival).where(Festival.id == festival_id, Festival.shop_id == shop_id)
    )
    if fest is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Festival not found.")
    data = payload.model_dump(exclude_unset=True)
    for k, v in data.items():
        setattr(fest, k, v.strip() if isinstance(v, str) else v)
    if "festival_date" in data and data["festival_date"]:
        fest.year = data["festival_date"].year
        if "start_date" not in data:
            fest.start_date = fest.festival_date - timedelta(days=fest.prep_window_days)
    elif "prep_window_days" in data and "start_date" not in data:
        fest.start_date = fest.festival_date - timedelta(days=fest.prep_window_days)
    fest.is_approximate = payload.is_approximate if payload.is_approximate is not None else False
    db.commit()
    db.refresh(fest)
    return {
        "id": fest.id,
        "name": fest.name,
        "region": fest.region,
        "festival_date": fest.festival_date.isoformat(),
        "start_date": fest.start_date.isoformat(),
        "end_date": fest.end_date.isoformat() if fest.end_date else fest.festival_date.isoformat(),
        "prep_window_days": fest.prep_window_days,
        "year": fest.year,
        "is_active": fest.is_active,
        "source": fest.source,
        "is_approximate": fest.is_approximate,
        "notes": fest.notes,
    }


@router.delete("/festivals/{festival_id}")
def disable_festival(
    festival_id: int,
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    fest = db.scalar(
        select(Festival).where(Festival.id == festival_id, Festival.shop_id == shop_id)
    )
    if fest is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Festival not found.")
    fest.is_active = False
    db.commit()
    return {"id": fest.id, "is_active": False}


@router.get("/festival-tags")
def list_festival_tags(
    festival_name: Optional[str] = Query(default=None),
    product_id: Optional[int] = Query(default=None),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    filters = [ProductFestivalTag.shop_id == shop_id]
    if festival_name:
        filters.append(ProductFestivalTag.festival_name.ilike(festival_name.strip()))
    if product_id is not None:
        filters.append(ProductFestivalTag.product_id == product_id)
    tags = db.scalars(select(ProductFestivalTag).where(*filters)).all()
    p_map, _, c_map = _name_maps(db, shop_id)
    return [
        {
            "id": t.id,
            "product_id": t.product_id,
            "product_name": p_map.get(t.product_id) if t.product_id else None,
            "category_id": t.category_id,
            "category_name": c_map.get(t.category_id) if t.category_id else None,
            "festival_id": t.festival_id,
            "festival_name": t.festival_name,
            "source": t.source.value,
        }
        for t in tags
    ]


@router.post("/festival-tags", status_code=status.HTTP_201_CREATED)
def create_festival_tags(
    payload: FestivalTagCreate,
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if not payload.product_ids and not payload.category_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Select at least one product or category to tag.",
        )
    created = 0
    fname = payload.festival_name.strip()
    existing = db.scalars(
        select(ProductFestivalTag).where(
            ProductFestivalTag.shop_id == shop_id,
            ProductFestivalTag.festival_name.ilike(fname),
        )
    ).all()
    existing_pids = {t.product_id for t in existing if t.product_id is not None}
    existing_cids = {t.category_id for t in existing if t.category_id is not None and t.product_id is None}

    for pid in payload.product_ids:
        if pid in existing_pids:
            continue
        db.add(
            ProductFestivalTag(
                shop_id=shop_id,
                product_id=pid,
                festival_id=payload.festival_id,
                festival_name=fname,
                source=FestivalTagSource.MANAGER,
            )
        )
        created += 1

    for cid in payload.category_ids:
        if cid in existing_cids:
            continue
        db.add(
            ProductFestivalTag(
                shop_id=shop_id,
                category_id=cid,
                festival_id=payload.festival_id,
                festival_name=fname,
                source=FestivalTagSource.MANAGER,
            )
        )
        created += 1

    db.commit()
    return {"created": created, "festival_name": fname}


@router.delete("/festival-tags/{tag_id}")
def delete_festival_tag(
    tag_id: int,
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    tag = db.scalar(
        select(ProductFestivalTag).where(
            ProductFestivalTag.id == tag_id,
            ProductFestivalTag.shop_id == shop_id,
        )
    )
    if tag is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tag not found.")
    db.delete(tag)
    db.commit()
    return {"deleted": tag_id}
