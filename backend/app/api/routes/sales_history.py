import csv
import io
import math
from datetime import date, datetime, time, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_current_shop_id, require_roles
from app.core.config import settings
from app.db.session import get_db
from app.models.ecommerce import Order, OrderItem, Payment
from app.models.enums import OrderStatus, PaymentStatus, SaleStatus, UserRole
from app.models.sales import Sale, SaleItem
from app.models.user import User
from app.schemas.sales_history import (
    SalesHistoryLineItem,
    SalesHistoryResponse,
    SalesHistoryRow,
    SalesHistorySummary,
    TopProductRow,
)

router = APIRouter(prefix="/manager/sales-history", tags=["manager-sales-history"])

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


def _q(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _store_tz() -> ZoneInfo:
    return ZoneInfo(settings.STORE_TIMEZONE)


def _today_in_store_tz() -> date:
    return datetime.now(_store_tz()).date()


def _date_bounds_utc(date_from: date, date_to: date) -> tuple[datetime, datetime]:
    tz = _store_tz()
    start_local = datetime.combine(date_from, time.min, tzinfo=tz)
    end_local = datetime.combine(date_to, time.max, tzinfo=tz)
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)


def compute_sales_history(
    db: Session,
    shop_id: int,
    *,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    channel: Literal["all", "store", "online"] = "all",
    search: Optional[str] = None,
) -> tuple[SalesHistorySummary, list[TopProductRow], list[SalesHistoryRow]]:
    """Build unified STORE + ONLINE sales history in the configured store timezone."""
    today = _today_in_store_tz()
    resolved_from = date_from or today
    resolved_to = date_to or resolved_from

    if resolved_from > resolved_to:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="'from' date cannot be after 'to' date.",
        )
    if resolved_from > today or resolved_to > today:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Dates cannot be in the future.",
        )

    start_utc, end_utc = _date_bounds_utc(resolved_from, resolved_to)
    search_clean = search.strip().lower() if search and search.strip() else None

    rows: list[SalesHistoryRow] = []
    top_map: dict[int, tuple[str, int, Decimal]] = {}

    store_sales_net = Decimal("0.00")
    store_count = 0
    online_sales_net = Decimal("0.00")
    online_count = 0
    total_refunds = Decimal("0.00")
    total_items_sold = 0

    def _add_top(product_id: int, name: str, qty: int, revenue: Decimal) -> None:
        if qty <= 0:
            return
        prev_name, prev_qty, prev_rev = top_map.get(
            product_id, (name, 0, Decimal("0.00"))
        )
        top_map[product_id] = (prev_name or name, prev_qty + qty, _q(prev_rev + revenue))

    # --- 1. In-store POS sales (COMPLETED or REFUNDED with net positive/refund accounted) ---
    if channel in ("all", "store"):
        sale_filters = [
            Sale.shop_id == shop_id,
            Sale.status.in_([SaleStatus.COMPLETED, SaleStatus.REFUNDED]),
            Sale.sold_at >= start_utc,
            Sale.sold_at <= end_utc,
        ]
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

            gross = _q(sale.total_amount)
            refund_amt = _q(
                sum(
                    (p.amount for p in sale.payments if p.status == PaymentStatus.REFUNDED),
                    Decimal("0.00"),
                )
            )
            # If no explicit refund payment row exists but items were returned, derive from returned_quantity.
            if refund_amt == Decimal("0.00"):
                refund_amt = _q(
                    sum(
                        (item.unit_price * item.returned_quantity for item in sale.items),
                        Decimal("0.00"),
                    )
                )
            net = _q(gross - refund_amt)

            primary_payment = next(
                (p for p in sale.payments if p.status == PaymentStatus.COMPLETED),
                sale.payments[0] if sale.payments else None,
            )
            line_items: list[SalesHistoryLineItem] = []
            net_qty = 0
            for item in sale.items:
                p_name = item.product.name if item.product else f"Product #{item.product_id}"
                sold_net = max(0, item.quantity - item.returned_quantity)
                net_qty += sold_net
                _add_top(
                    item.product_id,
                    p_name,
                    sold_net,
                    _q(item.unit_price * sold_net),
                )
                line_items.append(
                    SalesHistoryLineItem(
                        product_id=item.product_id,
                        product_name=p_name,
                        quantity=item.quantity,
                        unit_price=_q(item.unit_price),
                        line_total=_q(item.line_total),
                        returned_quantity=item.returned_quantity,
                    )
                )

            store_sales_net += net
            store_count += 1
            total_refunds += refund_amt
            total_items_sold += net_qty

            rows.append(
                SalesHistoryRow(
                    id=f"store-{sale.id}",
                    record_id=sale.id,
                    sold_at=sale.sold_at,
                    reference_number=sale.receipt_number,
                    channel="STORE",
                    party_name=sale.customer_name or (sale.cashier.full_name if sale.cashier else "Counter"),
                    item_count=net_qty,
                    payment_method=(
                        primary_payment.method.value.upper() if primary_payment else "CASH"
                    ),
                    gross_total=gross,
                    refund_amount=refund_amt,
                    net_total=net,
                    status=sale.status.value,
                    items=line_items,
                )
            )

    # --- 2. Online orders (CONFIRMED or later; exclude PENDING unpaid and CANCELLED) ---
    if channel in ("all", "online"):
        order_filters = [
            Order.shop_id == shop_id,
            Order.status.in_(list(CONFIRMED_ONLINE_STATUSES)),
            Order.placed_at >= start_utc,
            Order.placed_at <= end_utc,
        ]
        orders = db.scalars(
            select(Order)
            .options(
                joinedload(Order.customer),
                joinedload(Order.items).joinedload(OrderItem.product),
                joinedload(Order.payments),
            )
            .where(*order_filters)
            .order_by(Order.placed_at.desc(), Order.id.desc())
        ).unique().all()

        for order in orders:
            if search_clean and search_clean not in order.order_number.lower():
                continue

            gross = _q(order.total_amount)
            refund_amt = _q(
                sum(
                    (p.amount for p in order.payments if p.status == PaymentStatus.REFUNDED),
                    Decimal("0.00"),
                )
            )
            net = _q(gross - refund_amt)
            line_items = []
            order_qty = 0
            for item in order.items:
                p_name = item.product.name if item.product else f"Product #{item.product_id}"
                order_qty += item.quantity
                _add_top(item.product_id, p_name, item.quantity, _q(item.line_total))
                line_items.append(
                    SalesHistoryLineItem(
                        product_id=item.product_id,
                        product_name=p_name,
                        quantity=item.quantity,
                        unit_price=_q(item.unit_price),
                        line_total=_q(item.line_total),
                        returned_quantity=0,
                    )
                )

            online_sales_net += net
            online_count += 1
            total_refunds += refund_amt
            total_items_sold += order_qty

            rows.append(
                SalesHistoryRow(
                    id=f"online-{order.id}",
                    record_id=order.id,
                    sold_at=order.placed_at,
                    reference_number=order.order_number,
                    channel="ONLINE",
                    party_name=order.customer.full_name if order.customer else "Online Customer",
                    item_count=order_qty,
                    payment_method=(order.payment_method or "online").upper(),
                    gross_total=gross,
                    refund_amount=refund_amt,
                    net_total=net,
                    status=order.status.value,
                    items=line_items,
                )
            )

    rows.sort(key=lambda r: r.sold_at, reverse=True)
    top_products = [
        TopProductRow(
            product_id=pid,
            product_name=name,
            quantity_sold=qty,
            revenue=_q(rev),
        )
        for pid, (name, qty, rev) in sorted(
            top_map.items(),
            key=lambda kv: (kv[1][1], kv[1][2]),
            reverse=True,
        )[:10]
    ]

    summary = SalesHistorySummary(
        date_from=resolved_from,
        date_to=resolved_to,
        timezone=settings.STORE_TIMEZONE,
        total_sales_amount=_q(store_sales_net + online_sales_net),
        total_bills_and_orders=store_count + online_count,
        total_items_sold=total_items_sold,
        store_sales_amount=_q(store_sales_net),
        store_bills_count=store_count,
        online_sales_amount=_q(online_sales_net),
        online_orders_count=online_count,
        refunds_amount=_q(total_refunds),
    )
    return summary, top_products, rows


