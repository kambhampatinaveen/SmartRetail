import threading
import time as monotonic_time
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.inventory_agent import check_product
from app.api.deps import get_current_shop_id, require_roles
from app.core.audit import log_audit
from app.core.barcode import (
    barcode_lookup_candidates,
    classify_barcode_enum,
    normalize_barcode,
)
from app.core.storage import MAX_PRODUCT_IMAGES, get_storage
from app.db.session import get_db
from app.models.catalog import CatalogBarcode, Category, Product, ProductBarcode, ProductImage
from app.models.enums import BarcodeType, ProductStatus, UserRole
from app.models.user import User
from app.schemas.product import (
    BarcodeEntryResponse,
    BarcodeLinkRequest,
    ImageUploadResponse,
    MultiImageUploadResponse,
    ProductCreate,
    ProductListResponse,
    ProductResponse,
    ProductUpdate,
)
from app.schemas.product_catalog import UnifiedBarcodeLookupResponse
from app.services.barcode_lookup import lookup_barcode_unified
from app.services.event_bus import schedule_event
from app.services.product_service import (
    create_product_record,
    list_products_for_staff,
    load_product_full,
    quantize_money,
    to_product_response,
)

router = APIRouter(prefix="/products", tags=["products"])

# Simple per-user sliding-window rate limiter for barcode lookup (20 req / 10s)
_LOOKUP_RATE_LOCK = threading.Lock()
_LOOKUP_TIMESTAMPS: dict[int, deque[float]] = defaultdict(deque)
_LOOKUP_MAX_PER_WINDOW = 20
_LOOKUP_WINDOW_SECONDS = 10.0


def _check_lookup_rate_limit(user_id: int) -> None:
    now = monotonic_time.monotonic()
    with _LOOKUP_RATE_LOCK:
        dq = _LOOKUP_TIMESTAMPS[user_id]
        while dq and now - dq[0] > _LOOKUP_WINDOW_SECONDS:
            dq.popleft()
        if len(dq) >= _LOOKUP_MAX_PER_WINDOW:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many barcode lookups. Please wait a moment and try again.",
            )
        dq.append(now)


@router.get("/lookup-barcode/{barcode}", response_model=UnifiedBarcodeLookupResponse)
def lookup_barcode_for_add_product(
    barcode: str,
    response: Response,
    user: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> UnifiedBarcodeLookupResponse:
    """Unified lookup: shop products -> local catalog -> external API -> not_found."""
    _check_lookup_rate_limit(user.id)
    response.headers["Cache-Control"] = "no-store"
    return lookup_barcode_unified(db, shop_id, barcode)


@router.post("/upload-image", response_model=ImageUploadResponse)
async def upload_product_image(
    file: UploadFile = File(...),
    _: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
) -> ImageUploadResponse:
    """Upload a single product image to Supabase Storage (employees and managers only)."""
    storage = get_storage()
    image_url, image_path = await storage.save_image_with_path(file, folder=f"products/{shop_id}")
    return ImageUploadResponse(image_url=image_url, image_path=image_path)


@router.post("/upload-images", response_model=MultiImageUploadResponse)
async def upload_product_images(
    files: list[UploadFile] = File(...),
    _: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
) -> MultiImageUploadResponse:
    """Batch-upload 1–3 product images to Supabase Storage; rolls back on partial failure."""
    if not files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please choose at least one image file.",
        )
    if len(files) > MAX_PRODUCT_IMAGES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"You can upload at most {MAX_PRODUCT_IMAGES} images per product.",
        )

    storage = get_storage()
    uploaded: list[ImageUploadResponse] = []
    try:
        for f in files:
            url, path = await storage.save_image_with_path(f, folder=f"products/{shop_id}")
            uploaded.append(ImageUploadResponse(image_url=url, image_path=path))
    except Exception:
        for u in uploaded:
            storage.delete_object(u.image_path)
        raise
    return MultiImageUploadResponse(images=uploaded)


@router.delete("/uploaded-image", status_code=status.HTTP_200_OK)
def delete_unsaved_uploaded_image(
    image_path: str = Query(..., min_length=1, max_length=500),
    _: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
) -> dict[str, str]:
    """Delete an unsaved uploaded image scoped to the staff member's shop folder."""
    expected_prefix = f"products/{shop_id}/"
    cleaned = image_path.lstrip("/").replace("..", "")
    if not cleaned.startswith(expected_prefix):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only remove uploaded images belonging to your shop.",
        )
    get_storage().delete_object(cleaned)
    return {"detail": "Uploaded image removed."}


