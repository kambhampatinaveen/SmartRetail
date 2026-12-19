from fastapi import APIRouter, Depends, File, Request, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import get_current_shop, get_current_shop_id, require_roles
from app.core.audit import log_audit
from app.core.storage import get_storage
from app.db.session import get_db
from app.models.enums import UserRole
from app.models.shop import Shop
from app.models.user import User
from app.schemas.multi_shop import ShopProfileResponse, ShopProfileUpdateRequest
from app.schemas.product import ImageUploadResponse

shop_profile_router = APIRouter(prefix="/shop", tags=["shop-profile"])


@shop_profile_router.get("", response_model=ShopProfileResponse)
def get_my_shop(
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop: Shop = Depends(get_current_shop),
) -> ShopProfileResponse:
    """Return the single store's editable profile (manager only)."""
    return ShopProfileResponse.model_validate(shop)


@shop_profile_router.put("", response_model=ShopProfileResponse)
def update_my_shop(
    payload: ShopProfileUpdateRequest,
    request: Request,
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop: Shop = Depends(get_current_shop),
    db: Session = Depends(get_db),
) -> ShopProfileResponse:
    """Update the store's name, phone, address, hours, description, and logo."""
    updates = payload.model_dump(exclude_unset=True)
    old_name = shop.name
    for key, value in updates.items():
        setattr(shop, key, value.strip() if isinstance(value, str) else value)

    log_audit(
        db,
        actor_id=manager.id,
        shop_id=shop.id,
        action="shop.update",
        entity_type="shop",
        entity_id=shop.id,
        old_values={"name": old_name},
        new_values={"name": shop.name},
        request=request,
    )
    db.commit()
    db.refresh(shop)
    return ShopProfileResponse.model_validate(shop)


@shop_profile_router.post("/logo", response_model=ImageUploadResponse)
async def upload_shop_logo(
    file: UploadFile = File(...),
    _: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
) -> ImageUploadResponse:
    """Upload the store's logo image."""
    storage = get_storage()
    logo_url = await storage.save_image(file, folder=f"shops/{shop_id}")
    return ImageUploadResponse(image_url=logo_url)
