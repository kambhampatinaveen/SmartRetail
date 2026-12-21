import json
import math
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Request, status
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, joinedload

from app.agents.inventory_agent import check_product
from app.api.deps import get_current_shop_id, require_roles
from app.api.routes.cart import compute_delivery_fee
from app.core.audit import log_audit
from app.core.bootstrap import get_default_shop
from app.core.config import settings
from app.core.razorpay_client import (
    amount_to_paise,
    create_razorpay_order,
    verify_payment_signature,
    verify_webhook_signature,
)
from app.db.session import get_db
from app.models.analytics import EmployeeNotification
from app.models.catalog import Product
from app.models.ecommerce import (
    Address,
    Cart,
    CartItem,
    Order,
    OrderItem,
    OrderStatusHistory,
    Payment,
)
from app.models.enums import (
    CartStatus,
    OrderStatus,
    PaymentMethod,
    PaymentStatus,
    ProductStatus,
    StockMovementType,
    UserRole,
)
from app.models.inventory import Inventory, StockMovement
from app.models.user import User
from app.services.email_service import (
    bg_send_back_in_stock_emails,
    bg_send_order_cancelled_emails,
    bg_send_order_placed_emails,
)
from app.services.event_bus import schedule_event
from app.schemas.shop import (
    CleanupResponse,
    CreateRazorpayPaymentResponse,
    OrderCancelRequest,
    OrderCheckoutRequest,
    OrderDetailResponse,
    OrderItemResponse,
    OrderListResponse,
    OrderStatusHistoryResponse,
    OrderSummaryResponse,
    VerifyRazorpayPaymentRequest,
)

router = APIRouter(prefix="/orders", tags=["orders"])


def _q(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _format_address(addr: Address) -> str:
    parts = [addr.name, addr.phone, addr.line1]
    if addr.line2:
        parts.append(addr.line2)
    parts.append(f"{addr.city}, {addr.state} - {addr.pincode}")
    return ", ".join(parts)


def _generate_order_number(db: Session) -> str:
    today = datetime.now(timezone.utc).date()
    date_part = today.strftime("%Y%m%d")
    prefix = f"ORD-{date_part}-"
    # Advisory lock namespace shifted from POS sales lock key to avoid overlap.
    lock_key = 900000000 + int(date_part)
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_key})

    last_number = db.scalar(
        select(Order.order_number)
        .where(Order.order_number.like(f"{prefix}%"))
        .order_by(Order.order_number.desc())
        .limit(1)
    )
    next_seq = 1
    if last_number:
        try:
            next_seq = int(last_number.rsplit("-", 1)[-1]) + 1
        except ValueError:
            next_seq = 1
    return f"{prefix}{next_seq:04d}"


def load_order_full(db: Session, order_id: int) -> Order:
    order = db.scalar(
        select(Order)
        .options(
            joinedload(Order.customer),
            joinedload(Order.items).joinedload(OrderItem.product),
            joinedload(Order.payments),
            joinedload(Order.status_history),
        )
        .where(Order.id == order_id)
    )
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found.",
        )
    return order


def to_order_summary(order: Order) -> OrderSummaryResponse:
    payment = order.payments[0] if order.payments else None
    return OrderSummaryResponse(
        id=order.id,
        order_number=order.order_number,
        status=order.status,
        fulfillment_type=order.fulfillment_type,
        payment_method=order.payment_method,
        payment_status=payment.status if payment else None,
        customer_name=order.customer.full_name if order.customer else None,
        item_count=sum(item.quantity for item in order.items),
        total_amount=_q(order.total_amount),
        placed_at=order.placed_at,
        refund_required=order.refund_required,
    )


def _resolve_delivered_at(order: Order) -> Optional[datetime]:
    if order.delivered_at is not None:
        return order.delivered_at
    if order.status in {OrderStatus.DELIVERED, OrderStatus.COMPLETED}:
        for h in reversed(order.status_history or []):
            if h.status in {OrderStatus.DELIVERED, OrderStatus.COMPLETED}:
                return h.created_at
    return None


