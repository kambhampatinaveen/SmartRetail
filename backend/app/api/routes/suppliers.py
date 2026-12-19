from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_shop_id, require_roles
from app.core.audit import log_audit
from app.db.session import get_db
from app.models.enums import UserRole
from app.models.procurement import PurchaseOrder, Supplier
from app.models.user import User
from app.schemas.supplier import SupplierCreate, SupplierResponse, SupplierUpdate

router = APIRouter(prefix="/suppliers", tags=["suppliers"])


@router.get("", response_model=List[SupplierResponse])
def list_suppliers(
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> List[SupplierResponse]:
    suppliers = db.scalars(
        select(Supplier)
        .where(Supplier.shop_id == shop_id)
        .order_by(Supplier.name.asc())
    ).all()
    return [SupplierResponse.model_validate(s) for s in suppliers]


@router.post("", response_model=SupplierResponse, status_code=status.HTTP_201_CREATED)
def create_supplier(
    payload: SupplierCreate,
    request: Request,
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> SupplierResponse:
    existing = db.scalar(
        select(Supplier).where(
            Supplier.shop_id == shop_id,
            func.lower(Supplier.name) == payload.name.lower(),
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A supplier with this name already exists in your shop.",
        )

    supplier = Supplier(shop_id=shop_id, **payload.model_dump())
    db.add(supplier)
    db.flush()

    log_audit(
        db,
        actor_id=manager.id,
        shop_id=shop_id,
        action="supplier.create",
        entity_type="supplier",
        entity_id=supplier.id,
        new_values={
            "name": supplier.name,
            "delivery_time_days": supplier.delivery_time_days,
        },
        request=request,
    )
    db.commit()
    db.refresh(supplier)
    return SupplierResponse.model_validate(supplier)


@router.put("/{supplier_id}", response_model=SupplierResponse)
def update_supplier(
    supplier_id: int,
    payload: SupplierUpdate,
    request: Request,
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> SupplierResponse:
    supplier = db.scalar(
        select(Supplier).where(Supplier.id == supplier_id, Supplier.shop_id == shop_id)
    )
    if supplier is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Supplier not found.",
        )

    updates = payload.model_dump(exclude_unset=True)
    if "name" in updates and updates["name"] is not None:
        conflict = db.scalar(
            select(Supplier.id).where(
                Supplier.shop_id == shop_id,
                func.lower(Supplier.name) == updates["name"].lower(),
                Supplier.id != supplier_id,
            )
        )
        if conflict is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Another supplier with this name already exists.",
            )

    old_values = {
        "name": supplier.name,
        "phone": supplier.phone,
        "email": supplier.email,
        "delivery_time_days": supplier.delivery_time_days,
        "is_active": supplier.is_active,
    }
    for key, value in updates.items():
        setattr(supplier, key, value)

    log_audit(
        db,
        actor_id=manager.id,
        shop_id=shop_id,
        action="supplier.update",
        entity_type="supplier",
        entity_id=supplier.id,
        old_values=old_values,
        new_values={
            "name": supplier.name,
            "phone": supplier.phone,
            "email": supplier.email,
            "delivery_time_days": supplier.delivery_time_days,
            "is_active": supplier.is_active,
        },
        request=request,
    )
    db.commit()
    db.refresh(supplier)
    return SupplierResponse.model_validate(supplier)


@router.delete("/{supplier_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_supplier(
    supplier_id: int,
    request: Request,
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> None:
    supplier = db.scalar(
        select(Supplier).where(Supplier.id == supplier_id, Supplier.shop_id == shop_id)
    )
    if supplier is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Supplier not found.",
        )

    po_count = int(
        db.scalar(
            select(func.count(PurchaseOrder.id)).where(
                PurchaseOrder.supplier_id == supplier_id,
                PurchaseOrder.shop_id == shop_id,
            )
        )
        or 0
    )
    if po_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete supplier referenced by {po_count} purchase order(s).",
        )

    old_values = {"name": supplier.name}
    db.delete(supplier)
    log_audit(
        db,
        actor_id=manager.id,
        shop_id=shop_id,
        action="supplier.delete",
        entity_type="supplier",
        entity_id=supplier_id,
        old_values=old_values,
        request=request,
    )
    db.commit()
