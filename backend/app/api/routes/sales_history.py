import csv
import io
import math
from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_shop_id, require_roles
from app.core.config import settings
from app.db.session import get_db
from app.models.user import User
from app.models.enums import UserRole
from app.schemas.sales_history import (
    SalesHistoryLineItem,
    SalesHistoryResponse,
    SalesHistoryRow,
    SalesHistorySummary,
    TopProductRow,
)
from app.services.sales_query import (
    query_unified_sales,
    store_tz,
    today_in_store_tz,
)

router = APIRouter(prefix="/manager/sales-history", tags=["manager-sales-history"])


def compute_sales_history(
    db: Session,
    shop_id: int,
    *,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    channel: Literal["all", "store", "online"] = "all",
    search: Optional[str] = None,
) -> tuple[SalesHistorySummary, list[TopProductRow], list[SalesHistoryRow]]:
    """Build unified STORE + ONLINE sales history via the shared sales_query service."""
    today = today_in_store_tz()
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

    res = query_unified_sales(
        db,
        shop_id,
        date_from=resolved_from,
        date_to=resolved_to,
        channel=channel,
        search=search,
    )

    rows: list[SalesHistoryRow] = []
    for sr in res.store_rows:
        rows.append(
            SalesHistoryRow(
                id=f"store-{sr.sale_id}",
                record_id=sr.sale_id,
                sold_at=sr.sold_at,
                reference_number=sr.invoice_number,
                channel="STORE",
                party_name=sr.party_name,
                item_count=sr.item_count,
                payment_method=sr.payment_method,
                gross_total=sr.gross_total,
                refund_amount=sr.refund_amount,
                net_total=sr.net_total,
                status=sr.status,
                items=[
                    SalesHistoryLineItem(
                        product_id=li.product_id,
                        product_name=li.product_name,
                        quantity=li.quantity,
                        unit_price=li.unit_price,
                        line_total=li.line_total,
                        returned_quantity=li.returned_quantity,
                    )
                    for li in sr.items
                ],
            )
        )
    for ol in res.online_rows:
        rows.append(
            SalesHistoryRow(
                id=f"online-{ol.order_id}",
                record_id=ol.order_id,
                sold_at=ol.confirmed_at,
                reference_number=ol.order_number,
                channel="ONLINE",
                party_name=ol.customer_name,
                item_count=ol.item_count,
                payment_method=ol.payment_method,
                gross_total=ol.gross_total,
                refund_amount=ol.refund_amount,
                net_total=ol.net_total,
                status=ol.status,
                items=[
                    SalesHistoryLineItem(
                        product_id=li.product_id,
                        product_name=li.product_name,
                        quantity=li.quantity,
                        unit_price=li.unit_price,
                        line_total=li.line_total,
                        returned_quantity=0,
                    )
                    for li in ol.items
                ],
            )
        )
    rows.sort(key=lambda r: r.sold_at, reverse=True)

    active_products = (
        res.store_products
        if channel == "store"
        else res.online_products
        if channel == "online"
        else res.combined_products
    )
    top_products = [
        TopProductRow(
            product_id=p.product_id,
            product_name=p.product_name,
            quantity_sold=p.quantity_sold,
            revenue=p.amount,
        )
        for p in active_products[:10]
    ]

    summary = SalesHistorySummary(
        date_from=resolved_from,
        date_to=resolved_to,
        timezone=settings.STORE_TIMEZONE,
        total_sales_amount=res.combined_total,
        total_bills_and_orders=res.combined_count,
        total_items_sold=res.combined_items_count,
        store_sales_amount=res.store_total,
        store_bills_count=res.store_bills_count,
        online_sales_amount=res.online_total,
        online_orders_count=res.online_orders_count,
        refunds_amount=res.combined_refunds,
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
    tz = store_tz()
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