def to_order_detail(order: Order) -> OrderDetailResponse:
    summary = to_order_summary(order)
    # Customers can cancel only BEFORE "Ready for Delivery" (pending, confirmed, or packing/Preparing).
    can_cancel = order.status in {
        OrderStatus.PENDING,
        OrderStatus.CONFIRMED,
        OrderStatus.PACKING,
    }
    delivered_at = _resolve_delivered_at(order)
    return_window_ends_at: Optional[datetime] = None
    can_return = False
    if order.status in {OrderStatus.DELIVERED, OrderStatus.COMPLETED} and delivered_at is not None:
        d_utc = delivered_at if delivered_at.tzinfo else delivered_at.replace(tzinfo=timezone.utc)
        return_window_ends_at = d_utc + timedelta(hours=48)
        can_return = datetime.now(timezone.utc) <= return_window_ends_at

    return OrderDetailResponse(
        **summary.model_dump(),
        subtotal=_q(order.subtotal),
        delivery_fee=_q(order.shipping_fee),
        shipping_address=order.shipping_address,
        notes=order.notes,
        cancel_reason=order.cancel_reason,
        cancelled_at=order.cancelled_at,
        delivered_at=delivered_at,
        razorpay_order_id=order.razorpay_order_id,
        payment_expires_at=order.payment_expires_at,
        can_cancel=can_cancel,
        can_return=can_return,
        return_window_ends_at=return_window_ends_at,
        items=[
            OrderItemResponse(
                id=item.id,
                product_id=item.product_id,
                product_name=item.product.name if item.product else "",
                unit=item.product.unit if item.product else "unit",
                image_url=item.product.image_url if item.product else None,
                quantity=item.quantity,
                unit_price=_q(item.unit_price),
                line_total=_q(item.line_total),
            )
            for item in order.items
        ],
        status_history=[
            OrderStatusHistoryResponse(
                status=h.status,
                notes=h.notes,
                created_at=h.created_at,
            )
            for h in order.status_history
        ],
    )


def fulfill_order_reservation(
    db: Session,
    order: Order,
    *,
    actor_id: Optional[int],
    note: str,
) -> None:
    """Convert reserved stock into a real physical stock deduction atomically."""
    items = db.scalars(select(OrderItem).where(OrderItem.order_id == order.id)).all()
    product_ids = sorted({i.product_id for i in items})
    locked_inventories = {
        inv.product_id: inv
        for inv in db.scalars(
            select(Inventory)
            .where(Inventory.product_id.in_(product_ids))
            .order_by(Inventory.product_id.asc())
            .with_for_update()
        ).all()
    }
    for item in items:
        inv = locked_inventories.get(item.product_id)
        if inv is None:
            continue
        inv.reserved_quantity = max(0, inv.reserved_quantity - item.quantity)
        inv.available_quantity = max(0, inv.available_quantity - item.quantity)
        db.add(
            StockMovement(
                shop_id=order.shop_id,
                product_id=item.product_id,
                movement_type=StockMovementType.ORDER_FULFILL,
                quantity_change=-item.quantity,
                reference_type="order",
                reference_id=order.id,
                performed_by_id=actor_id,
                notes=note,
            )
        )
    db.flush()
    for pid in product_ids:
        check_product(pid, db=db)
        schedule_event(db, "inventory_changed", shop_id=order.shop_id, entity_id=pid)


def release_order_reservation(
    db: Session,
    order: Order,
    *,
    actor_id: Optional[int],
    note: str,
) -> None:
    """Release previously reserved stock back to sellable pool."""
    items = db.scalars(select(OrderItem).where(OrderItem.order_id == order.id)).all()
    product_ids = sorted({i.product_id for i in items})
    locked_inventories = {
        inv.product_id: inv
        for inv in db.scalars(
            select(Inventory)
            .where(Inventory.product_id.in_(product_ids))
            .order_by(Inventory.product_id.asc())
            .with_for_update()
        ).all()
    }
    for item in items:
        inv = locked_inventories.get(item.product_id)
        if inv is None:
            continue
        inv.reserved_quantity = max(0, inv.reserved_quantity - item.quantity)
        db.add(
            StockMovement(
                shop_id=order.shop_id,
                product_id=item.product_id,
                movement_type=StockMovementType.ORDER_RELEASE,
                quantity_change=item.quantity,
                reference_type="order",
                reference_id=order.id,
                performed_by_id=actor_id,
                notes=note,
            )
        )
    db.flush()
    for pid in product_ids:
        check_product(pid, db=db)
        schedule_event(db, "inventory_changed", shop_id=order.shop_id, entity_id=pid)


