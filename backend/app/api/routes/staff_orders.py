import math
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_current_shop_id, require_roles
from app.api.routes.orders import (
    fulfill_order_reservation,
    load_order_full,
    release_order_reservation,
    restore_deducted_order_stock,
    to_order_detail,
    to_order_summary,
)
from app.core.audit import log_audit
from app.db.session import get_db
from app.models.ecommerce import Order, OrderStatusHistory, Payment
from app.models.enums import OrderStatus, PaymentStatus, UserRole
from app.models.user import User
from app.schemas.shop import (
    OrderDetailResponse,
    OrderListResponse,
    StaffOrderStatusUpdateRequest,
)
from app.services.email_service import bg_send_order_ready_email
from app.services.event_bus import schedule_event
from app.services.sales_query import count_unpacked_online_orders

router = APIRouter(prefix="/staff/orders", tags=["staff-orders"])

# Explicit order lifecycle state machine (PACKING = "Preparing").
ALLOWED_TRANSITIONS: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.PENDING: {OrderStatus.CANCELLED},
    OrderStatus.CONFIRMED: {OrderStatus.PACKING, OrderStatus.PACKED, OrderStatus.CANCELLED},
    OrderStatus.PACKING: {
        OrderStatus.PACKED,
        OrderStatus.READY_FOR_PICKUP,
        OrderStatus.OUT_FOR_DELIVERY,
        OrderStatus.CANCELLED,
    },
    OrderStatus.PACKED: {OrderStatus.OUT_FOR_DELIVERY, OrderStatus.READY_FOR_PICKUP},
    OrderStatus.OUT_FOR_DELIVERY: {OrderStatus.COMPLETED},
    OrderStatus.READY_FOR_PICKUP: {OrderStatus.COMPLETED},
    OrderStatus.COMPLETED: set(),
    OrderStatus.CANCELLED: set(),
}


@router.get("", response_model=OrderListResponse)
def list_staff_orders(
    order_status: Optional[OrderStatus] = Query(default=None, alias="status"),
    search: Optional[str] = Query(default=None, max_length=64),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> OrderListResponse:
    """List online orders for employees and managers with optional status filter."""
    filters = [Order.shop_id == shop_id]
    if order_status is not None:
        filters.append(Order.status == order_status)
    if search and search.strip():
        filters.append(Order.order_number.ilike(f"%{search.strip()}%"))

    total = int(db.scalar(select(func.count(Order.id)).where(*filters)) or 0)
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1

    orders = db.scalars(
        select(Order)
        .options(
            joinedload(Order.customer),
            joinedload(Order.items),
            joinedload(Order.payments),
        )
        .where(*filters)
        .order_by(Order.placed_at.desc(), Order.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).unique().all()

    return OrderListResponse(
        items=[to_order_summary(o) for o in orders],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/unpacked-count")
def get_unpacked_orders_count(
    _: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    """Return count of confirmed online orders awaiting packing (for nav badge)."""
    return {"unpacked_count": count_unpacked_online_orders(db, shop_id)}


@router.get("/{order_id}", response_model=OrderDetailResponse)
def get_staff_order(
    order_id: int,
    _: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> OrderDetailResponse:
    """Return full order details & timeline for staff."""
    order = load_order_full(db, order_id)
    if order.shop_id != shop_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")
    return to_order_detail(order)


@router.patch("/{order_id}/status", response_model=OrderDetailResponse)
def update_order_status(
    order_id: int,
    payload: StaffOrderStatusUpdateRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    staff: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> OrderDetailResponse:
    """Advance an online order through the allowed lifecycle transitions."""
    order = db.scalar(
        select(Order)
        .where(Order.id == order_id, Order.shop_id == shop_id)
        .with_for_update(of=Order)
    )
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")

    current = order.status
    target = payload.status
    allowed = ALLOWED_TRANSITIONS.get(current, set())
    if target not in allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid transition from '{current.value}' to '{target.value}'.",
        )

    # Match fulfillment type when leaving PACKED or PACKING -> ready state.
    if current == OrderStatus.PACKED:
        if order.fulfillment_type == "pickup" and target != OrderStatus.READY_FOR_PICKUP:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Pickup orders must move from 'packed' to 'ready_for_pickup'.",
            )
        if order.fulfillment_type == "delivery" and target != OrderStatus.OUT_FOR_DELIVERY:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Delivery orders must move from 'packed' to 'out_for_delivery'.",
            )
    elif current == OrderStatus.PACKING:
        if order.fulfillment_type == "pickup" and target == OrderStatus.OUT_FOR_DELIVERY:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Pickup orders must be marked 'ready_for_pickup'.",
            )
        if order.fulfillment_type == "delivery" and target == OrderStatus.READY_FOR_PICKUP:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Delivery orders should be marked 'packed' (ready for delivery) or 'out_for_delivery'.",
            )

    payment = db.scalar(select(Payment).where(Payment.order_id == order.id).with_for_update())

    if target == OrderStatus.COMPLETED and order.payment_method == "cod":
        # COD orders finalize physical stock deduction and mark paid upon completion.
        fulfill_order_reservation(
            db,
            order,
            actor_id=staff.id,
            note=f"COD order {order.order_number} completed",
        )
        if payment and payment.status == PaymentStatus.PENDING:
            payment.status = PaymentStatus.COMPLETED
            payment.paid_at = datetime.now(timezone.utc)

    elif target == OrderStatus.CANCELLED:
        was_paid_online = (
            order.payment_method == "online"
            and payment is not None
            and payment.status == PaymentStatus.COMPLETED
        )
        if was_paid_online:
            restore_deducted_order_stock(
                db,
                order,
                actor_id=staff.id,
                note=f"Staff cancelled paid order {order.order_number}",
            )
            order.refund_required = True
        else:
            release_order_reservation(
                db,
                order,
                actor_id=staff.id,
                note=f"Staff cancelled order {order.order_number}",
            )

    old_status = order.status.value
    order.status = target
    if target in {OrderStatus.DELIVERED, OrderStatus.COMPLETED} and order.delivered_at is None:
        order.delivered_at = datetime.now(timezone.utc)
    if target == OrderStatus.CANCELLED and order.cancelled_at is None:
        order.cancelled_at = datetime.now(timezone.utc)
        if payload.notes:
            order.cancel_reason = payload.notes.strip()
    db.add(
        OrderStatusHistory(
            order_id=order.id,
            status=target,
            changed_by_id=staff.id,
            notes=payload.notes or f"Updated by {staff.full_name}",
        )
    )
    log_audit(
        db,
        actor_id=staff.id,
        shop_id=shop_id,
        action="order.status_change",
        entity_type="order",
        entity_id=order.id,
        old_values={"status": old_status},
        new_values={"status": target.value, "notes": payload.notes},
        request=request,
    )
    schedule_event(
        db,
        "order_status_changed",
        shop_id=shop_id,
        entity_id=order.id,
        extra={"order_number": order.order_number, "status": target.value},
        customer_id=order.customer_id,
    )

    db.commit()
    # Email customer ONCE when order is marked Ready (for pickup or delivery).
    if target in {OrderStatus.READY_FOR_PICKUP, OrderStatus.PACKED}:
        background_tasks.add_task(bg_send_order_ready_email, order.id)
    return to_order_detail(load_order_full(db, order.id))
