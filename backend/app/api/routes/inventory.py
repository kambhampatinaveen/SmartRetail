import math
import uuid
from datetime import date, datetime, time, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import List, Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.agents.inventory_agent import (
    check_product,
    compute_sellable,
    compute_stock_status,
    days_until_past,
)
from app.services.email_service import bg_send_back_in_stock_emails
from app.services.event_bus import schedule_event
from app.services.inventory_service import (
    batch_stats_subquery as _batch_stats_subquery,
    build_inventory_item_response,
    list_active_inventory,
)
from app.api.deps import get_current_shop_id, require_roles
from app.core.audit import log_audit
from app.db.session import get_db
from app.models.catalog import Category, Product
from app.models.enums import ProductStatus, StockMovementType, UserRole
from app.models.inventory import Inventory, InventoryBatch, StockMovement
from app.models.procurement import Supplier
from app.models.user import User
from app.schemas.inventory import (
    AddStockRequest,
    AdjustStockRequest,
    InventoryItemResponse,
    InventoryListResponse,
    MinStockUpdateRequest,
    StockMovementListResponse,
    StockMovementResponse,
)

router = APIRouter(prefix="/inventory", tags=["inventory"])


def _q(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _get_or_lock_inventory(
    db: Session, shop_id: int, product_id: int
) -> tuple[Product, Inventory]:
    product = db.scalar(
        select(Product)
        .options(joinedload(Product.category))
        .where(Product.id == product_id, Product.shop_id == shop_id)
    )
    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found.",
        )

    inventory = db.scalar(
        select(Inventory)
        .where(Inventory.product_id == product_id, Inventory.shop_id == shop_id)
        .with_for_update()
    )
    if inventory is None:
        inventory = Inventory(
            shop_id=shop_id,
            product_id=product_id,
            available_quantity=0,
            reserved_quantity=0,
            reorder_point=product.min_stock,
        )
        db.add(inventory)
        db.flush()

    return product, inventory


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


def _batch_stats_subquery(shop_id: int):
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