def restore_deducted_order_stock(
    db: Session,
    order: Order,
    *,
    actor_id: Optional[int],
    note: str,
) -> None:
    """Restore physical stock when a paid online order is cancelled before packing."""
    items = db.scalars(select(OrderItem).where(OrderItem.order_id == order.id)).all()
    product_ids = sorted({i.product_id for i in items})
    locked_inventories = {
        inv.product_id: inv
        for inv in db.scalars(
            select(Inventory)
            .where(Inventory.product_id.in_(product_ids))
            .order_by(Inventory.product_id.asc())
            .with_for_update()
        ).all()
    }
    for item in items:
        inv = locked_inventories.get(item.product_id)
        if inv is None:
            continue
        inv.available_quantity += item.quantity
        db.add(
            StockMovement(
                shop_id=order.shop_id,
                product_id=item.product_id,
                movement_type=StockMovementType.RETURN_IN,
                quantity_change=item.quantity,
                reference_type="order_cancel",
                reference_id=order.id,
                performed_by_id=actor_id,
                notes=note,
            )
        )
    db.flush()
    for pid in product_ids:
        check_product(pid, db=db)
        schedule_event(db, "inventory_changed", shop_id=order.shop_id, entity_id=pid)


def create_employee_order_notifications(
    db: Session,
    order: Order,
    customer_name: str,
    item_count: int,
) -> int:
    """Create one in-app notification row per active employee for a newly placed order."""
    emp_ids = db.scalars(
        select(User.id).where(
            User.shop_id == order.shop_id,
            User.role == UserRole.EMPLOYEE,
            User.is_active.is_(True),
        )
    ).all()
    if not emp_ids:
        return 0
    for eid in emp_ids:
        db.add(
            EmployeeNotification(
                shop_id=order.shop_id,
                user_id=eid,
                order_id=order.id,
                title=f"New order #{order.order_number}",
                message=f"{customer_name} · {item_count} item(s) · ₹{float(_q(order.total_amount)):,.2f}",
                is_read=False,
            )
        )
    return len(emp_ids)


def _confirm_online_payment(
    db: Session,
    order: Order,
    payment: Payment,
    *,
    razorpay_payment_id: str,
    razorpay_signature: Optional[str],
    actor_id: Optional[int],
    source: str,
) -> None:
    """Mark online payment completed, confirm order, and convert reservation to deduction."""
    if payment.status == PaymentStatus.COMPLETED:
        return  # Idempotent guard against duplicate verification/webhooks.

    now = datetime.now(timezone.utc)
    payment.status = PaymentStatus.COMPLETED
    payment.razorpay_payment_id = razorpay_payment_id
    payment.razorpay_signature = razorpay_signature
    payment.transaction_reference = razorpay_payment_id
    payment.paid_at = now

    if order.status == OrderStatus.PENDING:
        order.status = OrderStatus.CONFIRMED
        order.payment_expires_at = None
        fulfill_order_reservation(
            db,
            order,
            actor_id=actor_id,
            note=f"Online payment verified ({source}) for {order.order_number}",
        )
        db.add(
            OrderStatusHistory(
                order_id=order.id,
                status=OrderStatus.CONFIRMED,
                changed_by_id=actor_id,
                notes=f"Payment confirmed ({razorpay_payment_id})",
            )
        )
        schedule_event(
            db,
            "order_status_changed",
            shop_id=order.shop_id,
            entity_id=order.id,
            extra={"order_number": order.order_number, "status": OrderStatus.CONFIRMED.value},
        )
        loaded_for_notif = load_order_full(db, order.id)
        create_employee_order_notifications(
            db,
            order,
            loaded_for_notif.customer.full_name if loaded_for_notif.customer else "Customer",
            sum(i.quantity for i in loaded_for_notif.items),
        )
        schedule_event(
            db,
            "order_created",
            shop_id=order.shop_id,
            entity_id=order.id,
            extra={"order_number": order.order_number, "status": OrderStatus.CONFIRMED.value},
        )

    log_audit(
        db,
        actor_id=actor_id,
        action="order.payment_verified",
        entity_type="order",
        entity_id=order.id,
        new_values={
            "order_number": order.order_number,
            "razorpay_payment_id": razorpay_payment_id,
            "source": source,
            "amount": str(_q(payment.amount)),
        },
    )


