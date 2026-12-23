"""Shared product domain service (single source of truth for manager, employee & customer)."""

from __future__ import annotations

import math
import threading
import time as monotonic_time
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal, Optional

from fastapi import HTTPException, Request, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.agents.inventory_agent import check_product
from app.core.audit import log_audit
from app.core.barcode import (
    barcode_lookup_candidates,
    classify_barcode_enum,
    normalize_barcode,
)
from app.models.catalog import (
    CatalogBarcode,
    CatalogProduct,
    Category,
    Product,
    ProductBarcode,
    ProductImage,
)
from app.models.enums import BarcodeType, ProductStatus, StockMovementType
from app.models.inventory import Inventory, InventoryBatch, StockMovement
from app.models.user import User
from app.schemas.product import (
    ProductCreate,
    ProductListResponse,
    ProductResponse,
    ProductTableItem,
)
from app.services.event_bus import schedule_event

# Short-lived in-process idempotency cache for double-click activation/create safety
_CREATE_IDEM_LOCK = threading.Lock()
_CREATE_IDEM_CACHE: dict[tuple[int, str], tuple[int, float]] = {}
_CREATE_IDEM_TTL_SECONDS = 300.0


def _lookup_create_idempotency(shop_id: int, key: Optional[str]) -> Optional[int]:
    if not key:
        return None
    now = monotonic_time.monotonic()
    with _CREATE_IDEM_LOCK:
        stale = [k for k, (_, ts) in _CREATE_IDEM_CACHE.items() if now - ts > _CREATE_IDEM_TTL_SECONDS]
        for k in stale:
            _CREATE_IDEM_CACHE.pop(k, None)
        entry = _CREATE_IDEM_CACHE.get((shop_id, key))
        return entry[0] if entry else None


def _store_create_idempotency(shop_id: int, key: Optional[str], product_id: int) -> None:
    if not key:
        return
    with _CREATE_IDEM_LOCK:
        _CREATE_IDEM_CACHE[(shop_id, key)] = (product_id, monotonic_time.monotonic())


def quantize_money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def to_product_response(product: Product) -> ProductResponse:
    price = quantize_money(product.price)
    purchase_price = quantize_money(product.purchase_price)
    margin_amount = quantize_money(price - purchase_price)
    margin_percent = (
        quantize_money((margin_amount / price) * Decimal("100"))
        if price > Decimal("0")
        else Decimal("0.00")
    )

    available = product.inventory.available_quantity if product.inventory else 0
    reserved = product.inventory.reserved_quantity if product.inventory else 0
    sellable = max(0, available - reserved)

    barcodes_list = [
        {
            "id": b.id,
            "barcode": b.barcode,
            "barcode_type": b.barcode_type.value,
            "is_primary": b.is_primary,
        }
        for b in (product.barcodes or [])
    ]

    images_list = [
        {
            "id": img.id,
            "product_id": img.product_id,
            "image_url": img.image_url,
            "image_path": img.image_path,
            "position": img.position,
            "created_at": img.created_at,
        }
        for img in sorted(
            (product.images or []),
            key=lambda x: (x.position, x.id),
        )
    ]
    main_image_url = images_list[0]["image_url"] if images_list else product.image_url

    return ProductResponse(
        id=product.id,
        name=product.name,
        barcode=product.barcode,
        barcodes=barcodes_list,
        catalog_product_id=product.catalog_product_id,
        sku=product.sku,
        category_id=product.category_id,
        category_name=product.category.name if product.category else "",
        description=product.description,
        price=price,
        purchase_price=purchase_price,
        margin_amount=margin_amount,
        margin_percent=margin_percent,
        image_url=main_image_url,
        images=images_list,
        unit=product.unit,
        min_stock=product.min_stock,
        available_quantity=available,
        reserved_quantity=reserved,
        is_low_stock=sellable <= product.min_stock,
        is_active=product.is_active,
        status=product.status,
        past_since=product.past_since,
        out_of_stock_since=product.out_of_stock_since,
        created_by_user_id=product.created_by_user_id,
        created_by_name=product.created_by.full_name if product.created_by else None,
        created_at=product.created_at,
        updated_at=product.updated_at,
    )


def load_product_full(db: Session, shop_id: int, product_id: int) -> Product:
    product = db.scalars(
        select(Product)
        .options(
            joinedload(Product.category),
            joinedload(Product.inventory),
            joinedload(Product.created_by),
            joinedload(Product.barcodes),
            joinedload(Product.images),
        )
        .where(Product.id == product_id, Product.shop_id == shop_id)
    ).unique().first()
    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found.",
        )
    return product


def find_product_by_barcode(
    db: Session,
    shop_id: int,
    raw_barcode: str,
) -> tuple[Product | None, str]:
    """Find a shop product by ANY of its barcodes (primary or linked in product_barcodes).

    Exact normalized match first, then UPC-A (12-digit) <-> EAN-13 (13-digit leading '0').
    Never filters by stock quantity or status so callers can report accurate errors.
    """
    norm = normalize_barcode(raw_barcode)
    candidates = barcode_lookup_candidates(raw_barcode)
    if not candidates:
        return None, norm

    opts = (
        joinedload(Product.category),
        joinedload(Product.inventory),
        joinedload(Product.barcodes),
    )

    # 1. Exact normalized match on product_barcodes or primary products.barcode
    pb_exact = db.scalar(
        select(ProductBarcode.product_id).where(
            ProductBarcode.shop_id == shop_id,
            func.upper(ProductBarcode.barcode) == candidates[0],
        )
    )
    if pb_exact is not None:
        prod = db.scalars(select(Product).options(*opts).where(Product.id == pb_exact)).unique().first()
        if prod is not None:
            return prod, norm

    exact = db.scalars(
        select(Product)
        .options(*opts)
        .where(
            Product.shop_id == shop_id,
            func.upper(Product.barcode) == candidates[0],
        )
    ).unique().first()
    if exact is not None:
        return exact, norm

    # 2. Equivalent UPC-A (12-digit) <-> EAN-13 (13-digit leading '0')
    if len(candidates) > 1:
        pb_equiv = db.scalar(
            select(ProductBarcode.product_id).where(
                ProductBarcode.shop_id == shop_id,
                func.upper(ProductBarcode.barcode).in_(candidates[1:]),
            )
        )
        if pb_equiv is not None:
            prod = db.scalars(select(Product).options(*opts).where(Product.id == pb_equiv)).unique().first()
            if prod is not None:
                return prod, norm

        equiv = db.scalars(
            select(Product)
            .options(*opts)
            .where(
                Product.shop_id == shop_id,
                func.upper(Product.barcode).in_(candidates[1:]),
            )
        ).unique().first()
        if equiv is not None:
            return equiv, norm

    return None, norm