@router.get("", response_model=InventoryListResponse)
def list_inventory(
    response: Response,
    search: Optional[str] = Query(default=None, max_length=100),
    category_id: Optional[int] = Query(default=None),
    stock_status: Optional[Literal["all", "low_stock", "out_of_stock", "in_stock"]] = Query(
        default=None, alias="status"
    ),
    low_stock_only: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> InventoryListResponse:
    """List ACTIVE products in inventory (read-only for employees, full view for managers)."""
    response.headers["Cache-Control"] = "no-store"
    return list_active_inventory(
        db,
        shop_id,
        search=search,
        category_id=category_id,
        stock_status=stock_status,
        low_stock_only=low_stock_only,
        page=page,
        page_size=page_size,
    )


@router.get("/low-stock", response_model=List[InventoryItemResponse])
def list_low_stock(
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> List[InventoryItemResponse]:
    batch_stats = _batch_stats_subquery(shop_id)
    sellable_expr = (
        func.coalesce(Inventory.available_quantity, 0)
        - func.coalesce(Inventory.reserved_quantity, 0)
    )
    rows = db.execute(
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
            sellable_expr <= Product.min_stock,
        )
        .order_by(
            (sellable_expr - Product.min_stock).asc(),
            Product.name.asc(),
        )
    ).all()
    return [
        build_inventory_item_response(prod, inv, int(b_cnt), next_exp)
        for prod, inv, b_cnt, next_exp in rows
    ]


@router.post("/{product_id}/add-stock", response_model=InventoryItemResponse)
def add_stock(
    product_id: int,
    payload: AddStockRequest,
    request: Request,
    background_tasks: BackgroundTasks = None,  # type: ignore[assignment]
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> InventoryItemResponse:
    if payload.supplier_id is not None:
        sup = db.scalar(
            select(Supplier).where(
                Supplier.id == payload.supplier_id,
                Supplier.shop_id == shop_id,
            )
        )
        if sup is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Supplier not found in your shop.",
            )

    product, inventory = _get_or_lock_inventory(db, shop_id, product_id)
    old_available = inventory.available_quantity
    old_sellable = compute_sellable(inventory)

    batch_number = (
        payload.batch_number.strip()
        if payload.batch_number and payload.batch_number.strip()
        else f"BATCH-{product_id}-{uuid.uuid4().hex[:6].upper()}"
    )
    existing_batch = db.scalar(
        select(InventoryBatch.id).where(
            InventoryBatch.product_id == product_id,
            InventoryBatch.batch_number == batch_number,
        )
    )
    if existing_batch is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Batch '{batch_number}' already exists for this product.",
        )

    unit_cost = _q(payload.unit_cost if payload.unit_cost is not None else product.purchase_price)

    batch = InventoryBatch(
        shop_id=shop_id,
        product_id=product_id,
        supplier_id=payload.supplier_id,
        batch_number=batch_number,
        quantity_received=payload.quantity,
        quantity_remaining=payload.quantity,
        unit_cost=unit_cost,
        manufactured_date=payload.manufactured_date,
        expiry_date=payload.expiry_date,
    )
    db.add(batch)
    db.flush()

    inventory.available_quantity += payload.quantity

    reactivated = False
    if product.status == ProductStatus.PAST:
        product.status = ProductStatus.ACTIVE
        product.is_active = True
        product.past_since = None
        product.out_of_stock_since = None
        product.out_of_stock_notifications_sent = 0
        reactivated = True

    if payload.min_stock is not None:
        product.min_stock = payload.min_stock
        inventory.reorder_point = payload.min_stock

    db.add(
        StockMovement(
            shop_id=shop_id,
            product_id=product_id,
            batch_id=batch.id,
            movement_type=StockMovementType.PURCHASE_IN,
            quantity_change=payload.quantity,
            reference_type="inventory_batch",
            reference_id=batch.id,
            performed_by_id=manager.id,
            notes=payload.reason,
        )
    )

    log_audit(
        db,
        actor_id=manager.id,
        shop_id=shop_id,
        action="product.restock_reactivated" if reactivated else "inventory.add_stock",
        entity_type="inventory",
        entity_id=product_id,
        old_values={"available_quantity": old_available},
        new_values={
            "available_quantity": inventory.available_quantity,
            "added_quantity": payload.quantity,
            "batch_number": batch_number,
            "reason": payload.reason,
            "reactivated": reactivated,
        },
        request=request,
    )

    db.flush()
    check_product(product.id, db=db)

    if reactivated:
        schedule_event(db, "product_status_changed", shop_id=shop_id, entity_id=product.id)
    schedule_event(db, "inventory_changed", shop_id=shop_id, entity_id=product.id)

    db.commit()
    db.refresh(product)
    db.refresh(inventory)
    new_sellable = compute_sellable(inventory)
    if old_sellable <= 0 and new_sellable > 0 and background_tasks is not None:
        background_tasks.add_task(bg_send_back_in_stock_emails, product.id)

    stats = db.execute(
        select(func.count(InventoryBatch.id), func.min(InventoryBatch.expiry_date)).where(
            InventoryBatch.product_id == product_id,
            InventoryBatch.shop_id == shop_id,
            InventoryBatch.quantity_remaining > 0,
        )
    ).one()
    return build_inventory_item_response(product, inventory, int(stats[0]), stats[1])