def cancel_expired_pending_orders(
    db: Session,
    actor_id: Optional[int] = None,
    shop_id: Optional[int] = None,
) -> list[str]:
    """Cancel timed-out unpaid online orders and release their reserved stock."""
    now = datetime.now(timezone.utc)
    filters = [
        Order.status == OrderStatus.PENDING,
        Order.payment_method == "online",
        Order.payment_expires_at.is_not(None),
        Order.payment_expires_at < now,
    ]
    if shop_id is not None:
        filters.append(Order.shop_id == shop_id)
    expired_orders = db.scalars(
        select(Order).where(*filters).with_for_update(of=Order)
    ).all()

    cancelled_numbers: list[str] = []
    for order in expired_orders:
        payment = db.scalar(
            select(Payment).where(Payment.order_id == order.id).with_for_update()
        )
        if payment and payment.status == PaymentStatus.COMPLETED:
            continue

        order.status = OrderStatus.CANCELLED
        order.payment_expires_at = None
        if payment:
            payment.status = PaymentStatus.FAILED

        release_order_reservation(
            db,
            order,
            actor_id=actor_id,
            note=f"Payment timeout expired for {order.order_number}",
        )
        db.add(
            OrderStatusHistory(
                order_id=order.id,
                status=OrderStatus.CANCELLED,
                changed_by_id=actor_id,
                notes="Auto-cancelled: online payment expired",
            )
        )
        log_audit(
            db,
            actor_id=actor_id,
            action="order.expired_cancelled",
            entity_type="order",
            entity_id=order.id,
            new_values={"order_number": order.order_number},
        )
        cancelled_numbers.append(order.order_number)

    if cancelled_numbers:
        db.commit()
    return cancelled_numbers


