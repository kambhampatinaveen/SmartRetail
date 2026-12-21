from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_current_user
from app.core.audit import log_audit
from app.core.security import create_access_token, hash_password, verify_password
from app.db.session import get_db
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.auth import (
    ChangePasswordRequest,
    CustomerRegisterRequest,
    LoginRequest,
    TokenResponse,
    UserMeResponse,
    UserPublic,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register/customer",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
)
def register_customer(
    payload: CustomerRegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> TokenResponse:
    """Public customer registration. Always assigns role='customer' and shop_id=NULL."""
    existing = db.scalar(select(User).where(func.lower(User.email) == payload.email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = User(
        full_name=payload.full_name,
        email=payload.email,
        phone=payload.phone,
        password_hash=hash_password(payload.password),
        role=UserRole.CUSTOMER,
        shop_id=None,
        must_change_password=False,
        is_active=True,
    )
    db.add(user)
    db.flush()

    log_audit(
        db,
        actor_id=user.id,
        shop_id=None,
        action="auth.register_customer",
        entity_type="user",
        entity_id=user.id,
        new_values={"email": user.email, "role": "customer"},
        request=request,
    )
    db.commit()
    db.refresh(user)

    token = create_access_token(user_id=user.id, role=user.role.value)
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=UserPublic.from_user(user),
    )


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> TokenResponse:
    """Authenticate any role (case-insensitive email) and return JWT + user/shop info."""
    user = (
        db.query(User)
        .options(joinedload(User.shop))
        .filter(func.lower(User.email) == payload.email)
        .first()
    )
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated",
        )

    if user.role in (UserRole.MANAGER, UserRole.EMPLOYEE):
        if user.shop is None or not user.shop.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This store has been deactivated",
            )

    token = create_access_token(user_id=user.id, role=user.role.value)

    log_audit(
        db,
        actor_id=user.id,
        shop_id=user.shop_id,
        action="auth.login",
        entity_type="user",
        entity_id=user.id,
        new_values={"email": user.email, "role": user.role.value},
        request=request,
    )
    db.commit()

    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=UserPublic.from_user(user),
    )


@router.get("/me", response_model=UserMeResponse)
def get_me(current_user: User = Depends(get_current_user)) -> UserMeResponse:
    """Return the currently authenticated user's profile and store summary."""
    return UserMeResponse.from_user(current_user)


@router.post("/change-password", response_model=UserMeResponse)
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserMeResponse:
    """Change the authenticated user's password and clear must_change_password."""
    if not current_user.password_hash:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This account signs in with Google and does not have a password set.",
        )
    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )

    current_user.password_hash = hash_password(payload.new_password)
    current_user.must_change_password = False

    log_audit(
        db,
        actor_id=current_user.id,
        shop_id=current_user.shop_id,
        action="auth.change_password",
        entity_type="user",
        entity_id=current_user.id,
        request=request,
    )
    db.commit()

    refreshed = (
        db.query(User)
        .options(joinedload(User.shop))
        .filter(User.id == current_user.id)
        .one()
    )
    return UserMeResponse.from_user(refreshed)