@router.get("", response_model=ProductListResponse)
def list_products(
    response: Response,
    search: Optional[str] = Query(default=None, max_length=100),
    category_id: Optional[int] = Query(default=None),
    product_status: Optional[Literal["active", "past"]] = Query(default=None, alias="status"),
    is_active: Optional[bool] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    user: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> ProductListResponse:
    """List products. Employees always see ACTIVE products only."""
    response.headers["Cache-Control"] = "no-store"
    resolved_status = product_status
    if user.role == UserRole.EMPLOYEE:
        resolved_status = "active"
    elif resolved_status is None and is_active is not None:
        resolved_status = "active" if is_active else "past"

    return list_products_for_staff(
        db,
        shop_id,
        search=search,
        category_id=category_id,
        product_status=resolved_status,
        page=page,
        page_size=page_size,
    )


@router.get("/{product_id}", response_model=ProductResponse)
def get_product(
    product_id: int,
    response: Response,
    user: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> ProductResponse:
    response.headers["Cache-Control"] = "no-store"
    product = load_product_full(db, shop_id, product_id)
    if user.role == UserRole.EMPLOYEE and product.status != ProductStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found.",
        )
    return to_product_response(product)


@router.post("", response_model=ProductResponse, status_code=status.HTTP_201_CREATED)
def create_product(
    payload: ProductCreate,
    request: Request,
    actor: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> ProductResponse:
    """Create a product (allowed for both managers and employees). Cleans up uploaded files on failure."""
    new_paths = [
        img.image_path
        for img in (payload.images or [])
        if img.image_path
    ]
    try:
        product = create_product_record(db, shop_id, actor, payload, request=request)
        db.commit()
    except Exception:
        db.rollback()
        storage = get_storage()
        for p in new_paths:
            storage.delete_object(p)
        raise
    return to_product_response(load_product_full(db, shop_id, product.id))


@router.put("/{product_id}", response_model=ProductResponse)
def update_product(
    product_id: int,
    payload: ProductUpdate,
    request: Request,
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> ProductResponse:
    """Edit product details / price (MANAGER ONLY)."""
    product = load_product_full(db, shop_id, product_id)
    updates = payload.model_dump(exclude_unset=True)

    old_values = {
        "name": product.name,
        "barcode": product.barcode,
        "category_id": product.category_id,
        "price": str(quantize_money(product.price)),
        "purchase_price": str(quantize_money(product.purchase_price)),
        "min_stock": product.min_stock,
        "is_active": product.is_active,
    }

    if "category_id" in updates and updates["category_id"] is not None:
        cat = db.scalar(
            select(Category).where(
                Category.id == updates["category_id"],
                Category.shop_id == shop_id,
            )
        )
        if cat is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Category not found in your shop.",
            )
        product.category_id = updates["category_id"]

    if "barcode" in updates:
        if updates["barcode"] is None:
            product.barcode = None
        else:
            norm_bc = normalize_barcode(updates["barcode"])
            if norm_bc:
                candidates = barcode_lookup_candidates(norm_bc)
                conflict = db.scalar(
                    select(Product).where(
                        Product.shop_id == shop_id,
                        func.upper(Product.barcode).in_(candidates),
                        Product.id != product_id,
                    )
                )
                if conflict is not None:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"This barcode already belongs to {conflict.name}.",
                    )
                product.barcode = norm_bc
            else:
                product.barcode = None

    if "sku" in updates:
        sku = updates["sku"].strip() if isinstance(updates["sku"], str) else None
        sku = sku or None
        if sku is not None:
            conflict_sku = db.scalar(
                select(Product.id).where(
                    Product.shop_id == shop_id,
                    Product.sku == sku,
                    Product.id != product_id,
                )
            )
            if conflict_sku is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Another product in your shop already uses SKU '{sku}'.",
                )
        product.sku = sku

    if "name" in updates and updates["name"] is not None:
        product.name = updates["name"]
    if "description" in updates:
        product.description = updates["description"]
    if "price" in updates and updates["price"] is not None:
        product.price = quantize_money(updates["price"])
    if "purchase_price" in updates and updates["purchase_price"] is not None:
        product.purchase_price = quantize_money(updates["purchase_price"])
    removed_storage_paths: list[str] = []
    added_storage_paths: list[str] = []
    if "images" in updates and updates["images"] is not None:
        new_imgs = payload.images or []
        old_paths = {img.image_path for img in (product.images or []) if img.image_path}
        new_paths = {img.image_path.strip() for img in new_imgs if img.image_path}
        removed_storage_paths = [p for p in old_paths if p not in new_paths]
        added_storage_paths = [p for p in new_paths if p not in old_paths]

        # Replace ordered product_images rows
        product.images.clear()
        db.flush()
        for idx, img_in in enumerate(new_imgs[:MAX_PRODUCT_IMAGES]):
            product.images.append(
                ProductImage(
                    product_id=product.id,
                    image_url=img_in.image_url.strip(),
                    image_path=img_in.image_path.strip() if img_in.image_path else None,
                    position=idx,
                )
            )
        product.image_url = new_imgs[0].image_url.strip() if new_imgs else None
    elif "image_url" in updates:
        product.image_url = updates["image_url"]
    if "unit" in updates and updates["unit"] is not None:
        product.unit = updates["unit"].strip() or "unit"
    if "min_stock" in updates and updates["min_stock"] is not None:
        product.min_stock = updates["min_stock"]
        if product.inventory is not None:
            product.inventory.reorder_point = updates["min_stock"]
    if "is_active" in updates and updates["is_active"] is not None:
        product.is_active = updates["is_active"]
        product.status = ProductStatus.ACTIVE if updates["is_active"] else ProductStatus.PAST
        if updates["is_active"]:
            product.past_since = None
        elif product.past_since is None:
            product.past_since = datetime.now(timezone.utc)

    new_values = {
        "name": product.name,
        "barcode": product.barcode,
        "category_id": product.category_id,
        "price": str(quantize_money(product.price)),
        "purchase_price": str(quantize_money(product.purchase_price)),
        "min_stock": product.min_stock,
        "is_active": product.is_active,
    }

    price_changed = (
        old_values["price"] != new_values["price"]
        or old_values["purchase_price"] != new_values["purchase_price"]
    )
    log_audit(
        db,
        actor_id=manager.id,
        shop_id=shop_id,
        action="product.price_change" if price_changed else "product.update",
        entity_type="product",
        entity_id=product.id,
        old_values=old_values,
        new_values=new_values,
        request=request,
    )

    db.flush()
    if "min_stock" in updates:
        check_product(product.id, db=db)

    schedule_event(db, "product_updated", shop_id=shop_id, entity_id=product.id)
    if old_values["is_active"] != new_values["is_active"]:
        schedule_event(db, "product_status_changed", shop_id=shop_id, entity_id=product.id)
    if "min_stock" in updates:
        schedule_event(db, "inventory_changed", shop_id=shop_id, entity_id=product.id)

    try:
        db.commit()
    except Exception:
        db.rollback()
        storage = get_storage()
        for p in added_storage_paths:
            storage.delete_object(p)
        raise

    # Delete removed Supabase Storage objects ONLY after DB commit succeeds
    if removed_storage_paths:
        storage = get_storage()
        for p in removed_storage_paths:
            storage.delete_object(p)

    return to_product_response(load_product_full(db, shop_id, product.id))


@router.delete("/{product_id}/images/{image_id}", response_model=ProductResponse)
def delete_product_image(
    product_id: int,
    image_id: int,
    request: Request,
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> ProductResponse:
    """Remove a single product image (MANAGER ONLY), delete from Supabase, re-index positions."""
    product = load_product_full(db, shop_id, product_id)
    target = next((img for img in (product.images or []) if img.id == image_id), None)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product image not found.",
        )
    removed_path = target.image_path
    removed_url = target.image_url
    product.images.remove(target)
    db.flush()

    remaining = sorted(product.images, key=lambda x: (x.position, x.id))
    for idx, img in enumerate(remaining):
        img.position = idx
    product.image_url = remaining[0].image_url if remaining else None

    log_audit(
        db,
        actor_id=manager.id,
        shop_id=shop_id,
        action="product.image_delete",
        entity_type="product",
        entity_id=product.id,
        old_values={"image_id": image_id},
        request=request,
    )
    schedule_event(db, "product_updated", shop_id=shop_id, entity_id=product.id)
    db.commit()

    storage = get_storage()
    if removed_path:
        storage.delete_object(removed_path)
    elif removed_url:
        storage.delete_image(removed_url)

    return to_product_response(load_product_full(db, shop_id, product.id))


@router.delete("/{product_id}", response_model=ProductResponse)
def deactivate_product(
    product_id: int,
    request: Request,
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> ProductResponse:
    """Move a product to PAST PRODUCTS (MANAGER ONLY)."""
    product = load_product_full(db, shop_id, product_id)
    now = datetime.now(timezone.utc)
    old_status = product.status.value
    product.is_active = False
    product.status = ProductStatus.PAST
    product.past_since = now

    log_audit(
        db,
        actor_id=manager.id,
        shop_id=shop_id,
        action="product.move_to_past",
        entity_type="product",
        entity_id=product.id,
        old_values={"status": old_status, "is_active": old_status == ProductStatus.ACTIVE.value},
        new_values={"status": ProductStatus.PAST.value, "is_active": False, "past_since": now.isoformat()},
        request=request,
    )
    schedule_event(db, "product_status_changed", shop_id=shop_id, entity_id=product.id)
    schedule_event(db, "inventory_changed", shop_id=shop_id, entity_id=product.id)
    db.commit()
    return to_product_response(load_product_full(db, shop_id, product.id))


@router.post("/{product_id}/barcodes", response_model=BarcodeEntryResponse, status_code=status.HTTP_201_CREATED)
def link_barcode_to_product(
    product_id: int,
    payload: BarcodeLinkRequest,
    request: Request,
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> BarcodeEntryResponse:
    """Link an additional barcode (e.g. real manufacturer EAN-13) to a shop product (MANAGER ONLY)."""
    product = load_product_full(db, shop_id, product_id)
    norm = normalize_barcode(payload.barcode)
    if not norm:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Barcode cannot be blank.",
        )
    cands = barcode_lookup_candidates(norm)

    # Reject if already owned by ANY other shop product
    conflict_pb = db.scalar(
        select(ProductBarcode).where(
            ProductBarcode.shop_id == shop_id,
            func.upper(ProductBarcode.barcode).in_(cands),
        )
    )
    if conflict_pb is not None:
        owner = db.get(Product, conflict_pb.product_id)
        if conflict_pb.product_id == product_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Barcode '{norm}' is already linked to this product.",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Barcode '{norm}' already belongs to '{owner.name if owner else 'another product'}'.",
        )

    btype_str, is_int = classify_barcode_enum(norm, payload.barcode_type)
    entry = ProductBarcode(
        product_id=product.id,
        shop_id=shop_id,
        barcode=norm,
        barcode_type=BarcodeType(btype_str),
        is_primary=False,
    )
    db.add(entry)
    db.flush()

    # Also mirror to linked catalog entry if free
    if product.catalog_product_id is not None:
        cat_conflict = db.scalar(
            select(CatalogBarcode).where(
                func.upper(CatalogBarcode.barcode).in_(cands)
            )
        )
        if cat_conflict is None:
            db.add(
                CatalogBarcode(
                    catalog_product_id=product.catalog_product_id,
                    barcode=norm,
                    barcode_type=BarcodeType(btype_str),
                    is_internal=is_int,
                    created_by=manager.id,
                )
            )
            schedule_event(db, "catalog_changed", shop_id=shop_id, entity_id=product.catalog_product_id)

    log_audit(
        db,
        actor_id=manager.id,
        shop_id=shop_id,
        action="product.barcode_link",
        entity_type="product",
        entity_id=product.id,
        new_values={"barcode": norm, "barcode_type": btype_str},
        request=request,
    )
    schedule_event(db, "product_updated", shop_id=shop_id, entity_id=product.id)
    db.commit()
    db.refresh(entry)
    return BarcodeEntryResponse(
        id=entry.id,
        barcode=entry.barcode,
        barcode_type=entry.barcode_type.value,
        is_primary=entry.is_primary,
        is_internal=is_int,
    )


@router.delete("/{product_id}/barcodes/{barcode_id}", status_code=status.HTTP_200_OK)
def unlink_barcode_from_product(
    product_id: int,
    barcode_id: int,
    request: Request,
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Remove an extra barcode from a shop product (MANAGER ONLY; never removes the last barcode)."""
    product = load_product_full(db, shop_id, product_id)
    all_bcs = list(
        db.scalars(
            select(ProductBarcode).where(ProductBarcode.product_id == product.id)
        ).all()
    )
    target = next((b for b in all_bcs if b.id == barcode_id), None)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Barcode entry not found on this product.",
        )
    if len(all_bcs) <= 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot remove the last remaining barcode from a product.",
        )

    removed_code = target.barcode
    was_primary = target.is_primary
    db.delete(target)
    db.flush()

    if was_primary:
        remaining = next((b for b in all_bcs if b.id != barcode_id), None)
        if remaining is not None:
            remaining.is_primary = True
            product.barcode = remaining.barcode

    log_audit(
        db,
        actor_id=manager.id,
        shop_id=shop_id,
        action="product.barcode_unlink",
        entity_type="product",
        entity_id=product.id,
        old_values={"barcode": removed_code},
        request=request,
    )
    schedule_event(db, "product_updated", shop_id=shop_id, entity_id=product.id)
    db.commit()
    return {"detail": f"Removed barcode '{removed_code}' from '{product.name}'."}