@router.post("/{product_id}/adjust", response_model=InventoryItemResponse)
def adjust_stock(
    product_id: int,
    payload: AdjustStockRequest,
    request: Request,
    background_tasks: BackgroundTasks = None,  # type: ignore[assignment]
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> InventoryItemResponse:
    product, inventory = _get_or_lock_inventory(db, shop_id, product_id)
    old_available = inventory.available_quantity
    old_sellable = compute_sellable(inventory)
    new_available = old_available + payload.quantity_change

    if new_available < 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Adjustment would result in negative stock "
                f"(current: {old_available}, change: {payload.quantity_change})."
            ),
        )

    inventory.available_quantity = new_available

    db.add(
        StockMovement(
            shop_id=shop_id,
            product_id=product_id,
            batch_id=None,
            movement_type=StockMovementType.ADJUSTMENT,
            quantity_change=payload.quantity_change,
            reference_type="manual_adjustment",
            reference_id=product_id,
            performed_by_id=manager.id,
            notes=payload.reason,
        )
    )

    log_audit(
        db,
        actor_id=manager.id,
        shop_id=shop_id,
        action="inventory.adjust",
        entity_type="inventory",
        entity_id=product_id,
        old_values={"available_quantity": old_available},
        new_values={
            "available_quantity": new_available,
            "quantity_change": payload.quantity_change,
            "reason": payload.reason,
        },
        request=request,
    )

    db.flush()
    check_product(product.id, db=db)

    schedule_event(db, "inventory_changed", shop_id=shop_id, entity_id=product.id)

    db.commit()
    db.refresh(product)
    db.refresh(inventory)
    new_sellable = compute_sellable(inventory)
    if old_sellable <= 0 and new_sellable > 0 and background_tasks is not None:
        background_tasks.add_task(bg_send_back_in_stock_emails, product.id)

    stats = db.execute(
        select(func.count(InventoryBatch.id), func.min(InventoryBatch.expiry_date)).where(
            InventoryBatch.product_id == product_id,
            InventoryBatch.shop_id == shop_id,
            InventoryBatch.quantity_remaining > 0,
        )
    ).one()
    return build_inventory_item_response(product, inventory, int(stats[0]), stats[1])


@router.patch("/{product_id}/min-stock", response_model=InventoryItemResponse)
def update_min_stock(
    product_id: int,
    payload: MinStockUpdateRequest,
    request: Request,
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> InventoryItemResponse:
    product, inventory = _get_or_lock_inventory(db, shop_id, product_id)
    old_min = product.min_stock
    product.min_stock = payload.min_stock
    inventory.reorder_point = payload.min_stock

    log_audit(
        db,
        actor_id=manager.id,
        shop_id=shop_id,
        action="inventory.update_min_stock",
        entity_type="product",
        entity_id=product_id,
        old_values={"min_stock": old_min},
        new_values={"min_stock": payload.min_stock},
        request=request,
    )

    db.flush()
    check_product(product.id, db=db)

    schedule_event(db, "inventory_changed", shop_id=shop_id, entity_id=product.id)

    db.commit()
    db.refresh(product)
    db.refresh(inventory)

    stats = db.execute(
        select(func.count(InventoryBatch.id), func.min(InventoryBatch.expiry_date)).where(
            InventoryBatch.product_id == product_id,
            InventoryBatch.shop_id == shop_id,
            InventoryBatch.quantity_remaining > 0,
        )
    ).one()
    return build_inventory_item_response(product, inventory, int(stats[0]), stats[1])


@router.get("/movements", response_model=StockMovementListResponse)
def list_stock_movements(
    product_id: Optional[int] = Query(default=None),
    movement_type: Optional[StockMovementType] = Query(default=None),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> StockMovementListResponse:
    filters = [StockMovement.shop_id == shop_id]
    if product_id is not None:
        filters.append(StockMovement.product_id == product_id)
    if movement_type is not None:
        filters.append(StockMovement.movement_type == movement_type)
    if date_from is not None:
        filters.append(
            StockMovement.created_at >= datetime.combine(date_from, time.min, tzinfo=timezone.utc)
        )
    if date_to is not None:
        filters.append(
            StockMovement.created_at <= datetime.combine(date_to, time.max, tzinfo=timezone.utc)
        )

    total = int(db.scalar(select(func.count(StockMovement.id)).where(*filters)) or 0)
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1

    movements = db.scalars(
        select(StockMovement)
        .options(
            joinedload(StockMovement.product),
            joinedload(StockMovement.batch),
            joinedload(StockMovement.performed_by),
        )
        .where(*filters)
        .order_by(StockMovement.created_at.desc(), StockMovement.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    return StockMovementListResponse(
        items=[
            StockMovementResponse(
                id=m.id,
                product_id=m.product_id,
                product_name=m.product.name if m.product else "",
                barcode=m.product.barcode if m.product else "",
                batch_id=m.batch_id,
                batch_number=m.batch.batch_number if m.batch else None,
                movement_type=m.movement_type,
                quantity_change=m.quantity_change,
                performed_by_id=m.performed_by_id,
                performed_by_name=m.performed_by.full_name if m.performed_by else None,
                notes=m.notes,
                reference_type=m.reference_type,
                created_at=m.created_at,
            )
            for m in movements
        ],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )
