"""Customer & staff routes for 48-hour online order return requests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.agents.inventory_agent import check_product
from app.api.deps import get_current_shop_id, require_roles
from app.api.routes.orders import _resolve_delivered_at
from app.core.audit import log_audit
from app.db.session import get_db
from app.models.analytics import EmployeeNotification
from app.models.ecommerce import Order, OrderItem, ReturnRequest, ReturnRequestItem
from app.models.enums import OrderStatus, StockMovementType, UserRole
from app.models.inventory import Inventory, StockMovement
from app.models.user import User
from app.services.email_service import (
    bg_send_back_in_stock_emails,
    bg_send_return_decision_email,
    bg_send_return_requested_emails,
)
from app.services.event_bus import schedule_event

customer_router = APIRouter(prefix="/store/orders", tags=["returns"])
staff_router = APIRouter(prefix="/staff/returns", tags=["staff-returns"])

RETURN_WINDOW_HOURS = 48


def _q(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# --- Schemas ---
class ReturnItemCreate(BaseModel):
    order_item_id: int
    quantity: int = Field(..., gt=0, le=999)


class ReturnRequestCreate(BaseModel):
    items: List[ReturnItemCreate] = Field(..., min_length=1)
    reason: str = Field(..., min_length=3, max_length=500)

    @field_validator("reason")
    @classmethod
    def strip_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("Please provide a return reason (at least 3 characters).")
        return cleaned


class ReturnConfirmItemDecision(BaseModel):
    return_item_id: int
    is_sellable: bool


class ReturnConfirmRequest(BaseModel):
    items: List[ReturnConfirmItemDecision] = Field(..., min_length=1)


class ReturnRejectRequest(BaseModel):
    rejection_reason: str = Field(..., min_length=3, max_length=500)

    @field_validator("rejection_reason")
    @classmethod
    def strip_rejection(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("Please provide a rejection reason (at least 3 characters).")
        return cleaned


class ReturnRequestItemResponse(BaseModel):
    id: int
    order_item_id: int
    product_id: int
    product_name: str
    quantity: int
    unit_price: Decimal
    line_total: Decimal
    is_sellable: Optional[bool] = None
    restocked: bool = False


class ReturnRequestResponse(BaseModel):
    id: int
    order_id: int
    order_number: str
    customer_name: str
    customer_email: str
    status: str
    reason: str
    rejection_reason: Optional[str] = None
    refund_amount: Decimal
    reviewed_at: Optional[datetime] = None
    created_at: datetime
    items: List[ReturnRequestItemResponse]


def _load_return_full(db: Session, return_id: int) -> ReturnRequest:
    ret = db.scalar(
        select(ReturnRequest)
        .options(
            joinedload(ReturnRequest.order),
            joinedload(ReturnRequest.customer),
            joinedload(ReturnRequest.items).joinedload(ReturnRequestItem.product),
        )
        .where(ReturnRequest.id == return_id)
    )
    if ret is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Return request not found.")
    return ret


def _serialize_return(ret: ReturnRequest) -> ReturnRequestResponse:
    return ReturnRequestResponse(
        id=ret.id,
        order_id=ret.order_id,
        order_number=ret.order.order_number if ret.order else f"#{ret.order_id}",
        customer_name=ret.customer.full_name if ret.customer else "Customer",
        customer_email=ret.customer.email if ret.customer else "",
        status=ret.status,
        reason=ret.reason,
        rejection_reason=ret.rejection_reason,
        refund_amount=_q(ret.refund_amount),
        reviewed_at=ret.reviewed_at,
        created_at=ret.created_at,
        items=[
            ReturnRequestItemResponse(
                id=i.id,
                order_item_id=i.order_item_id,
                product_id=i.product_id,
                product_name=i.product.name if i.product else f"Product #{i.product_id}",
                quantity=i.quantity,
                unit_price=_q(i.unit_price),
                line_total=_q(i.line_total),
                is_sellable=i.is_sellable,
                restocked=i.restocked,
            )
            for i in ret.items
        ],
    )


# --- Customer Endpoints ---
@customer_router.get("/{order_id}/returns", response_model=List[ReturnRequestResponse])
def list_customer_order_returns(
    order_id: int,
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> List[ReturnRequestResponse]:
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")
    if order.customer_id != customer.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    rows = db.scalars(
        select(ReturnRequest)
        .options(
            joinedload(ReturnRequest.order),
            joinedload(ReturnRequest.customer),
            joinedload(ReturnRequest.items).joinedload(ReturnRequestItem.product),
        )
        .where(ReturnRequest.order_id == order.id)
        .order_by(ReturnRequest.created_at.desc(), ReturnRequest.id.desc())
    ).unique().all()
    return [_serialize_return(r) for r in rows]


@customer_router.post(
    "/{order_id}/returns",
    response_model=ReturnRequestResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_customer_return_request(
    order_id: int,
    payload: ReturnRequestCreate,
    request: Request,
    background_tasks: BackgroundTasks = None,  # type: ignore[assignment]
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> ReturnRequestResponse:
    """Create a return request strictly within 48 hours of delivery/completion."""
    order = db.scalar(
        select(Order)
        .options(joinedload(Order.items), joinedload(Order.status_history))
        .where(Order.id == order_id)
        .with_for_update(of=Order)
    )
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")
    if order.customer_id != customer.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    if order.status not in {OrderStatus.DELIVERED, OrderStatus.COMPLETED}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Returns are allowed only for delivered or completed orders.",
        )

    delivered_at = _resolve_delivered_at(order)
    if delivered_at is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Delivery time is unavailable for this order.",
        )
    d_utc = delivered_at if delivered_at.tzinfo else delivered_at.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) > d_utc + timedelta(hours=RETURN_WINDOW_HOURS):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The 48-hour return window has expired for this order.",
        )

    # Prevent duplicate return request if one is already pending or submitted for the same order
    existing_open = db.scalar(
        select(ReturnRequest.id).where(
            ReturnRequest.order_id == order.id,
            ReturnRequest.status == "REQUESTED",
        )
    )
    if existing_open is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A return request for this order is already pending review.",
        )

    order_item_map = {oi.id: oi for oi in order.items}
    # Quantities already requested or confirmed in prior return requests
    prior_rows = db.execute(
        select(
            ReturnRequestItem.order_item_id,
            func.coalesce(func.sum(ReturnRequestItem.quantity), 0),
        )
        .join(ReturnRequest, ReturnRequest.id == ReturnRequestItem.return_request_id)
        .where(
            ReturnRequest.order_id == order.id,
            ReturnRequest.status.in_(["REQUESTED", "CONFIRMED"]),
        )
        .group_by(ReturnRequestItem.order_item_id)
    ).all()
    already_claimed = {int(oi_id): int(qty) for oi_id, qty in prior_rows}

    seen_ids: set[int] = set()
    selected_lines: list[tuple[OrderItem, int, Decimal]] = []
    refund_total = Decimal("0.00")

    for req_item in payload.items:
        if req_item.order_item_id in seen_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Duplicate item in return request.",
            )
        seen_ids.add(req_item.order_item_id)
        oi = order_item_map.get(req_item.order_item_id)
        if oi is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Order item #{req_item.order_item_id} does not belong to this order.",
            )
        remaining = oi.quantity - already_claimed.get(oi.id, 0)
        if req_item.quantity > remaining:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Requested return quantity exceeds returnable quantity ({remaining}).",
            )
        line_total = _q(oi.unit_price * req_item.quantity)
        refund_total += line_total
        selected_lines.append((oi, req_item.quantity, line_total))

    refund_total = _q(refund_total)
    ret = ReturnRequest(
        shop_id=order.shop_id,
        order_id=order.id,
        customer_id=customer.id,
        status="REQUESTED",
        reason=payload.reason.strip(),
        refund_amount=refund_total,
    )
    db.add(ret)
    db.flush()

    for oi, qty, line_total in selected_lines:
        db.add(
            ReturnRequestItem(
                return_request_id=ret.id,
                order_item_id=oi.id,
                product_id=oi.product_id,
                quantity=qty,
                unit_price=_q(oi.unit_price),
                line_total=line_total,
                is_sellable=None,
                restocked=False,
            )
        )

    # Notify every active employee in-app
    emp_ids = db.scalars(
        select(User.id).where(
            User.shop_id == order.shop_id,
            User.role == UserRole.EMPLOYEE,
            User.is_active.is_(True),
        )
    ).all()
    for eid in emp_ids:
        db.add(
            EmployeeNotification(
                shop_id=order.shop_id,
                user_id=eid,
                order_id=order.id,
                title=f"Return request #{order.order_number}",
                message=f"{customer.full_name} requested return (₹{float(refund_total):,.2f}) · {ret.reason}",
                is_read=False,
            )
        )

    log_audit(
        db,
        actor_id=customer.id,
        shop_id=order.shop_id,
        action="return.request",
        entity_type="return_request",
        entity_id=ret.id,
        new_values={
            "order_number": order.order_number,
            "reason": ret.reason,
            "refund_amount": str(refund_total),
        },
        request=request,
    )
    schedule_event(
        db,
        "return_requested",
        shop_id=order.shop_id,
        entity_id=ret.id,
        extra={"order_number": order.order_number, "order_id": order.id},
        customer_id=customer.id,
    )

    db.commit()
    if background_tasks is not None:
        background_tasks.add_task(bg_send_return_requested_emails, ret.id)
    return _serialize_return(_load_return_full(db, ret.id))


# --- Staff Endpoints ---
@staff_router.get("", response_model=List[ReturnRequestResponse])
def list_staff_return_requests(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    _: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> List[ReturnRequestResponse]:
    filters = [ReturnRequest.shop_id == shop_id]
    if status_filter and status_filter.upper() in {"REQUESTED", "CONFIRMED", "REJECTED"}:
        filters.append(ReturnRequest.status == status_filter.upper())

    rows = db.scalars(
        select(ReturnRequest)
        .options(
            joinedload(ReturnRequest.order),
            joinedload(ReturnRequest.customer),
            joinedload(ReturnRequest.items).joinedload(ReturnRequestItem.product),
        )
        .where(*filters)
        .order_by(ReturnRequest.created_at.desc(), ReturnRequest.id.desc())
    ).unique().all()
    return [_serialize_return(r) for r in rows]


@staff_router.post("/{return_id}/confirm", response_model=ReturnRequestResponse)
def confirm_return_request(
    return_id: int,
    payload: ReturnConfirmRequest,
    request: Request,
    background_tasks: BackgroundTasks = None,  # type: ignore[assignment]
    staff: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> ReturnRequestResponse:
    """Confirm return; restock ONLY items marked sellable. NEVER auto-refund payment."""
    ret = db.scalar(
        select(ReturnRequest)
        .options(joinedload(ReturnRequest.items), joinedload(ReturnRequest.order))
        .where(ReturnRequest.id == return_id, ReturnRequest.shop_id == shop_id)
        .with_for_update(of=ReturnRequest)
    )
    if ret is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Return request not found.")
    if ret.status != "REQUESTED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Return request is already {ret.status.lower()}.",
        )

    decision_map = {d.return_item_id: d.is_sellable for d in payload.items}
    restocked_pids: list[int] = []
    affected_pids: list[int] = []

    for r_item in ret.items:
        if r_item.id not in decision_map:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Please specify sellable/damaged for every returned item (missing item #{r_item.id}).",
            )
        sellable_flag = bool(decision_map[r_item.id])
        r_item.is_sellable = sellable_flag
        if sellable_flag and not r_item.restocked:
            inv = db.scalar(
                select(Inventory)
                .where(Inventory.product_id == r_item.product_id, Inventory.shop_id == shop_id)
                .with_for_update()
            )
            if inv is not None:
                old_sellable = max(0, inv.available_quantity - inv.reserved_quantity)
                inv.available_quantity += r_item.quantity
                new_sellable = max(0, inv.available_quantity - inv.reserved_quantity)
                db.add(
                    StockMovement(
                        shop_id=shop_id,
                        product_id=r_item.product_id,
                        movement_type=StockMovementType.RETURN_IN,
                        quantity_change=r_item.quantity,
                        reference_type="order_return",
                        reference_id=ret.id,
                        performed_by_id=staff.id,
                        notes=f"Sellable return from {ret.order.order_number if ret.order else ret.order_id}",
                    )
                )
                r_item.restocked = True
                affected_pids.append(r_item.product_id)
                if old_sellable <= 0 and new_sellable > 0:
                    restocked_pids.append(r_item.product_id)

    ret.status = "CONFIRMED"
    ret.reviewed_by_id = staff.id
    ret.reviewed_at = datetime.now(timezone.utc)

    db.flush()
    for pid in sorted(set(affected_pids)):
        check_product(pid, db=db)
        schedule_event(db, "inventory_changed", shop_id=shop_id, entity_id=pid)

    log_audit(
        db,
        actor_id=staff.id,
        shop_id=shop_id,
        action="return.confirm",
        entity_type="return_request",
        entity_id=ret.id,
        new_values={
            "order_id": ret.order_id,
            "restocked_product_ids": restocked_pids,
        },
        request=request,
    )
    schedule_event(
        db,
        "return_status_changed",
        shop_id=shop_id,
        entity_id=ret.id,
        extra={"order_id": ret.order_id, "status": "CONFIRMED"},
        customer_id=ret.customer_id,
    )

    db.commit()
    if background_tasks is not None:
        background_tasks.add_task(bg_send_return_decision_email, ret.id)
        for pid in sorted(set(restocked_pids)):
            background_tasks.add_task(bg_send_back_in_stock_emails, pid)
    return _serialize_return(_load_return_full(db, ret.id))


@staff_router.post("/{return_id}/reject", response_model=ReturnRequestResponse)
def reject_return_request(
    return_id: int,
    payload: ReturnRejectRequest,
    request: Request,
    background_tasks: BackgroundTasks = None,  # type: ignore[assignment]
    staff: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> ReturnRequestResponse:
    """Reject return request with a required reason (no restock, no payment change)."""
    ret = db.scalar(
        select(ReturnRequest)
        .where(ReturnRequest.id == return_id, ReturnRequest.shop_id == shop_id)
        .with_for_update(of=ReturnRequest)
    )
    if ret is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Return request not found.")
    if ret.status != "REQUESTED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Return request is already {ret.status.lower()}.",
        )

    ret.status = "REJECTED"
    ret.rejection_reason = payload.rejection_reason.strip()
    ret.reviewed_by_id = staff.id
    ret.reviewed_at = datetime.now(timezone.utc)

    log_audit(
        db,
        actor_id=staff.id,
        shop_id=shop_id,
        action="return.reject",
        entity_type="return_request",
        entity_id=ret.id,
        new_values={"rejection_reason": ret.rejection_reason},
        request=request,
    )
    schedule_event(
        db,
        "return_status_changed",
        shop_id=shop_id,
        entity_id=ret.id,
        extra={"order_id": ret.order_id, "status": "REJECTED"},
        customer_id=ret.customer_id,
    )

    db.commit()
    if background_tasks is not None:
        background_tasks.add_task(bg_send_return_decision_email, ret.id)
    return _serialize_return(_load_return_full(db, ret.id))
