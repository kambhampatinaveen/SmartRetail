from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_current_shop_id, require_roles
from app.api.routes.inventory import _batch_stats_subquery, build_inventory_item_response
from app.api.routes.sales_history import compute_sales_history
from app.core.config import settings
from app.db.session import get_db
from app.models.catalog import Product
from app.models.ecommerce import Order
from app.models.enums import OrderStatus, ProductStatus, UserRole
from app.models.inventory import Inventory
from app.models.procurement import Supplier
from app.models.user import User
from app.schemas.dashboard import DashboardSummaryResponse

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary", response_model=DashboardSummaryResponse)
def get_dashboard_summary(
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> DashboardSummaryResponse:
    sellable_expr = (
        func.coalesce(Inventory.available_quantity, 0)
        - func.coalesce(Inventory.reserved_quantity, 0)
    )
    active_products = int(
        db.scalar(
            select(func.count(Product.id)).where(
                Product.shop_id == shop_id,
                Product.status == ProductStatus.ACTIVE,
                Product.is_demo.is_(False),
            )
        )
        or 0
    )
    past_products_count = int(
        db.scalar(
            select(func.count(Product.id)).where(
                Product.shop_id == shop_id,
                Product.status == ProductStatus.PAST,
                Product.is_demo.is_(False),
            )
        )
        or 0
    )
    out_of_stock_count = int(
        db.scalar(
            select(func.count(Product.id))
            .outerjoin(Inventory, Inventory.product_id == Product.id)
            .where(
                Product.shop_id == shop_id,
                Product.status == ProductStatus.ACTIVE,
                Product.is_demo.is_(False),
                sellable_expr <= 0,
            )
        )
        or 0
    )

    total_stock_value_raw = db.scalar(
        select(
            func.coalesce(
                func.sum(Inventory.available_quantity * Product.purchase_price),
                Decimal("0.00"),
            )
        )
        .join(Product, Product.id == Inventory.product_id)
        .where(
            Product.shop_id == shop_id,
            Product.status == ProductStatus.ACTIVE,
            Product.is_demo.is_(False),
        )
    )
    total_stock_value = Decimal(str(total_stock_value_raw or 0)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    total_employees = int(
        db.scalar(
            select(func.count(User.id)).where(
                User.role == UserRole.EMPLOYEE,
                User.shop_id == shop_id,
            )
        )
        or 0
    )
    active_employees = int(
        db.scalar(
            select(func.count(User.id)).where(
                User.role == UserRole.EMPLOYEE,
                User.shop_id == shop_id,
                User.is_active.is_(True),
            )
        )
        or 0
    )
    total_suppliers = int(
        db.scalar(select(func.count(Supplier.id)).where(Supplier.shop_id == shop_id)) or 0
    )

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

    active_order_statuses = [
        OrderStatus.PENDING,
        OrderStatus.CONFIRMED,
        OrderStatus.PACKED,
        OrderStatus.OUT_FOR_DELIVERY,
        OrderStatus.READY_FOR_PICKUP,
    ]
    orders_pending = int(
        db.scalar(
            select(func.count(Order.id)).where(
                Order.shop_id == shop_id,
                Order.is_demo.is_(False),
                Order.status.in_(active_order_statuses),
            )
        )
        or 0
    )

    tz = ZoneInfo(settings.STORE_TIMEZONE)
    today_local = datetime.now(tz).date()
    month_start = today_local.replace(day=1)
    today_summary, _, _ = compute_sales_history(
        db, shop_id, date_from=today_local, date_to=today_local
    )
    month_summary, _, _ = compute_sales_history(
        db, shop_id, date_from=month_start, date_to=today_local
    )

    return DashboardSummaryResponse(
        total_products=active_products,
        active_products=active_products,
        low_stock_count=len(low_stock_items),
        out_of_stock_count=out_of_stock_count,
        past_products_count=past_products_count,
        total_stock_value=total_stock_value,
        total_employees=total_employees,
        active_employees=active_employees,
        total_suppliers=total_suppliers,
        sales_today=today_summary.total_sales_amount,
        revenue_this_month=month_summary.total_sales_amount,
        orders_pending=orders_pending,
        low_stock_items=low_stock_items,
    )
