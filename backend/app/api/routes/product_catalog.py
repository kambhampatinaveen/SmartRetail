"""Routes for browsing, editing, deleting, and importing the Product Catalog."""

from __future__ import annotations

import math
from typing import Literal, Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_current_shop_id, require_roles
from app.core.audit import log_audit
from app.core.barcode import (
    barcode_lookup_candidates,
    classify_barcode_enum,
    normalize_barcode,
)
from app.db.session import get_db
from app.models.catalog import (
    CatalogBarcode,
    CatalogProduct,
    Category,
    Product,
    ProductBarcode,
)
from app.models.enums import BarcodeType, ProductStatus, UserRole
from app.models.user import User
from app.schemas.product import BarcodeEntryResponse, BarcodeLinkRequest
from app.schemas.product_catalog import (
    CatalogImportPreviewResponse,
    CatalogImportSummaryResponse,
    CatalogProductItem,
    CatalogProductListResponse,
    CatalogProductUpdate,
)
from app.services.barcode_lookup import catalog_entry_to_item
from app.services.catalog_import import preview_import_file, run_catalog_import
from app.services.event_bus import schedule_event

router = APIRouter(prefix="/product-catalog", tags=["product-catalog"])


def _build_shop_match_maps(
    db: Session, shop_id: int
) -> tuple[dict[int, Product], dict[str, Product]]:
    """Map catalog_product_id and normalized barcode -> shop Product for the current shop."""
    shop_products = db.scalars(
        select(Product)
        .options(joinedload(Product.inventory), joinedload(Product.barcodes))
        .where(Product.shop_id == shop_id)
    ).unique().all()
    by_cat_id: dict[int, Product] = {}
    by_barcode: dict[str, Product] = {}
    for sp in shop_products:
        if sp.catalog_product_id is not None:
            by_cat_id[sp.catalog_product_id] = sp
        if sp.barcode:
            for cand in barcode_lookup_candidates(sp.barcode):
                by_barcode.setdefault(cand, sp)
        for pb in sp.barcodes or []:
            for cand in barcode_lookup_candidates(pb.barcode):
                by_barcode.setdefault(cand, sp)
    return by_cat_id, by_barcode


def _match_shop_product(
    entry: CatalogProduct,
    by_cat_id: dict[int, Product],
    by_barcode: dict[str, Product],
) -> Optional[Product]:
    if entry.id in by_cat_id:
        return by_cat_id[entry.id]
    for cand in barcode_lookup_candidates(entry.barcode):
        if cand in by_barcode:
            return by_barcode[cand]
    return None


