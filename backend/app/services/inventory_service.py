"""Shared inventory query service (single source of truth for manager & employee)."""

from __future__ import annotations

import math
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.agents.inventory_agent import (
    compute_sellable,
    compute_stock_status,
    days_until_past,
)
from app.models.catalog import Category, Product
from app.models.enums import ProductStatus
from app.models.inventory import Inventory, InventoryBatch
from app.schemas.inventory import InventoryItemResponse, InventoryListResponse


def _q(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def batch_stats_subquery(shop_id: int):
    return (
        select(
            InventoryBatch.product_id,
            func.count(InventoryBatch.id).label("batch_count"),
            func.min(InventoryBatch.expiry_date).label("next_expiry_date"),
        )
        .where(
            InventoryBatch.shop_id == shop_id,
            InventoryBatch.quantity_remaining > 0,
        )
        .group_by(InventoryBatch.product_id)
        .subquery()
    )


def build_inventory_item_response(
    product: Product,
    inventory: Inventory | None,
    batch_count: int = 0,
    next_expiry_date: date | None = None,
    now: datetime | None = None,
) -> InventoryItemResponse:
    available = inventory.available_quantity if inventory else 0
    reserved = inventory.reserved_quantity if inventory else 0
    sellable = compute_sellable(inventory)
    stock_status = compute_stock_status(sellable, product.min_stock)
    updated_at = inventory.updated_at if inventory else product.updated_at
    countdown = (
        days_until_past(product.out_of_stock_since, now=now)
        if stock_status == "out_of_stock" and product.status == ProductStatus.ACTIVE
        else None
    )
    return InventoryItemResponse(
        product_id=product.id,
        product_name=product.name,
        barcode=product.barcode,
        category_id=product.category_id,
        category_name=product.category.name if product.category else "",
        unit=product.unit,
        price=_q(product.price),
        purchase_price=_q(product.purchase_price),
        available_quantity=available,
        reserved_quantity=reserved,
        sellable_quantity=sellable,
        min_stock=product.min_stock,
        stock_status=stock_status,
        is_low_stock=sellable <= product.min_stock,
        is_active=product.is_active,
        product_status=product.status,
        out_of_stock_since=product.out_of_stock_since,
        days_until_past=countdown,
        batch_count=batch_count,
        next_expiry_date=next_expiry_date,
        updated_at=updated_at,
    )


def list_active_inventory(
    db: Session,
    shop_id: int,
    *,
    search: Optional[str] = None,
    category_id: Optional[int] = None,
    stock_status: Optional[Literal["all", "low_stock", "out_of_stock", "in_stock"]] = None,
    low_stock_only: bool = False,
    page: int = 1,
    page_size: int = 50,
) -> InventoryListResponse:
    batch_stats = batch_stats_subquery(shop_id)
    sellable_expr = (
        func.coalesce(Inventory.available_quantity, 0)
        - func.coalesce(Inventory.reserved_quantity, 0)
    )

    base_active = [
        Product.shop_id == shop_id,
        Product.status == ProductStatus.ACTIVE,
        Product.is_demo.is_(False),
    ]
    # Combine all 3 inventory status counts into 1 SQL round-trip
    cnt_row = db.execute(
        select(
            func.count(Product.id).label("total_active"),
            func.count(Product.id)
            .filter(sellable_expr > 0, sellable_expr <= Product.min_stock)
            .label("low_stock"),
            func.count(Product.id)
            .filter(sellable_expr <= 0)
            .label("out_of_stock"),
        )
        .select_from(Product)
        .outerjoin(Inventory, Inventory.product_id == Product.id)
        .where(*base_active)
    ).one()
    total_in_inventory = int(cnt_row.total_active or 0)
    low_stock_count = int(cnt_row.low_stock or 0)
    out_of_stock_count = int(cnt_row.out_of_stock or 0)

    filters = list(base_active)
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        filters.append(or_(Product.name.ilike(pattern), Product.barcode.ilike(pattern)))
    if category_id is not None:
        filters.append(Product.category_id == category_id)
    if stock_status == "out_of_stock":
        filters.append(sellable_expr <= 0)
    elif stock_status == "low_stock":
        filters.append(sellable_expr > 0)
        filters.append(sellable_expr <= Product.min_stock)
    elif stock_status == "in_stock":
        filters.append(sellable_expr > Product.min_stock)
    elif low_stock_only:
        filters.append(sellable_expr <= Product.min_stock)

    total = int(
        db.scalar(
            select(func.count(Product.id))
            .outerjoin(Inventory, Inventory.product_id == Product.id)
            .where(*filters)
        )
        or 0
    )
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1

    rows = db.execute(
        select(
            Product,
            Inventory,
            func.coalesce(batch_stats.c.batch_count, 0),
            batch_stats.c.next_expiry_date,
        )
        .join(Category, Category.id == Product.category_id)
        .outerjoin(Inventory, Inventory.product_id == Product.id)
        .outerjoin(batch_stats, batch_stats.c.product_id == Product.id)
        .options(joinedload(Product.category))
        .where(*filters)
        .order_by(
            (sellable_expr <= 0).desc(),
            (sellable_expr <= Product.min_stock).desc(),
            Product.name.asc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    return InventoryListResponse(
        items=[
            build_inventory_item_response(prod, inv, int(b_cnt), next_exp)
            for prod, inv, b_cnt, next_exp in rows
        ],
        total=total,
        total_in_inventory=total_in_inventory,
        low_stock_count=low_stock_count,
        out_of_stock_count=out_of_stock_count,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )
