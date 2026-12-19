from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_current_shop_id, require_roles
from app.core.audit import log_audit
from app.core.security import hash_password
from app.db.session import get_db
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.auth import (
    CreateEmployeeRequest,
    ResetEmployeePasswordRequest,
    UserMeResponse,
)
from app.schemas.employee import EmployeeStatusRequest, EmployeeUpdateRequest

router = APIRouter(prefix="/employees", tags=["employees"])


def _get_employee_or_404(db: Session, shop_id: int, employee_id: int) -> User:
    employee = db.scalar(
        select(User)
        .options(joinedload(User.shop))
        .where(
            User.id == employee_id,
            User.role == UserRole.EMPLOYEE,
            User.shop_id == shop_id,
        )
    )
    if employee is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Employee not found in your shop.",
        )
    return employee


@router.get("", response_model=List[UserMeResponse])
def list_employees(
    search: Optional[str] = Query(default=None, max_length=100),
    is_active: Optional[bool] = Query(default=None),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> List[UserMeResponse]:
    filters = [User.role == UserRole.EMPLOYEE, User.shop_id == shop_id]
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        filters.append(or_(User.full_name.ilike(pattern), User.email.ilike(pattern)))
    if is_active is not None:
        filters.append(User.is_active == is_active)

    employees = db.scalars(
        select(User)
        .options(joinedload(User.shop))
        .where(*filters)
        .order_by(User.full_name.asc(), User.id.asc())
    ).all()
    return [UserMeResponse.from_user(emp) for emp in employees]


@router.post("", response_model=UserMeResponse, status_code=status.HTTP_201_CREATED)
def create_employee(
    payload: CreateEmployeeRequest,
    request: Request,
    current_manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> UserMeResponse:
    existing = db.scalar(select(User).where(func.lower(User.email) == payload.email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    employee = User(
        full_name=payload.full_name,
        email=payload.email,
        phone=payload.phone,
        password_hash=hash_password(payload.password),
        role=UserRole.EMPLOYEE,
        shop_id=shop_id,
        must_change_password=True,
        is_active=True,
    )
    db.add(employee)
    db.flush()

    log_audit(
        db,
        actor_id=current_manager.id,
        shop_id=shop_id,
        action="employee.create",
        entity_type="user",
        entity_id=employee.id,
        new_values={
            "email": employee.email,
            "name": employee.full_name,
            "role": employee.role.value,
        },
        request=request,
    )
    db.commit()
    return UserMeResponse.from_user(_get_employee_or_404(db, shop_id, employee.id))


@router.put("/{employee_id}", response_model=UserMeResponse)
def update_employee(
    employee_id: int,
    payload: EmployeeUpdateRequest,
    request: Request,
    current_manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> UserMeResponse:
    employee = _get_employee_or_404(db, shop_id, employee_id)
    updates = payload.model_dump(exclude_unset=True)

    old_values = {
        "name": employee.full_name,
        "email": employee.email,
        "phone": employee.phone,
    }

    if "email" in updates and updates["email"] is not None:
        conflict = db.scalar(
            select(User.id).where(
                func.lower(User.email) == updates["email"],
                User.id != employee_id,
            )
        )
        if conflict is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Another account already uses this email.",
            )
        employee.email = updates["email"]

    if "name" in updates and updates["name"] is not None:
        employee.full_name = updates["name"]
    if "phone" in updates:
        employee.phone = updates["phone"].strip() if updates["phone"] else None
    if "password" in updates and updates["password"]:
        employee.password_hash = hash_password(updates["password"])
        employee.must_change_password = True

    log_audit(
        db,
        actor_id=current_manager.id,
        shop_id=shop_id,
        action="employee.update",
        entity_type="user",
        entity_id=employee.id,
        old_values=old_values,
        new_values={
            "name": employee.full_name,
            "email": employee.email,
            "phone": employee.phone,
        },
        request=request,
    )
    db.commit()
    return UserMeResponse.from_user(_get_employee_or_404(db, shop_id, employee.id))


@router.patch("/{employee_id}/status", response_model=UserMeResponse)
def set_employee_status(
    employee_id: int,
    payload: EmployeeStatusRequest,
    request: Request,
    current_manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> UserMeResponse:
    employee = _get_employee_or_404(db, shop_id, employee_id)
    old_active = employee.is_active
    employee.is_active = payload.is_active

    log_audit(
        db,
        actor_id=current_manager.id,
        shop_id=shop_id,
        action="employee.activate" if payload.is_active else "employee.deactivate",
        entity_type="user",
        entity_id=employee.id,
        old_values={"is_active": old_active},
        new_values={"is_active": payload.is_active},
        request=request,
    )
    db.commit()
    return UserMeResponse.from_user(_get_employee_or_404(db, shop_id, employee.id))


@router.post("/{employee_id}/reset-password", response_model=UserMeResponse)
def reset_employee_password(
    employee_id: int,
    payload: ResetEmployeePasswordRequest,
    request: Request,
    current_manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> UserMeResponse:
    """Issue a new temporary password and force change on next login."""
    employee = _get_employee_or_404(db, shop_id, employee_id)
    employee.password_hash = hash_password(payload.temporary_password)
    employee.must_change_password = True

    log_audit(
        db,
        actor_id=current_manager.id,
        shop_id=shop_id,
        action="employee.reset_password",
        entity_type="user",
        entity_id=employee.id,
        request=request,
    )
    db.commit()
    return UserMeResponse.from_user(_get_employee_or_404(db, shop_id, employee.id))