@router.get("", response_model=CatalogProductListResponse)
def list_catalog_products(
    response: Response,
    search: Optional[str] = Query(default=None, max_length=120),
    category_id: Optional[int] = Query(default=None),
    shop_status: Literal["all", "not_stocked", "in_shop", "past"] = Query(default="all"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> CatalogProductListResponse:
    """Browse the reference Product Catalog with shop-stock status annotations."""
    response.headers["Cache-Control"] = "no-store"

    by_cat_id, by_barcode = _build_shop_match_maps(db, shop_id)

    # Compute overall tab counts across the catalog for this shop
    all_keys = db.execute(
        select(CatalogProduct.id, CatalogProduct.barcode)
    ).all()
    total_in_catalog = len(all_keys)
    in_shop_ids: set[int] = set()
    past_ids: set[int] = set()
    for cid, bc in all_keys:
        sp = by_cat_id.get(cid)
        if sp is None:
            for cand in barcode_lookup_candidates(bc):
                if cand in by_barcode:
                    sp = by_barcode[cand]
                    break
        if sp is not None:
            if sp.status == ProductStatus.ACTIVE and sp.is_active:
                in_shop_ids.add(cid)
            else:
                past_ids.add(cid)
    in_shop_count = len(in_shop_ids)
    past_count = len(past_ids)
    not_stocked_count = max(0, total_in_catalog - in_shop_count - past_count)

    filters = []
    if search and search.strip():
        raw_q = search.strip()
        pattern = f"%{raw_q}%"
        norm_cands = barcode_lookup_candidates(raw_q)
        cb_sub = select(CatalogBarcode.catalog_product_id).where(
            CatalogBarcode.barcode.ilike(pattern)
        )
        clauses = [
            CatalogProduct.name.ilike(pattern),
            func.coalesce(CatalogProduct.brand, "").ilike(pattern),
            CatalogProduct.barcode.ilike(pattern),
            CatalogProduct.id.in_(cb_sub),
        ]
        if norm_cands:
            clauses.append(func.upper(CatalogProduct.barcode).in_(norm_cands))
            cb_exact = select(CatalogBarcode.catalog_product_id).where(
                func.upper(CatalogBarcode.barcode).in_(norm_cands)
            )
            clauses.append(CatalogProduct.id.in_(cb_exact))
        filters.append(or_(*clauses))

    if category_id is not None:
        filters.append(CatalogProduct.suggested_category_id == category_id)

    if shop_status == "in_shop":
        if not in_shop_ids:
            return CatalogProductListResponse(
                items=[],
                total=0,
                total_in_catalog=total_in_catalog,
                in_shop_count=in_shop_count,
                past_count=past_count,
                not_stocked_count=not_stocked_count,
                page=page,
                page_size=page_size,
                total_pages=1,
            )
        filters.append(CatalogProduct.id.in_(in_shop_ids))
    elif shop_status == "past":
        if not past_ids:
            return CatalogProductListResponse(
                items=[],
                total=0,
                total_in_catalog=total_in_catalog,
                in_shop_count=in_shop_count,
                past_count=past_count,
                not_stocked_count=not_stocked_count,
                page=page,
                page_size=page_size,
                total_pages=1,
            )
        filters.append(CatalogProduct.id.in_(past_ids))
    elif shop_status == "not_stocked":
        excluded = in_shop_ids | past_ids
        if excluded:
            filters.append(CatalogProduct.id.notin_(excluded))

    total = int(db.scalar(select(func.count(CatalogProduct.id)).where(*filters)) or 0)
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1

    entries = db.scalars(
        select(CatalogProduct)
        .options(
            joinedload(CatalogProduct.suggested_category),
            joinedload(CatalogProduct.barcodes),
        )
        .where(*filters)
        .order_by(func.lower(CatalogProduct.name).asc(), CatalogProduct.id.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).unique().all()

    items = [
        catalog_entry_to_item(e, _match_shop_product(e, by_cat_id, by_barcode))
        for e in entries
    ]
    return CatalogProductListResponse(
        items=items,
        total=total,
        total_in_catalog=total_in_catalog,
        in_shop_count=in_shop_count,
        past_count=past_count,
        not_stocked_count=not_stocked_count,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/{entry_id}", response_model=CatalogProductItem)
def get_catalog_product(
    entry_id: int,
    response: Response,
    _: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> CatalogProductItem:
    response.headers["Cache-Control"] = "no-store"
    entry = db.scalars(
        select(CatalogProduct)
        .options(
            joinedload(CatalogProduct.suggested_category),
            joinedload(CatalogProduct.barcodes),
        )
        .where(CatalogProduct.id == entry_id)
    ).unique().first()
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Catalog entry not found.",
        )
    by_cat_id, by_barcode = _build_shop_match_maps(db, shop_id)
    return catalog_entry_to_item(entry, _match_shop_product(entry, by_cat_id, by_barcode))


@router.put("/{entry_id}", response_model=CatalogProductItem)
def update_catalog_product(
    entry_id: int,
    payload: CatalogProductUpdate,
    request: Request,
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> CatalogProductItem:
    """Update a reference catalog entry (MANAGER ONLY)."""
    entry = db.scalars(
        select(CatalogProduct)
        .options(
            joinedload(CatalogProduct.suggested_category),
            joinedload(CatalogProduct.barcodes),
        )
        .where(CatalogProduct.id == entry_id)
    ).unique().first()
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Catalog entry not found.",
        )

    updates = payload.model_dump(exclude_unset=True)
    old_values = {
        "barcode": entry.barcode,
        "name": entry.name,
        "brand": entry.brand,
        "size_label": entry.size_label,
        "suggested_category_id": entry.suggested_category_id,
        "is_verified": entry.is_verified,
    }

    if "barcode" in updates and updates["barcode"] is not None:
        norm = normalize_barcode(updates["barcode"])
        conflict = db.scalar(
            select(CatalogProduct).where(
                func.upper(CatalogProduct.barcode).in_(barcode_lookup_candidates(norm)),
                CatalogProduct.id != entry_id,
            )
        )
        if conflict is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Barcode '{norm}' is already in the catalog as '{conflict.name}'.",
            )
        entry.barcode = norm

    if "suggested_category_id" in updates and updates["suggested_category_id"] is not None:
        cat = db.scalar(
            select(Category).where(
                Category.id == updates["suggested_category_id"],
                Category.shop_id == shop_id,
            )
        )
        if cat is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Category not found.",
            )
        entry.suggested_category_id = updates["suggested_category_id"]
    elif "suggested_category_id" in updates:
        entry.suggested_category_id = None

    for field in (
        "name",
        "brand",
        "size_label",
        "category_hint",
        "image_url",
        "description",
        "suggested_price",
        "source_note",
    ):
        if field in updates:
            setattr(entry, field, updates[field])

    if "is_verified" in updates and updates["is_verified"] is not None:
        entry.is_verified = updates["is_verified"]
    else:
        entry.is_verified = True

    log_audit(
        db,
        actor_id=manager.id,
        shop_id=shop_id,
        action="catalog.update",
        entity_type="catalog_product",
        entity_id=entry.id,
        old_values=old_values,
        new_values={
            "barcode": entry.barcode,
            "name": entry.name,
            "brand": entry.brand,
            "size_label": entry.size_label,
            "suggested_category_id": entry.suggested_category_id,
            "is_verified": entry.is_verified,
        },
        request=request,
    )
    schedule_event(db, "catalog_changed", shop_id=shop_id, entity_id=entry.id)
    db.commit()
    db.refresh(entry)

    by_cat_id, by_barcode = _build_shop_match_maps(db, shop_id)
    return catalog_entry_to_item(entry, _match_shop_product(entry, by_cat_id, by_barcode))


@router.delete("/{entry_id}", status_code=status.HTTP_200_OK)
def delete_catalog_product(
    entry_id: int,
    request: Request,
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Delete a catalog entry (MANAGER ONLY). Never deletes shop products (clears FK link)."""
    entry = db.get(CatalogProduct, entry_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Catalog entry not found.",
        )

    log_audit(
        db,
        actor_id=manager.id,
        shop_id=shop_id,
        action="catalog.delete",
        entity_type="catalog_product",
        entity_id=entry.id,
        old_values={"barcode": entry.barcode, "name": entry.name},
        request=request,
    )
    db.delete(entry)
    schedule_event(db, "catalog_changed", shop_id=shop_id, entity_id=entry_id)
    db.commit()
    return {"detail": f"Removed '{entry.name}' from the Product Catalog. Shop products were kept intact."}


@router.post(
    "/{entry_id}/barcodes",
    response_model=BarcodeEntryResponse,
    status_code=status.HTTP_201_CREATED,
)
def link_barcode_to_catalog_entry(
    entry_id: int,
    payload: BarcodeLinkRequest,
    request: Request,
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> BarcodeEntryResponse:
    """Link an additional barcode (e.g. real EAN-13) to a catalog item (MANAGER ONLY).

    If a shop product is already linked to this catalog item, the barcode is
    mirrored into product_barcodes so POS & Add Product both find it immediately.
    """
    entry = db.get(CatalogProduct, entry_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Catalog entry not found.",
        )

    norm = normalize_barcode(payload.barcode)
    if not norm:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Barcode cannot be blank.",
        )
    cands = barcode_lookup_candidates(norm)

    conflict_cb = db.scalar(
        select(CatalogBarcode).where(func.upper(CatalogBarcode.barcode).in_(cands))
    )
    if conflict_cb is not None:
        owner = db.get(CatalogProduct, conflict_cb.catalog_product_id)
        if conflict_cb.catalog_product_id == entry_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Barcode '{norm}' is already linked to this catalog product.",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Barcode '{norm}' already belongs to '{owner.name if owner else 'another catalog item'}'.",
        )

    btype_str, is_int = classify_barcode_enum(norm, payload.barcode_type)
    cb = CatalogBarcode(
        catalog_product_id=entry.id,
        barcode=norm,
        barcode_type=BarcodeType(btype_str),
        is_internal=is_int,
        created_by=manager.id,
    )
    db.add(cb)
    db.flush()

    # Mirror to any linked shop product in this shop (if barcode isn't taken in shop)
    linked_prod = db.scalar(
        select(Product).where(
            Product.shop_id == shop_id,
            Product.catalog_product_id == entry.id,
        )
    )
    if linked_prod is not None:
        pb_conflict = db.scalar(
            select(ProductBarcode).where(
                ProductBarcode.shop_id == shop_id,
                func.upper(ProductBarcode.barcode).in_(cands),
            )
        )
        if pb_conflict is None:
            db.add(
                ProductBarcode(
                    product_id=linked_prod.id,
                    shop_id=shop_id,
                    barcode=norm,
                    barcode_type=BarcodeType(btype_str),
                    is_primary=False,
                )
            )
            schedule_event(db, "product_updated", shop_id=shop_id, entity_id=linked_prod.id)

    log_audit(
        db,
        actor_id=manager.id,
        shop_id=shop_id,
        action="catalog.barcode_link",
        entity_type="catalog_product",
        entity_id=entry.id,
        new_values={"barcode": norm, "barcode_type": btype_str},
        request=request,
    )
    schedule_event(db, "catalog_changed", shop_id=shop_id, entity_id=entry.id)
    db.commit()
    db.refresh(cb)
    return BarcodeEntryResponse(
        id=cb.id,
        barcode=cb.barcode,
        barcode_type=cb.barcode_type.value,
        is_primary=(cb.barcode == entry.barcode),
        is_internal=cb.is_internal,
    )


@router.delete("/{entry_id}/barcodes/{barcode_id}", status_code=status.HTTP_200_OK)
def unlink_barcode_from_catalog_entry(
    entry_id: int,
    barcode_id: int,
    request: Request,
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Remove an extra barcode from a catalog entry (MANAGER ONLY; never removes the last barcode)."""
    entry = db.get(CatalogProduct, entry_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Catalog entry not found.",
        )
    all_bcs = list(
        db.scalars(
            select(CatalogBarcode).where(CatalogBarcode.catalog_product_id == entry.id)
        ).all()
    )
    target = next((b for b in all_bcs if b.id == barcode_id), None)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Barcode entry not found on this catalog item.",
        )
    if len(all_bcs) <= 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot remove the last remaining barcode from a catalog entry.",
        )
    removed_code = target.barcode
    db.delete(target)
    db.flush()
    if entry.barcode == removed_code:
        remaining = next((b for b in all_bcs if b.id != barcode_id), None)
        if remaining is not None:
            entry.barcode = remaining.barcode

    log_audit(
        db,
        actor_id=manager.id,
        shop_id=shop_id,
        action="catalog.barcode_unlink",
        entity_type="catalog_product",
        entity_id=entry.id,
        old_values={"barcode": removed_code},
        request=request,
    )
    schedule_event(db, "catalog_changed", shop_id=shop_id, entity_id=entry.id)
    db.commit()
    return {"detail": f"Removed barcode '{removed_code}' from catalog entry '{entry.name}'."}


@router.post("/import/preview", response_model=CatalogImportPreviewResponse)
async def preview_catalog_import(
    file: UploadFile = File(...),
    _: User = Depends(require_roles(UserRole.MANAGER)),
) -> CatalogImportPreviewResponse:
    """Preview columns & sample rows from a CSV/XLSX dataset (MANAGER ONLY)."""
    content = await file.read()
    return preview_import_file(file.filename or "upload.csv", content)


@router.post("/import", response_model=CatalogImportSummaryResponse)
async def import_catalog_dataset(
    file: UploadFile = File(...),
    mapping: Optional[str] = Form(default=None),
    overwrite_verified: bool = Form(default=False),
    source_note: Optional[str] = Form(default=None),
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> CatalogImportSummaryResponse:
    """Import a CSV/XLSX dataset into catalog_products in batches of 500 (MANAGER ONLY)."""
    content = await file.read()
    return run_catalog_import(
        db,
        shop_id,
        filename=file.filename or "upload.csv",
        content=content,
        mapping_json=mapping,
        overwrite_verified=overwrite_verified,
        source_note=source_note,
        actor_id=manager.id,
    )
