"""Manager dashboard summary endpoint using pure SQL aggregation + short TTL cache.

Replaces 10+ sequential queries and Python row-loading with 2-3 compact SQL queries.
Exposed at both `/api/dashboard/summary` and `/api/manager/dashboard/summary`.
"""

import threading
import time as monotonic_time
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_current_shop_id, require_roles
from app.api.routes.inventory import _batch_stats_subquery, build_inventory_item_response
from app.core.config import settings
from app.db.session import get_db
from app.models.catalog import Product
from app.models.ecommerce import Order, Payment
from app.models.enums import OrderStatus, PaymentStatus, ProductStatus, SaleStatus, UserRole
from app.models.inventory import Inventory
from app.models.procurement import Supplier
from app.models.sales import Sale
from app.models.user import User
from app.schemas.dashboard import DashboardSummaryResponse
from app.services.sales_query import CONFIRMED_ONLINE_STATUSES, date_bounds_utc

router = APIRouter(tags=["dashboard"])

_CACHE_LOCK = threading.Lock()
_CACHE: dict[int, tuple[float, DashboardSummaryResponse]] = {}
_CACHE_TTL_SECONDS = 30.0


def clear_dashboard_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


def _compute_dashboard_summary(db: Session, shop_id: int) -> DashboardSummaryResponse:
    sellable_expr = (
        func.coalesce(Inventory.available_quantity, 0)
        - func.coalesce(Inventory.reserved_quantity, 0)
    )

    # 1. Single SQL aggregation query for all product & stock metrics
    prod_row = db.execute(
        select(
            func.count(Product.id)
            .filter(Product.status == ProductStatus.ACTIVE, Product.is_demo.is_(False))
            .label("active_products"),
            func.count(Product.id)
            .filter(Product.status == ProductStatus.PAST, Product.is_demo.is_(False))
            .label("past_products"),
            func.count(Product.id)
            .filter(
                Product.status == ProductStatus.ACTIVE,
                Product.is_demo.is_(False),
                sellable_expr <= 0,
            )
            .label("out_of_stock"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            and_(
                                Product.status == ProductStatus.ACTIVE,
                                Product.is_demo.is_(False),
                            ),
                            func.coalesce(Inventory.available_quantity, 0) * Product.purchase_price,
                        ),
                        else_=Decimal("0.00"),
                    )
                ),
                Decimal("0.00"),
            ).label("stock_value"),
        )
        .select_from(Product)
        .outerjoin(Inventory, Inventory.product_id == Product.id)
        .where(Product.shop_id == shop_id)
    ).one()

    active_products = int(prod_row.active_products or 0)
    past_products_count = int(prod_row.past_products or 0)
    out_of_stock_count = int(prod_row.out_of_stock or 0)
    total_stock_value = Decimal(str(prod_row.stock_value or 0)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    # 2. Single SQL query combining staff, suppliers, pending orders, and today/month net sales
    tz = ZoneInfo(settings.STORE_TIMEZONE)
    today_local = datetime.now(tz).date()
    month_start = today_local.replace(day=1)
    today_start_utc, today_end_utc = date_bounds_utc(today_local, today_local)
    month_start_utc, month_end_utc = date_bounds_utc(month_start, today_local)

    active_order_statuses = [
        OrderStatus.PENDING,
        OrderStatus.CONFIRMED,
        OrderStatus.PACKED,
        OrderStatus.OUT_FOR_DELIVERY,
        OrderStatus.READY_FOR_PICKUP,
    ]

    pos_refund_subq = (
        select(
            Payment.sale_id,
            func.coalesce(func.sum(Payment.amount), Decimal("0.00")).label("refund_amt"),
        )
        .where(Payment.sale_id.is_not(None), Payment.status == PaymentStatus.REFUNDED)
        .group_by(Payment.sale_id)
        .subquery()
    )
    online_refund_subq = (
        select(
            Payment.order_id,
            func.coalesce(func.sum(Payment.amount), Decimal("0.00")).label("refund_amt"),
        )
        .where(Payment.order_id.is_not(None), Payment.status == PaymentStatus.REFUNDED)
        .group_by(Payment.order_id)
        .subquery()
    )

    counts_row = db.execute(
        select(
            select(func.count(User.id))
            .where(User.role == UserRole.EMPLOYEE, User.shop_id == shop_id)
            .scalar_subquery()
            .label("total_employees"),
            select(func.count(User.id))
            .where(
                User.role == UserRole.EMPLOYEE,
                User.shop_id == shop_id,
                User.is_active.is_(True),
            )
            .scalar_subquery()
            .label("active_employees"),
            select(func.count(Supplier.id))
            .where(Supplier.shop_id == shop_id)
            .scalar_subquery()
            .label("total_suppliers"),
            select(func.count(Order.id))
            .where(
                Order.shop_id == shop_id,
                Order.is_demo.is_(False),
                Order.status.in_(active_order_statuses),
            )
            .scalar_subquery()
            .label("orders_pending"),
            select(
                func.coalesce(
                    func.sum(
                        case(
                            (
                                and_(Sale.sold_at >= today_start_utc, Sale.sold_at <= today_end_utc),
                                func.greatest(
                                    Sale.total_amount
                                    - func.coalesce(pos_refund_subq.c.refund_amt, Decimal("0.00")),
                                    Decimal("0.00"),
                                ),
                            ),
                            else_=Decimal("0.00"),
                        )
                    ),
                    Decimal("0.00"),
                )
            )
            .select_from(Sale)
            .outerjoin(pos_refund_subq, pos_refund_subq.c.sale_id == Sale.id)
            .where(
                Sale.shop_id == shop_id,
                Sale.is_demo.is_(False),
                Sale.status.in_([SaleStatus.COMPLETED, SaleStatus.REFUNDED]),
                Sale.sold_at >= month_start_utc,
                Sale.sold_at <= month_end_utc,
            )
            .scalar_subquery()
            .label("pos_today"),
            select(
                func.coalesce(
                    func.sum(
                        func.greatest(
                            Sale.total_amount
                            - func.coalesce(pos_refund_subq.c.refund_amt, Decimal("0.00")),
                            Decimal("0.00"),
                        )
                    ),
                    Decimal("0.00"),
                )
            )
            .select_from(Sale)
            .outerjoin(pos_refund_subq, pos_refund_subq.c.sale_id == Sale.id)
            .where(
                Sale.shop_id == shop_id,
                Sale.is_demo.is_(False),
                Sale.status.in_([SaleStatus.COMPLETED, SaleStatus.REFUNDED]),
                Sale.sold_at >= month_start_utc,
                Sale.sold_at <= month_end_utc,
            )
            .scalar_subquery()
            .label("pos_month"),
            select(
                func.coalesce(
                    func.sum(
                        case(
                            (
                                and_(Order.placed_at >= today_start_utc, Order.placed_at <= today_end_utc),
                                func.greatest(
                                    Order.total_amount
                                    - func.coalesce(online_refund_subq.c.refund_amt, Decimal("0.00")),
                                    Decimal("0.00"),
                                ),
                            ),
                            else_=Decimal("0.00"),
                        )
                    ),
                    Decimal("0.00"),
                )
            )
            .select_from(Order)
            .outerjoin(online_refund_subq, online_refund_subq.c.order_id == Order.id)
            .where(
                Order.shop_id == shop_id,
                Order.is_demo.is_(False),
                Order.status.in_(list(CONFIRMED_ONLINE_STATUSES)),
                Order.placed_at >= month_start_utc,
                Order.placed_at <= month_end_utc,
            )
            .scalar_subquery()
            .label("online_today"),
            select(
                func.coalesce(
                    func.sum(
                        func.greatest(
                            Order.total_amount
                            - func.coalesce(online_refund_subq.c.refund_amt, Decimal("0.00")),
                            Decimal("0.00"),
                        )
                    ),
                    Decimal("0.00"),
                )
            )
            .select_from(Order)
            .outerjoin(online_refund_subq, online_refund_subq.c.order_id == Order.id)
            .where(
                Order.shop_id == shop_id,
                Order.is_demo.is_(False),
                Order.status.in_(list(CONFIRMED_ONLINE_STATUSES)),
                Order.placed_at >= month_start_utc,
                Order.placed_at <= month_end_utc,
            )
            .scalar_subquery()
            .label("online_month"),
        )
    ).one()

    sales_today = (
        Decimal(str(counts_row.pos_today or 0)) + Decimal(str(counts_row.online_today or 0))
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    revenue_this_month = (
        Decimal(str(counts_row.pos_month or 0)) + Decimal(str(counts_row.online_month or 0))
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    # 3. Single joined query for low-stock products table
    batch_stats = _batch_stats_subquery(shop_id)
    low_stock_rows = db.execute(
        select(
            Product,
            Inventory,
            func.coalesce(batch_stats.c.batch_count, 0),
            batch_stats.c.next_expiry_date,
        )
        .outerjoin(Inventory, Inventory.product_id == Product.id)
        .outerjoin(batch_stats, batch_stats.c.product_id == Product.id)
        .options(joinedload(Product.category))
        .where(
            Product.shop_id == shop_id,
            Product.status == ProductStatus.ACTIVE,
            Product.is_demo.is_(False),
            sellable_expr > 0,
            sellable_expr <= Product.min_stock,
        )
        .order_by(
            (sellable_expr - Product.min_stock).asc(),
            Product.name.asc(),
        )
    ).all()

    low_stock_items = [
        build_inventory_item_response(prod, inv, int(b_cnt), next_exp)
        for prod, inv, b_cnt, next_exp in low_stock_rows
    ]

    return DashboardSummaryResponse(
        total_products=active_products,
        active_products=active_products,
        low_stock_count=len(low_stock_items),
        out_of_stock_count=out_of_stock_count,
        past_products_count=past_products_count,
        total_stock_value=total_stock_value,
        total_employees=int(counts_row.total_employees or 0),
        active_employees=int(counts_row.active_employees or 0),
        total_suppliers=int(counts_row.total_suppliers or 0),
        sales_today=sales_today,
        revenue_this_month=revenue_this_month,
        orders_pending=int(counts_row.orders_pending or 0),
        low_stock_items=low_stock_items,
    )


def _serve_summary(
    shop_id: int,
    db: Session,
    refresh: bool,
) -> DashboardSummaryResponse:
    now_mono = monotonic_time.monotonic()
    if not refresh:
        with _CACHE_LOCK:
            entry = _CACHE.get(shop_id)
            if entry is not None and (now_mono - entry[0]) < _CACHE_TTL_SECONDS:
                return entry[1]

    summary = _compute_dashboard_summary(db, shop_id)
    with _CACHE_LOCK:
        _CACHE[shop_id] = (now_mono, summary)
    return summary


@router.get("/dashboard/summary", response_model=DashboardSummaryResponse)
def get_dashboard_summary(
    refresh: bool = Query(default=False),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> DashboardSummaryResponse:
    return _serve_summary(shop_id, db, refresh)


@router.get("/manager/dashboard/summary", response_model=DashboardSummaryResponse)
def get_manager_dashboard_summary(
    refresh: bool = Query(default=False),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> DashboardSummaryResponse:
    return _serve_summary(shop_id, db, refresh)