@router.get("", response_model=SalesHistoryResponse)
def get_sales_history(
    response: Response,
    date_from: Optional[date] = Query(default=None, alias="from"),
    date_to: Optional[date] = Query(default=None, alias="to"),
    channel: Literal["all", "store", "online"] = Query(default="all"),
    search: Optional[str] = Query(default=None, max_length=64),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> SalesHistoryResponse:
    response.headers["Cache-Control"] = "no-store"
    summary, top_products, rows = compute_sales_history(
        db,
        shop_id,
        date_from=date_from,
        date_to=date_to,
        channel=channel,
        search=search,
    )
    total = len(rows)
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    offset = (page - 1) * page_size
    page_rows = rows[offset : offset + page_size]

    return SalesHistoryResponse(
        summary=summary,
        top_products=top_products,
        items=page_rows,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/export-csv")
def export_sales_history_csv(
    date_from: Optional[date] = Query(default=None, alias="from"),
    date_to: Optional[date] = Query(default=None, alias="to"),
    channel: Literal["all", "store", "online"] = Query(default="all"),
    search: Optional[str] = Query(default=None, max_length=64),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    summary, _, rows = compute_sales_history(
        db,
        shop_id,
        date_from=date_from,
        date_to=date_to,
        channel=channel,
        search=search,
    )
    tz = _store_tz()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Date & Time",
            "Reference Number",
            "Channel",
            "Cashier / Customer",
            "Items",
            "Payment Method",
            "Gross Total",
            "Refunds",
            "Net Total",
            "Status",
        ]
    )
    for row in rows:
        local_dt = row.sold_at.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S")
        writer.writerow(
            [
                local_dt,
                row.reference_number,
                row.channel,
                row.party_name,
                row.item_count,
                row.payment_method,
                str(row.gross_total),
                str(row.refund_amount),
                str(row.net_total),
                row.status,
            ]
        )

    filename = f"sales-history-{summary.date_from}-to-{summary.date_to}.csv"
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
