"""Shared sales query service (single source of truth for Manager & Employee views).

Used by:
- Manager Sales History (`GET /api/manager/sales-history`)
- Manager Dashboard (`GET /api/dashboard/summary`)
- Employee Overview (`GET /api/pos/dashboard`)
- Employee Daily History (`GET /api/pos/daily-history`)

Rules:
- "Today" and date ranges use `settings.STORE_TIMEZONE` (default `Asia/Kolkata`, 00:00–23:59).
- Store (POS) sales include COMPLETED and REFUNDED sales, minus refunds.
  For employees, `store_cashier_id` restricts store sales strictly to their own bills.
- Online sales include orders whose status is CONFIRMED or later (excludes unpaid
  PENDING online orders and CANCELLED orders), minus any refunded payments.
  Online orders are ALWAYS store-wide; `confirmed_at` uses the OrderStatusHistory
  CONFIRMED timestamp when present (falling back to `placed_at`).
- `handled_by_me` is True when `actor_user_id` packed, dispatched, or completed the order.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.core.config import settings
from app.models.ecommerce import Order, OrderItem, OrderStatusHistory
from app.models.enums import OrderStatus, PaymentStatus, SaleStatus
from app.models.sales import Sale, SaleItem

CONFIRMED_ONLINE_STATUSES = {
    OrderStatus.CONFIRMED,
    OrderStatus.PACKING,
    OrderStatus.PACKED,
    OrderStatus.SHIPPED,
    OrderStatus.OUT_FOR_DELIVERY,
    OrderStatus.READY_FOR_PICKUP,
    OrderStatus.DELIVERED,
    OrderStatus.COMPLETED,
}

HANDLED_STATUSES = {
    OrderStatus.PACKED,
    OrderStatus.OUT_FOR_DELIVERY,
    OrderStatus.READY_FOR_PICKUP,
    OrderStatus.COMPLETED,
}


def q_money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def store_tz() -> ZoneInfo:
    return ZoneInfo(settings.STORE_TIMEZONE)


def today_in_store_tz(now: Optional[datetime] = None) -> date:
    base = now.astimezone(store_tz()) if now else datetime.now(store_tz())
    return base.date()


def date_bounds_utc(date_from: date, date_to: date) -> tuple[datetime, datetime]:
    tz = store_tz()
    start_local = datetime.combine(date_from, time.min, tzinfo=tz)
    end_local = datetime.combine(date_to, time.max, tzinfo=tz)
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)


def count_unpacked_online_orders(db: Session, shop_id: int) -> int:
    """Count confirmed online orders that have not been packed yet (for ORDERS nav badge)."""
    return int(
        db.scalar(
            select(func.count(Order.id)).where(
                Order.shop_id == shop_id,
                Order.status == OrderStatus.CONFIRMED,
            )
        )
        or 0
    )


@dataclass
class LineItemData:
    product_id: int
    product_name: str
    quantity: int
    returned_quantity: int
    unit_price: Decimal
    line_total: Decimal


@dataclass
class StoreSaleRowData:
    sale_id: int
    invoice_number: str
    sold_at: datetime
    party_name: str
    payment_method: str
    gross_total: Decimal
    refund_amount: Decimal
    net_total: Decimal
    item_count: int
    status: str
    items: list[LineItemData] = field(default_factory=list)


@dataclass
class OnlineOrderRowData:
    order_id: int
    order_number: str
    placed_at: datetime
    confirmed_at: datetime
    customer_name: str
    fulfillment_type: str
    payment_method: str
    payment_status: str
    status: str
    gross_total: Decimal
    refund_amount: Decimal
    net_total: Decimal
    item_count: int
    handled_by_me: bool
    items: list[LineItemData] = field(default_factory=list)


@dataclass
class ProductSummaryData:
    product_id: int
    product_name: str
    quantity_sold: int
    amount: Decimal


@dataclass
class UnifiedSalesResult:
    date_from: date
    date_to: date
    timezone: str
    store_total: Decimal
    store_bills_count: int
    store_items_count: int
    store_refunds: Decimal
    store_rows: list[StoreSaleRowData]
    store_products: list[ProductSummaryData]
    online_total: Decimal
    online_orders_count: int
    online_items_count: int
    online_refunds: Decimal
    online_rows: list[OnlineOrderRowData]
    online_products: list[ProductSummaryData]
    combined_total: Decimal
    combined_count: int
    combined_items_count: int
    combined_refunds: Decimal
    combined_products: list[ProductSummaryData]


def _order_confirmed_timestamp(order: Order) -> datetime:
    """Return the first CONFIRMED timestamp from status_history, else placed_at."""
    for h in sorted(order.status_history or [], key=lambda x: x.created_at):
        if h.status == OrderStatus.CONFIRMED:
            return h.created_at
    return order.placed_at


def _build_product_list(
    agg: dict[int, tuple[str, int, Decimal]],
    *,
    limit: Optional[int] = None,
) -> list[ProductSummaryData]:
    ordered = sorted(agg.items(), key=lambda kv: (kv[1][1], kv[1][2]), reverse=True)
    if limit is not None:
        ordered = ordered[:limit]
    return [
        ProductSummaryData(
            product_id=pid,
            product_name=name,
            quantity_sold=qty,
            amount=q_money(amt),
        )
        for pid, (name, qty, amt) in ordered
    ]


def _add_product(
    agg: dict[int, tuple[str, int, Decimal]],
    product_id: int,
    name: str,
    qty: int,
    amt: Decimal,
) -> None:
    if qty <= 0:
        return
    prev_name, prev_qty, prev_amt = agg.get(product_id, (name, 0, Decimal("0.00")))
    agg[product_id] = (prev_name or name, prev_qty + qty, q_money(prev_amt + amt))


def query_unified_sales(
    db: Session,
    shop_id: int,
    *,
    date_from: date,
    date_to: date,
    channel: Literal["all", "store", "online"] = "all",
    search: Optional[str] = None,
    store_cashier_id: Optional[int] = None,
    actor_user_id: Optional[int] = None,
    include_refunds_paid_in_range: bool = False,
    include_demo: bool = False,
) -> UnifiedSalesResult:
    """Single canonical query for STORE (POS) + ONLINE sales across all portals."""
    start_utc, end_utc = date_bounds_utc(date_from, date_to)
    search_clean = search.strip().lower() if search and search.strip() else None

    store_rows: list[StoreSaleRowData] = []
    online_rows: list[OnlineOrderRowData] = []
    store_prod_agg: dict[int, tuple[str, int, Decimal]] = {}
    online_prod_agg: dict[int, tuple[str, int, Decimal]] = {}
    combined_prod_agg: dict[int, tuple[str, int, Decimal]] = {}

    store_gross = Decimal("0.00")
    store_refunds = Decimal("0.00")
    store_items = 0

    online_gross = Decimal("0.00")
    online_refunds = Decimal("0.00")
    online_items = 0

    # --- 1. In-store POS sales ---
    if channel in ("all", "store"):
        sale_filters = [
            Sale.shop_id == shop_id,
            Sale.status.in_([SaleStatus.COMPLETED, SaleStatus.REFUNDED]),
            Sale.sold_at >= start_utc,
            Sale.sold_at <= end_utc,
        ]
        if not include_demo:
            sale_filters.append(Sale.is_demo.is_(False))
        if store_cashier_id is not None:
            sale_filters.append(Sale.cashier_id == store_cashier_id)

        sales = db.scalars(
            select(Sale)
            .options(
                joinedload(Sale.cashier),
                joinedload(Sale.items).joinedload(SaleItem.product),
                joinedload(Sale.payments),
            )
            .where(*sale_filters)
            .order_by(Sale.sold_at.desc(), Sale.id.desc())
        ).unique().all()

        for sale in sales:
            if search_clean and search_clean not in sale.receipt_number.lower():
                continue

            gross = q_money(sale.total_amount)
            refund_amt = q_money(
                sum(
                    (p.amount for p in sale.payments if p.status == PaymentStatus.REFUNDED),
                    Decimal("0.00"),
                )
            )
            if refund_amt == Decimal("0.00"):
                refund_amt = q_money(
                    sum(
                        (item.unit_price * item.returned_quantity for item in sale.items),
                        Decimal("0.00"),
                    )
                )
            net = q_money(gross - refund_amt)

            primary_payment = next(
                (p for p in sale.payments if p.status == PaymentStatus.COMPLETED),
                sale.payments[0] if sale.payments else None,
            )
            lines: list[LineItemData] = []
            net_qty = 0
            for item in sale.items:
                p_name = item.product.name if item.product else f"Product #{item.product_id}"
                sold_net = max(0, item.quantity - item.returned_quantity)
                net_qty += sold_net
                rev = q_money(item.unit_price * sold_net)
                _add_product(store_prod_agg, item.product_id, p_name, sold_net, rev)
                _add_product(combined_prod_agg, item.product_id, p_name, sold_net, rev)
                lines.append(
                    LineItemData(
                        product_id=item.product_id,
                        product_name=p_name,
                        quantity=item.quantity,
                        returned_quantity=item.returned_quantity,
                        unit_price=q_money(item.unit_price),
                        line_total=q_money(item.line_total),
                    )
                )

            store_gross += gross
            store_refunds += refund_amt
            store_items += net_qty
            store_rows.append(
                StoreSaleRowData(
                    sale_id=sale.id,
                    invoice_number=sale.receipt_number,
                    sold_at=sale.sold_at,
                    party_name=sale.customer_name
                    or (sale.cashier.full_name if sale.cashier else "Counter"),
                    payment_method=(
                        primary_payment.method.value.upper() if primary_payment else "CASH"
                    ),
                    gross_total=gross,
                    refund_amount=refund_amt,
                    net_total=net,
                    item_count=net_qty,
                    status=sale.status.value,
                    items=lines,
                )
            )

        # Optionally include refunds processed today for older POS bills (used by employee daily view)
        if include_refunds_paid_in_range:
            from app.models.ecommerce import Payment

            extra_filters = [
                Sale.shop_id == shop_id,
                Payment.status == PaymentStatus.REFUNDED,
                Payment.paid_at >= start_utc,
                Payment.paid_at <= end_utc,
            ]
            if store_cashier_id is not None:
                extra_filters.append(Sale.cashier_id == store_cashier_id)
            refund_payments_today = db.scalars(
                select(Payment).join(Sale, Sale.id == Payment.sale_id).where(*extra_filters)
            ).all()
            seen_sale_ids = {r.sale_id for r in store_rows}
            for rp in refund_payments_today:
                if rp.sale_id not in seen_sale_ids:
                    store_refunds += q_money(rp.amount)

    # --- 2. Online orders (ALWAYS store-wide; confirmed or later, minus refunds) ---
    if channel in ("all", "online"):
        order_filters = [
            Order.shop_id == shop_id,
            Order.status.in_(list(CONFIRMED_ONLINE_STATUSES)),
        ]
        if not include_demo:
            order_filters.append(Order.is_demo.is_(False))
        orders = db.scalars(
            select(Order)
            .options(
                joinedload(Order.customer),
                joinedload(Order.items).joinedload(OrderItem.product),
                joinedload(Order.payments),
                joinedload(Order.status_history),
            )
            .where(*order_filters)
            .order_by(Order.placed_at.desc(), Order.id.desc())
        ).unique().all()

        for order in orders:
            confirmed_at = _order_confirmed_timestamp(order)
            if confirmed_at.tzinfo is None:
                confirmed_at = confirmed_at.replace(tzinfo=timezone.utc)
            if confirmed_at < start_utc or confirmed_at > end_utc:
                continue
            if search_clean and search_clean not in order.order_number.lower():
                continue

            gross = q_money(order.total_amount)
            refund_amt = q_money(
                sum(
                    (p.amount for p in order.payments if p.status == PaymentStatus.REFUNDED),
                    Decimal("0.00"),
                )
            )
            net = q_money(gross - refund_amt)
            primary_payment = order.payments[0] if order.payments else None

            handled_by_me = False
            if actor_user_id is not None:
                handled_by_me = any(
                    h.changed_by_id == actor_user_id and h.status in HANDLED_STATUSES
                    for h in (order.status_history or [])
                )

            lines = []
            order_qty = 0
            for item in order.items:
                p_name = item.product.name if item.product else f"Product #{item.product_id}"
                order_qty += item.quantity
                rev = q_money(item.line_total)
                _add_product(online_prod_agg, item.product_id, p_name, item.quantity, rev)
                _add_product(combined_prod_agg, item.product_id, p_name, item.quantity, rev)
                lines.append(
                    LineItemData(
                        product_id=item.product_id,
                        product_name=p_name,
                        quantity=item.quantity,
                        returned_quantity=0,
                        unit_price=q_money(item.unit_price),
                        line_total=rev,
                    )
                )

            online_gross += gross
            online_refunds += refund_amt
            online_items += order_qty
            online_rows.append(
                OnlineOrderRowData(
                    order_id=order.id,
                    order_number=order.order_number,
                    placed_at=order.placed_at,
                    confirmed_at=confirmed_at,
                    customer_name=order.customer.full_name if order.customer else "Online Customer",
                    fulfillment_type=order.fulfillment_type,
                    payment_method=(order.payment_method or "online").upper(),
                    payment_status=primary_payment.status.value if primary_payment else "pending",
                    status=order.status.value,
                    gross_total=gross,
                    refund_amount=refund_amt,
                    net_total=net,
                    item_count=order_qty,
                    handled_by_me=handled_by_me,
                    items=lines,
                )
            )

        online_rows.sort(key=lambda r: r.confirmed_at, reverse=True)

    store_net = q_money(store_gross - store_refunds)
    online_net = q_money(online_gross - online_refunds)

    return UnifiedSalesResult(
        date_from=date_from,
        date_to=date_to,
        timezone=settings.STORE_TIMEZONE,
        store_total=store_net,
        store_bills_count=len(store_rows),
        store_items_count=store_items,
        store_refunds=q_money(store_refunds),
        store_rows=store_rows,
        store_products=_build_product_list(store_prod_agg),
        online_total=online_net,
        online_orders_count=len(online_rows),
        online_items_count=online_items,
        online_refunds=q_money(online_refunds),
        online_rows=online_rows,
        online_products=_build_product_list(online_prod_agg),
        combined_total=q_money(store_net + online_net),
        combined_count=len(store_rows) + len(online_rows),
        combined_items_count=store_items + online_items,
        combined_refunds=q_money(store_refunds + online_refunds),
        combined_products=_build_product_list(combined_prod_agg),
    )