def list_products_for_staff(
    db: Session,
    shop_id: int,
    *,
    search: Optional[str] = None,
    category_id: Optional[int] = None,
    product_status: Optional[Literal["active", "past"]] = None,
    page: int = 1,
    page_size: int = 10,
) -> ProductListResponse:
    base_scope = [Product.shop_id == shop_id]
    # Combine all 3 summary counts into 1 SQL round-trip
    counts_row = db.execute(
        select(
            func.count(Product.id)
            .filter(Product.status == ProductStatus.ACTIVE)
            .label("active_count"),
            func.count(Product.id)
            .filter(Product.status == ProductStatus.PAST)
            .label("past_count"),
            select(func.count(CatalogProduct.id)).scalar_subquery().label("catalog_count"),
        )
        .select_from(Product)
        .where(*base_scope)
    ).one()
    active_count = int(counts_row.active_count or 0)
    past_count = int(counts_row.past_count or 0)
    catalog_count = int(counts_row.catalog_count or 0)

    filters = list(base_scope)
    if search and search.strip():
        raw_q = search.strip()
        pattern = f"%{raw_q}%"
        norm_cands = barcode_lookup_candidates(raw_q)
        bc_clauses = [Product.name.ilike(pattern), Product.barcode.ilike(pattern)]
        pb_ids_sub = select(ProductBarcode.product_id).where(
            ProductBarcode.shop_id == shop_id,
            ProductBarcode.barcode.ilike(pattern),
        )
        bc_clauses.append(Product.id.in_(pb_ids_sub))
        if norm_cands:
            bc_clauses.append(func.upper(Product.barcode).in_(norm_cands))
            pb_exact_sub = select(ProductBarcode.product_id).where(
                ProductBarcode.shop_id == shop_id,
                func.upper(ProductBarcode.barcode).in_(norm_cands),
            )
            bc_clauses.append(Product.id.in_(pb_exact_sub))
        filters.append(or_(*bc_clauses))
    if category_id is not None:
        filters.append(Product.category_id == category_id)
    if product_status is not None:
        filters.append(Product.status == ProductStatus(product_status))

    total = int(db.scalar(select(func.count(Product.id)).where(*filters)) or 0)
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1

    products = db.scalars(
        select(Product)
        .options(joinedload(Product.category))
        .where(*filters)
        .order_by(Product.name.asc(), Product.id.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    return ProductListResponse(
        items=[
            ProductTableItem(
                id=p.id,
                name=p.name,
                category_id=p.category_id,
                category_name=p.category.name if p.category else "",
                price=quantize_money(p.price),
                status=p.status,
                past_since=p.past_since,
            )
            for p in products
        ],
        total=total,
        active_count=active_count,
        past_count=past_count,
        catalog_count=catalog_count,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def create_product_record(
    db: Session,
    shop_id: int,
    actor: User,
    payload: ProductCreate,
    request: Request | None = None,
) -> Product:
    """Create a product, its initial inventory, barcodes, batch/movement, audit log, and agent check.

    Queues `product_created` and `inventory_changed` events to publish strictly after commit.
    """
    existing_idem_id = _lookup_create_idempotency(shop_id, payload.idempotency_key)
    if existing_idem_id is not None:
        existing_idem = db.get(Product, existing_idem_id)
        if existing_idem is not None and existing_idem.shop_id == shop_id:
            return existing_idem

    # Require >= 1 stock when activating an item from the reference catalog
    if payload.lookup_source == "catalog" and payload.catalog_product_id and payload.initial_stock < 1:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Initial stock quantity must be at least 1 when activating a catalog product.",
        )

    cat = db.scalar(
        select(Category).where(
            Category.id == payload.category_id,
            Category.shop_id == shop_id,
        )
    )
    if cat is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Category not found in your shop.",
        )

    normalized_barcode: Optional[str] = None
    if not payload.no_barcode and payload.barcode:
        normalized_barcode = normalize_barcode(payload.barcode) or None

    if normalized_barcode:
        existing_bc, _ = find_product_by_barcode(db, shop_id, normalized_barcode)
        if existing_bc is not None:
            if existing_bc.status == ProductStatus.PAST:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"This barcode already belongs to past product '{existing_bc.name}'. "
                        "Ask the manager to restock it instead of creating a duplicate."
                    ),
                )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"This barcode already belongs to {existing_bc.name}.",
            )

    cleaned_sku = payload.sku.strip() or None if payload.sku else None
    if (
        cleaned_sku
        and db.scalar(
            select(Product.id).where(
                Product.shop_id == shop_id,
                Product.sku == cleaned_sku,
            )
        )
        is not None
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A product with SKU '{cleaned_sku}' already exists in your shop.",
        )

    catalog_product_id = payload.catalog_product_id
    if catalog_product_id is not None:
        cat_entry = db.get(CatalogProduct, catalog_product_id)
        if cat_entry is None:
            catalog_product_id = None

    images_payload = payload.images
    main_img = (
        images_payload[0].image_url
        if images_payload
        else (payload.image_url.strip() if payload.image_url and payload.image_url.strip() else None)
    )

    product = Product(
        shop_id=shop_id,
        name=payload.name,
        barcode=normalized_barcode,
        catalog_product_id=catalog_product_id,
        sku=cleaned_sku,
        category_id=payload.category_id,
        description=payload.description,
        price=quantize_money(payload.price),
        purchase_price=quantize_money(payload.purchase_price),
        image_url=main_img,
        unit=payload.unit.strip() or "unit",
        min_stock=payload.min_stock,
        is_active=payload.is_active,
        status=ProductStatus.ACTIVE if payload.is_active else ProductStatus.PAST,
        created_by_user_id=actor.id,
    )
    db.add(product)
    db.flush()

    # Save 0–3 product_images in explicit order (position 0 = main image)
    if images_payload is not None:
        for idx, img_in in enumerate(images_payload[:3]):
            db.add(
                ProductImage(
                    product_id=product.id,
                    image_url=img_in.image_url.strip(),
                    image_path=img_in.image_path.strip() if img_in.image_path else None,
                    position=idx,
                )
            )
    elif main_img:
        db.add(
            ProductImage(
                product_id=product.id,
                image_url=main_img,
                image_path=None,
                position=0,
            )
        )

    # Copy all barcodes into product_barcodes (primary + any linked catalog_barcodes)
    added_pb: set[str] = set()
    if normalized_barcode:
        btype_str, _ = classify_barcode_enum(normalized_barcode)
        db.add(
            ProductBarcode(
                product_id=product.id,
                shop_id=shop_id,
                barcode=normalized_barcode,
                barcode_type=BarcodeType(btype_str),
                is_primary=True,
            )
        )
        added_pb.add(normalized_barcode.upper())

    if catalog_product_id is not None:
        cat_bcs = db.scalars(
            select(CatalogBarcode).where(
                CatalogBarcode.catalog_product_id == catalog_product_id
            )
        ).all()
        for cb in cat_bcs:
            bc_norm = normalize_barcode(cb.barcode)
            if not bc_norm or bc_norm.upper() in added_pb:
                continue
            conflict = db.scalar(
                select(ProductBarcode.id).where(
                    ProductBarcode.shop_id == shop_id,
                    func.upper(ProductBarcode.barcode) == bc_norm.upper(),
                )
            )
            if conflict is None:
                db.add(
                    ProductBarcode(
                        product_id=product.id,
                        shop_id=shop_id,
                        barcode=bc_norm,
                        barcode_type=cb.barcode_type,
                        is_primary=(not added_pb),
                    )
                )
                added_pb.add(bc_norm.upper())

    # Upsert reference catalog entry after product creation (skipped when no barcode)
    if normalized_barcode:
        from app.services.barcode_lookup import upsert_catalog_from_product_save

        entry = upsert_catalog_from_product_save(
            db,
            shop_id,
            actor,
            barcode=normalized_barcode,
            name=product.name,
            brand=payload.brand,
            size_label=payload.size_label,
            category_id=product.category_id,
            image_url=product.image_url,
            description=product.description,
            suggested_price=payload.suggested_price,
            suggested_purchase_price=payload.suggested_purchase_price,
            lookup_source=payload.lookup_source,
            existing_catalog_id=catalog_product_id,
        )
        if entry is not None and product.catalog_product_id != entry.id:
            product.catalog_product_id = entry.id
            db.flush()
            # Audit manual or external catalog additions
            if catalog_product_id is None:
                log_audit(
                    db,
                    actor_id=actor.id,
                    shop_id=shop_id,
                    action="catalog.create_from_product",
                    entity_type="catalog_product",
                    entity_id=entry.id,
                    new_values={
                        "barcode": entry.barcode,
                        "name": entry.name,
                        "source": entry.source.value,
                        "is_verified": entry.is_verified,
                    },
                    request=request,
                )

    db.add(
        Inventory(
            shop_id=shop_id,
            product_id=product.id,
            available_quantity=payload.initial_stock,
            reserved_quantity=0,
            reorder_point=payload.min_stock,
        )
    )

    if payload.initial_stock > 0:
        batch = InventoryBatch(
            shop_id=shop_id,
            product_id=product.id,
            batch_number=f"INIT-{product.id}",
            quantity_received=payload.initial_stock,
            quantity_remaining=payload.initial_stock,
            unit_cost=product.purchase_price,
        )
        db.add(batch)
        db.flush()

        db.add(
            StockMovement(
                shop_id=shop_id,
                product_id=product.id,
                batch_id=batch.id,
                movement_type=StockMovementType.PURCHASE_IN,
                quantity_change=payload.initial_stock,
                reference_type="product_init",
                reference_id=product.id,
                performed_by_id=actor.id,
                notes="Initial stock set on product creation",
            )
        )

    log_audit(
        db,
        actor_id=actor.id,
        shop_id=shop_id,
        action="product.create",
        entity_type="product",
        entity_id=product.id,
        new_values={
            "name": product.name,
            "barcode": product.barcode,
            "price": str(product.price),
            "purchase_price": str(product.purchase_price),
            "min_stock": product.min_stock,
            "initial_stock": payload.initial_stock,
            "created_by_user_id": actor.id,
            "created_by_name": actor.full_name,
            "created_by_role": actor.role.value,
        },
        request=request,
    )

    db.flush()
    check_product(product.id, db=db)

    schedule_event(db, "product_created", shop_id=shop_id, entity_id=product.id)
    schedule_event(db, "inventory_changed", shop_id=shop_id, entity_id=product.id)
    _store_create_idempotency(shop_id, payload.idempotency_key, product.id)
    return product