@router.post("/checkout", response_model=OrderDetailResponse, status_code=status.HTTP_201_CREATED)
def checkout_order(
    payload: OrderCheckoutRequest,
    request: Request,
    background_tasks: BackgroundTasks = None,  # type: ignore[assignment]
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> OrderDetailResponse:
    """Atomically reserve stock, create order + pending payment, and clear the cart."""
    shipping_address_text: str | None = None
    address_id: int | None = None

    if payload.fulfillment_type == "delivery":
        if payload.address_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Please select a delivery address.",
            )
        address = db.scalar(
            select(Address).where(
                Address.id == payload.address_id,
                Address.user_id == customer.id,
            )
        )
        if address is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Selected delivery address not found.",
            )
        address_id = address.id
        shipping_address_text = _format_address(address)
    else:
        shipping_address_text = "Store Pickup"

    # Single-store mode: resolve the default store directly.
    shop = get_default_shop(db)
    cart = db.scalar(
        select(Cart).where(
            Cart.customer_id == customer.id,
            Cart.shop_id == shop.id,
            Cart.status == CartStatus.ACTIVE,
        )
    )
    if cart is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Your cart is empty.",
        )
    shop_id = cart.shop_id

    cart_items = db.scalars(
        select(CartItem).where(CartItem.cart_id == cart.id).with_for_update()
    ).all()
    if not cart_items:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Your cart is empty.",
        )

    qty_by_product = {ci.product_id: ci.quantity for ci in cart_items}
    sorted_product_ids = sorted(qty_by_product.keys())

    # Lock inventory rows in deterministic order to avoid deadlocks.
    locked_inventories = {
        inv.product_id: inv
        for inv in db.scalars(
            select(Inventory)
            .where(Inventory.product_id.in_(sorted_product_ids))
            .order_by(Inventory.product_id.asc())
            .with_for_update()
        ).all()
    }
    products = {
        p.id: p
        for p in db.scalars(
            select(Product).where(Product.id.in_(sorted_product_ids))
        ).all()
    }

    shortages: list[str] = []
    for product_id in sorted_product_ids:
        product = products.get(product_id)
        if product is None or not product.is_active or product.status != ProductStatus.ACTIVE:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Product ID {product_id} is no longer available.",
            )
        inv = locked_inventories.get(product_id)
        sellable = (
            max(0, inv.available_quantity - inv.reserved_quantity) if inv else 0
        )
        requested = qty_by_product[product_id]
        if sellable <= 0:
            shortages.append(f"{product.name} (Product unavailable)")
        elif sellable < requested:
            shortages.append(
                f"{product.name} (requested {requested}, available {sellable})"
            )

    if shortages:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Insufficient stock: " + "; ".join(shortages),
        )

    subtotal = Decimal("0.00")
    order_lines: list[tuple[Product, int, Decimal, Decimal]] = []
    for product_id in sorted_product_ids:
        product = products[product_id]
        qty = qty_by_product[product_id]
        unit_price = _q(product.price)
        line_total = _q(unit_price * qty)
        subtotal += line_total
        order_lines.append((product, qty, unit_price, line_total))

    subtotal = _q(subtotal)
    delivery_fee = compute_delivery_fee(subtotal, payload.fulfillment_type)
    total_amount = _q(subtotal + delivery_fee)

    now = datetime.now(timezone.utc)
    is_cod = payload.payment_method == "cod"
    initial_status = OrderStatus.CONFIRMED if is_cod else OrderStatus.PENDING
    expires_at = (
        None
        if is_cod
        else now + timedelta(minutes=settings.ORDER_RESERVATION_TIMEOUT_MINUTES)
    )
    order_number = _generate_order_number(db)

    order = Order(
        shop_id=shop_id,
        order_number=order_number,
        customer_id=customer.id,
        address_id=address_id,
        fulfillment_type=payload.fulfillment_type,
        payment_method=payload.payment_method,
        status=initial_status,
        subtotal=subtotal,
        discount_amount=Decimal("0.00"),
        tax_amount=Decimal("0.00"),
        shipping_fee=delivery_fee,
        total_amount=total_amount,
        shipping_address=shipping_address_text,
        payment_expires_at=expires_at,
        placed_at=now,
        notes=payload.notes,
    )
    db.add(order)
    db.flush()

    for product, qty, unit_price, line_total in order_lines:
        db.add(
            OrderItem(
                order_id=order.id,
                product_id=product.id,
                quantity=qty,
                unit_price=unit_price,
                line_total=line_total,
            )
        )
        # Reserve stock (sellable = available - reserved).
        inv = locked_inventories[product.id]
        inv.reserved_quantity += qty
        db.add(
            StockMovement(
                shop_id=shop_id,
                product_id=product.id,
                movement_type=StockMovementType.ORDER_RESERVE,
                quantity_change=-qty,
                reference_type="order",
                reference_id=order.id,
                performed_by_id=customer.id,
                notes=f"Reserved for online order {order_number}",
            )
        )

    db.add(
        Payment(
            order_id=order.id,
            amount=total_amount,
            currency="INR",
            method=PaymentMethod.CASH if is_cod else PaymentMethod.UPI,
            status=PaymentStatus.PENDING,
        )
    )

    db.add(
        OrderStatusHistory(
            order_id=order.id,
            status=OrderStatus.PENDING,
            changed_by_id=customer.id,
            notes="Order placed online",
        )
    )
    if is_cod:
        db.add(
            OrderStatusHistory(
                order_id=order.id,
                status=OrderStatus.CONFIRMED,
                changed_by_id=customer.id,
                notes="Confirmed (Cash on Delivery); stock reserved",
            )
        )

    # Clear cart items atomically.
    for ci in cart_items:
        db.delete(ci)

    log_audit(
        db,
        actor_id=customer.id,
        shop_id=shop_id,
        action="order.create",
        entity_type="order",
        entity_id=order.id,
        new_values={
            "order_number": order_number,
            "payment_method": payload.payment_method,
            "fulfillment_type": payload.fulfillment_type,
            "total_amount": str(total_amount),
        },
        request=request,
    )

    db.flush()
    for product_id in sorted_product_ids:
        check_product(product_id, db=db)
        schedule_event(db, "inventory_changed", shop_id=shop_id, entity_id=product_id)
    if is_cod:
        create_employee_order_notifications(
            db,
            order,
            customer.full_name,
            sum(q for _, q, _, _ in order_lines),
        )
    schedule_event(
        db,
        "order_created",
        shop_id=shop_id,
        entity_id=order.id,
        extra={"order_number": order_number, "status": initial_status.value},
    )

    db.commit()
    if is_cod and background_tasks is not None:
        background_tasks.add_task(bg_send_order_placed_emails, order.id)
    return to_order_detail(load_order_full(db, order.id))


@router.post("/{order_id}/create-payment", response_model=CreateRazorpayPaymentResponse)
def create_online_payment(
    order_id: int,
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> CreateRazorpayPaymentResponse:
    """Create a Razorpay TEST-mode order for an unpaid online order."""
    order = db.scalar(
        select(Order).where(Order.id == order_id).with_for_update(of=Order)
    )
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")
    if order.customer_id != customer.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")
    if order.payment_method != "online":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This order is configured for Cash on Delivery.",
        )
    if order.status != OrderStatus.PENDING:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot create payment for order in status '{order.status.value}'.",
        )

    payment = db.scalar(select(Payment).where(Payment.order_id == order.id).with_for_update())
    if payment and payment.status == PaymentStatus.COMPLETED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This order has already been paid.",
        )

    if order.razorpay_order_id:
        return CreateRazorpayPaymentResponse(
            order_id=order.id,
            order_number=order.order_number,
            razorpay_order_id=order.razorpay_order_id,
            amount=amount_to_paise(order.total_amount),
            currency="INR",
            key_id=settings.RAZORPAY_KEY_ID or "",
        )

    rzp_order = create_razorpay_order(
        receipt=order.order_number,
        amount_inr=_q(order.total_amount),
        notes={"order_id": str(order.id), "order_number": order.order_number},
    )
    rzp_order_id = str(rzp_order["id"])
    order.razorpay_order_id = rzp_order_id
    if payment:
        payment.razorpay_order_id = rzp_order_id
    db.commit()

    return CreateRazorpayPaymentResponse(
        order_id=order.id,
        order_number=order.order_number,
        razorpay_order_id=rzp_order_id,
        amount=int(rzp_order["amount"]),
        currency=str(rzp_order.get("currency", "INR")),
        key_id=settings.RAZORPAY_KEY_ID or "",
    )


@router.post("/{order_id}/verify-payment", response_model=OrderDetailResponse)
def verify_online_payment(
    order_id: int,
    payload: VerifyRazorpayPaymentRequest,
    background_tasks: BackgroundTasks = None,  # type: ignore[assignment]
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> OrderDetailResponse:
    """Verify Razorpay payment signature server-side and finalize stock deduction."""
    order = db.scalar(
        select(Order).where(Order.id == order_id).with_for_update(of=Order)
    )
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")
    if order.customer_id != customer.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    payment = db.scalar(select(Payment).where(Payment.order_id == order.id).with_for_update())
    if payment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment record missing.")

    # Idempotency: if already completed with this payment ID, return cleanly.
    if payment.status == PaymentStatus.COMPLETED:
        if payment.razorpay_payment_id == payload.razorpay_payment_id:
            return to_order_detail(load_order_full(db, order.id))
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Duplicate payment detected for an already-paid order.",
        )

    if order.razorpay_order_id and order.razorpay_order_id != payload.razorpay_order_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Razorpay order ID does not match this order.",
        )

    is_valid = verify_payment_signature(
        razorpay_order_id=payload.razorpay_order_id,
        razorpay_payment_id=payload.razorpay_payment_id,
        razorpay_signature=payload.razorpay_signature,
    )
    if not is_valid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Razorpay payment signature.",
        )

    _confirm_online_payment(
        db,
        order,
        payment,
        razorpay_payment_id=payload.razorpay_payment_id,
        razorpay_signature=payload.razorpay_signature,
        actor_id=customer.id,
        source="verify_endpoint",
    )
    db.commit()
    if background_tasks is not None:
        background_tasks.add_task(bg_send_order_placed_emails, order.id)
    return to_order_detail(load_order_full(db, order.id))


@router.post("/razorpay-webhook")
async def razorpay_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_razorpay_signature: Optional[str] = Header(default=None, alias="X-Razorpay-Signature"),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Handle Razorpay webhooks with strict HMAC-SHA256 signature verification."""
    raw_body = await request.body()
    if not verify_webhook_signature(
        raw_body=raw_body,
        signature_header=x_razorpay_signature or "",
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid webhook signature.",
        )

    try:
        event = json.loads(raw_body.decode("utf-8"))
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid JSON payload.",
        )

    event_name = event.get("event", "")
    payment_entity = (
        event.get("payload", {}).get("payment", {}).get("entity", {})
    )
    rzp_order_id = payment_entity.get("order_id")
    rzp_payment_id = payment_entity.get("id")

    if not rzp_order_id:
        return {"status": "ignored"}

    order = db.scalar(
        select(Order)
        .where(Order.razorpay_order_id == rzp_order_id)
        .with_for_update(of=Order)
    )
    if order is None:
        return {"status": "order_not_found"}

    payment = db.scalar(select(Payment).where(Payment.order_id == order.id).with_for_update())
    if payment is None:
        return {"status": "payment_not_found"}

    if event_name in {"payment.captured", "order.paid"} and rzp_payment_id:
        _confirm_online_payment(
            db,
            order,
            payment,
            razorpay_payment_id=rzp_payment_id,
            razorpay_signature=x_razorpay_signature,
            actor_id=None,
            source="webhook",
        )
        db.commit()
        background_tasks.add_task(bg_send_order_placed_emails, order.id)
    elif event_name == "payment.failed" and order.status == OrderStatus.PENDING:
        payment.status = PaymentStatus.FAILED
        order.status = OrderStatus.CANCELLED
        order.payment_expires_at = None
        release_order_reservation(
            db,
            order,
            actor_id=None,
            note=f"Razorpay payment failed webhook for {order.order_number}",
        )
        db.add(
            OrderStatusHistory(
                order_id=order.id,
                status=OrderStatus.CANCELLED,
                changed_by_id=None,
                notes="Payment failed; reserved stock released",
            )
        )
        log_audit(
            db,
            actor_id=None,
            action="order.payment_failed",
            entity_type="order",
            entity_id=order.id,
            new_values={"order_number": order.order_number},
        )
        db.commit()

    return {"status": "ok"}


@router.post("/cleanup-expired", response_model=CleanupResponse)
def trigger_cleanup_expired(
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> CleanupResponse:
    """Cancel timed-out unpaid online orders in the manager's shop."""
    cancelled = cancel_expired_pending_orders(db, actor_id=manager.id, shop_id=shop_id)
    return CleanupResponse(
        cancelled_count=len(cancelled),
        cancelled_order_numbers=cancelled,
    )


@router.get("", response_model=OrderListResponse)
def list_customer_orders(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> OrderListResponse:
    """Return the authenticated customer's own order history."""
    total = int(
        db.scalar(select(func.count(Order.id)).where(Order.customer_id == customer.id)) or 0
    )
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1

    orders = db.scalars(
        select(Order)
        .options(
            joinedload(Order.customer),
            joinedload(Order.items),
            joinedload(Order.payments),
        )
        .where(Order.customer_id == customer.id)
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


@router.get("/{order_id}", response_model=OrderDetailResponse)
def get_customer_order(
    order_id: int,
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> OrderDetailResponse:
    """Return full order details & tracking timeline for the owning customer only."""
    order = load_order_full(db, order_id)
    if order.customer_id != customer.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot view another customer's order.",
        )
    return to_order_detail(order)


@router.post("/{order_id}/cancel", response_model=OrderDetailResponse)
def cancel_customer_order(
    order_id: int,
    payload: OrderCancelRequest,
    request: Request,
    background_tasks: BackgroundTasks = None,  # type: ignore[assignment]
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> OrderDetailResponse:
    """Allow a customer to cancel their own order ONLY before Ready for Delivery (pending/confirmed/packing)."""
    order = db.scalar(
        select(Order).where(Order.id == order_id).with_for_update(of=Order)
    )
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")
    if order.customer_id != customer.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot cancel another customer's order.",
        )
    if order.status not in {OrderStatus.PENDING, OrderStatus.CONFIRMED, OrderStatus.PACKING}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Orders in status '{order.status.value}' can no longer be cancelled.",
        )

    reason = payload.reason.strip()
    if len(reason) < 3:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please provide a cancellation reason.",
        )

    # Snapshot sellable quantities before restoring so we can trigger Notify Me if 0 -> >0.
    order_items = db.scalars(select(OrderItem).where(OrderItem.order_id == order.id)).all()
    pids = sorted({i.product_id for i in order_items})
    old_sellable_map: dict[int, int] = {}
    if pids:
        for inv in db.scalars(select(Inventory).where(Inventory.product_id.in_(pids))).all():
            old_sellable_map[inv.product_id] = max(0, inv.available_quantity - inv.reserved_quantity)

    payment = db.scalar(select(Payment).where(Payment.order_id == order.id).with_for_update())
    was_paid_online = (
        order.payment_method == "online"
        and payment is not None
        and payment.status == PaymentStatus.COMPLETED
    )

    if was_paid_online:
        restore_deducted_order_stock(
            db,
            order,
            actor_id=customer.id,
            note=f"Customer cancelled paid order {order.order_number}: {reason}",
        )
        order.refund_required = True
    else:
        release_order_reservation(
            db,
            order,
            actor_id=customer.id,
            note=f"Customer cancelled order {order.order_number}: {reason}",
        )

    restocked_pids: list[int] = []
    if pids:
        for inv in db.scalars(select(Inventory).where(Inventory.product_id.in_(pids))).all():
            new_sell = max(0, inv.available_quantity - inv.reserved_quantity)
            if old_sellable_map.get(inv.product_id, 0) <= 0 and new_sell > 0:
                restocked_pids.append(inv.product_id)

    now = datetime.now(timezone.utc)
    order.status = OrderStatus.CANCELLED
    order.cancel_reason = reason
    order.cancelled_at = now
    order.payment_expires_at = None
    db.add(
        OrderStatusHistory(
            order_id=order.id,
            status=OrderStatus.CANCELLED,
            changed_by_id=customer.id,
            notes=f"Cancelled by customer: {reason}" + (" (refund flagged)" if was_paid_online else ""),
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
                title=f"Order #{order.order_number} cancelled",
                message=f"{customer.full_name} cancelled · Reason: {reason}",
                is_read=False,
            )
        )
    log_audit(
        db,
        actor_id=customer.id,
        action="order.cancel",
        entity_type="order",
        entity_id=order.id,
        new_values={
            "order_number": order.order_number,
            "reason": reason,
            "refund_required": order.refund_required,
        },
        request=request,
    )
    schedule_event(
        db,
        "order_status_changed",
        shop_id=order.shop_id,
        entity_id=order.id,
        extra={"order_number": order.order_number, "status": OrderStatus.CANCELLED.value},
        customer_id=order.customer_id,
    )

    db.commit()
    if background_tasks is not None:
        background_tasks.add_task(bg_send_order_cancelled_emails, order.id)
        for pid in restocked_pids:
            background_tasks.add_task(bg_send_back_in_stock_emails, pid)
    return to_order_detail(load_order_full(db, order.id))
