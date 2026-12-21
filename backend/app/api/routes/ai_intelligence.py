"""Manager-only API endpoints for AI Intelligence (/api/manager/ai-intelligence)."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_shop_id, require_roles
from app.db.session import get_db
from app.models.enums import UserRole
from app.models.user import User
from app.services.ai_intelligence_service import (
    answer_chatbot_question,
    compute_forecasts,
    compute_reorder_suggestions,
    compute_sales_calendar,
    compute_summary,
    list_ai_notifications,
    sync_ai_notifications,
    verify_predictions_against_csv,
)

router = APIRouter(prefix="/manager/ai-intelligence", tags=["manager-ai-intelligence"])


class ChatQuestionRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=500)


@router.get("/summary")
def get_ai_intelligence_summary(
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return compute_summary(db, shop_id)


@router.get("/forecasts")
def get_ai_intelligence_forecasts(
    days: int = Query(default=7, ge=7, le=30),
    product_id: Optional[str] = Query(default=None, max_length=32),
    _: User = Depends(require_roles(UserRole.MANAGER)),
) -> dict[str, Any]:
    return compute_forecasts(days=30 if days >= 30 else 7, product_id=product_id)


@router.get("/reorder")
def get_ai_intelligence_reorder(
    safety_pct: float = Query(default=25.0, ge=0.0, le=100.0),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return compute_reorder_suggestions(db, shop_id, safety_buffer_pct=safety_pct)


@router.get("/notifications")
def get_ai_intelligence_notifications(
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return list_ai_notifications(db, shop_id)


@router.post("/notifications/sync")
def sync_ai_intelligence_notifications(
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return sync_ai_notifications(db, shop_id)


@router.get("/sales-calendar")
def get_ai_intelligence_sales_calendar(
    _: User = Depends(require_roles(UserRole.MANAGER)),
) -> dict[str, Any]:
    return compute_sales_calendar()


@router.post("/chat")
def ask_ai_intelligence_chatbot(
    payload: ChatQuestionRequest,
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return answer_chatbot_question(db, shop_id, payload.question)


@router.get("/verify-csv")
def verify_ai_forecast_csv(
    _: User = Depends(require_roles(UserRole.MANAGER)),
) -> dict[str, Any]:
    return verify_predictions_against_csv()
