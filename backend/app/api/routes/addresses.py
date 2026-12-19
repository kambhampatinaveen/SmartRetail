from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.deps import require_roles
from app.db.session import get_db
from app.models.ecommerce import Address
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.shop import (
    AddressCreateRequest,
    AddressResponse,
    AddressUpdateRequest,
)

router = APIRouter(prefix="/addresses", tags=["addresses"])


def _get_own_address(db: Session, user_id: int, address_id: int) -> Address:
    address = db.scalar(
        select(Address).where(Address.id == address_id, Address.user_id == user_id)
    )
    if address is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Address not found.",
        )
    return address


@router.get("", response_model=List[AddressResponse])
def list_addresses(
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> List[AddressResponse]:
    """List the customer's own saved delivery addresses."""
    rows = db.scalars(
        select(Address)
        .where(Address.user_id == customer.id)
        .order_by(Address.is_default.desc(), Address.id.desc())
    ).all()
    return [AddressResponse.model_validate(a) for a in rows]


@router.post("", response_model=AddressResponse, status_code=status.HTTP_201_CREATED)
def create_address(
    payload: AddressCreateRequest,
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> AddressResponse:
    """Create a delivery address for the authenticated customer."""
    if payload.is_default:
        db.execute(
            update(Address)
            .where(Address.user_id == customer.id)
            .values(is_default=False)
        )

    address = Address(user_id=customer.id, **payload.model_dump())
    db.add(address)
    db.commit()
    db.refresh(address)
    return AddressResponse.model_validate(address)


@router.put("/{address_id}", response_model=AddressResponse)
def update_address(
    address_id: int,
    payload: AddressUpdateRequest,
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> AddressResponse:
    """Update one of the customer's saved addresses."""
    address = _get_own_address(db, customer.id, address_id)
    updates = payload.model_dump(exclude_unset=True)

    if updates.get("is_default") is True:
        db.execute(
            update(Address)
            .where(Address.user_id == customer.id, Address.id != address_id)
            .values(is_default=False)
        )

    for key, value in updates.items():
        setattr(address, key, value.strip() if isinstance(value, str) else value)

    db.commit()
    db.refresh(address)
    return AddressResponse.model_validate(address)


@router.delete("/{address_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_address(
    address_id: int,
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> None:
    """Delete one of the customer's saved addresses."""
    address = _get_own_address(db, customer.id, address_id)
    db.delete(address)
    db.commit()
