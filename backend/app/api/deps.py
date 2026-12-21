from collections.abc import Callable

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session, joinedload

from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.enums import UserRole
from app.models.shop import Shop
from app.models.user import User

bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized(detail: str = "Could not validate credentials") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


_PW_CHANGE_ALLOWED_PATHS = {
    "/api/auth/me",
    "/api/auth/change-password",
    "/api/auth/logout",
}


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Validate the Bearer JWT and return the active User record (with shop)."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized("Authentication required")

    try:
        payload = decode_access_token(credentials.credentials)
    except jwt.ExpiredSignatureError:
        raise _unauthorized("Token has expired")
    except jwt.PyJWTError:
        raise _unauthorized("Invalid authentication token")

    sub = payload.get("sub")
    if sub is None:
        raise _unauthorized("Invalid authentication token")

    try:
        user_id = int(sub)
    except (TypeError, ValueError):
        raise _unauthorized("Invalid authentication token")

    user = (
        db.query(User)
        .options(joinedload(User.shop))
        .filter(User.id == user_id)
        .first()
    )
    if user is None:
        raise _unauthorized("User no longer exists")

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated",
        )

    # Block staff whose shop has been deactivated.
    if user.role in (UserRole.MANAGER, UserRole.EMPLOYEE):
        if user.shop_id is None or user.shop is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account is not assigned to an active shop",
            )
        if not user.shop.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This shop has been deactivated",
            )

    # Force employees/users with temporary passwords to change them before using any other API.
    if user.must_change_password and request.url.path.rstrip("/") not in _PW_CHANGE_ALLOWED_PATHS:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You must change your temporary password before using this feature.",
        )

    return user


def require_roles(*allowed_roles: str | UserRole) -> Callable[[User], User]:
    """Build a FastAPI dependency restricting access to the given roles."""
    normalized = {
        role.value if isinstance(role, UserRole) else role.lower()
        for role in allowed_roles
    }

    def _role_checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role.value not in normalized:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to access this resource",
            )
        return current_user

    return _role_checker


def get_current_shop_id(current_user: User = Depends(get_current_user)) -> int:
    """Return the authenticated staff member's shop_id, enforcing tenant isolation."""
    if current_user.role not in (UserRole.MANAGER, UserRole.EMPLOYEE):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Shop context is available only for staff accounts.",
        )
    if current_user.shop_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No shop assigned to this account.",
        )
    shop = current_user.shop or None
    if shop is not None and not shop.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Shop is deactivated.",
        )
    return current_user.shop_id


def get_current_shop(
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> Shop:
    """Return the authenticated staff member's active Shop record."""
    shop = db.get(Shop, shop_id)
    if shop is None or not shop.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Shop is not active.",
        )
    return shop
