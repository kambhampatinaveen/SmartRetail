import secrets
from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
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
    ResendInviteResponse,
    ResetEmployeePasswordRequest,
    UserMeResponse,
)
from app.schemas.employee import EmployeeStatusRequest, EmployeeUpdateRequest
from app.services.email_service import bg_send_employee_invite, is_smtp_configured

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
    background_tasks: BackgroundTasks,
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
    created = UserMeResponse.from_user(_get_employee_or_404(db, shop_id, employee.id))

    if is_smtp_configured():
        background_tasks.add_task(
            bg_send_employee_invite,
            shop_id=shop_id,
            employee_id=created.id,
            employee_name=created.name,
            employee_email=created.email,
            temporary_password=payload.password,
            nonce=secrets.token_hex(6),
        )
        created.invite_email_status = "queued"
        created.invite_email_message = f"Invite email is being sent to {created.email}."
    else:
        created.invite_email_status = "not_configured"
        created.invite_email_message = (
            "Employee added, but SMTP email is not configured in backend .env so the invite email was not sent. "
            "Share the temporary password manually."
        )
    return created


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


def _generate_temp_password() -> str:
    letters = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz"
    digits = "23456789"
    return (
        "Sr"
        + "".join(secrets.choice(letters) for _ in range(6))
        + "".join(secrets.choice(digits) for _ in range(4))
    )


@router.post("/{employee_id}/resend-invite", response_model=ResendInviteResponse)
def resend_employee_invite(
    employee_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    current_manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> ResendInviteResponse:
    """Generate a new temporary password, force change on next login, and resend invite email."""
    employee = _get_employee_or_404(db, shop_id, employee_id)
    new_temp_pw = _generate_temp_password()
    employee.password_hash = hash_password(new_temp_pw)
    employee.must_change_password = True

    log_audit(
        db,
        actor_id=current_manager.id,
        shop_id=shop_id,
        action="employee.resend_invite",
        entity_type="user",
        entity_id=employee.id,
        request=request,
    )
    db.commit()

    refreshed = UserMeResponse.from_user(_get_employee_or_404(db, shop_id, employee.id))
    if is_smtp_configured():
        background_tasks.add_task(
            bg_send_employee_invite,
            shop_id=shop_id,
            employee_id=refreshed.id,
            employee_name=refreshed.name,
            employee_email=refreshed.email,
            temporary_password=new_temp_pw,
            nonce=secrets.token_hex(6),
        )
        invite_status = "queued"
        invite_msg = f"New invite email with temporary password is being sent to {refreshed.email}."
    else:
        invite_status = "not_configured"
        invite_msg = (
            "New temporary password created, but SMTP email is not configured in backend .env. "
            "Share the credentials manually."
        )

    return ResendInviteResponse(
        **{
            **refreshed.model_dump(),
            "invite_email_status": invite_status,
            "invite_email_message": invite_msg,
        },
        temporary_password=new_temp_pw,
    )
