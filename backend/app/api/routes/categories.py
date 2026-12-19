import re
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_shop_id, require_roles
from app.core.audit import log_audit
from app.db.session import get_db
from app.models.catalog import Category, Product
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.category import CategoryCreate, CategoryResponse, CategoryUpdate

router = APIRouter(prefix="/categories", tags=["categories"])


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return slug or "category"


def _unique_slug(
    db: Session, shop_id: int, name: str, exclude_id: int | None = None
) -> str:
    base = _slugify(name)
    slug = base
    suffix = 2
    while True:
        query = select(Category.id).where(
            Category.shop_id == shop_id,
            Category.slug == slug,
        )
        if exclude_id is not None:
            query = query.where(Category.id != exclude_id)
        if db.scalar(query) is None:
            return slug
        slug = f"{base}-{suffix}"
        suffix += 1


def _to_response(category: Category, product_count: int) -> CategoryResponse:
    return CategoryResponse(
        id=category.id,
        name=category.name,
        slug=category.slug,
        description=category.description,
        parent_id=category.parent_id,
        is_active=category.is_active,
        product_count=product_count,
        created_at=category.created_at,
        updated_at=category.updated_at,
    )


@router.get("", response_model=List[CategoryResponse])
def list_categories(
    _: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> List[CategoryResponse]:
    count_subq = (
        select(Product.category_id, func.count(Product.id).label("cnt"))
        .where(Product.shop_id == shop_id)
        .group_by(Product.category_id)
        .subquery()
    )
    rows = db.execute(
        select(Category, func.coalesce(count_subq.c.cnt, 0))
        .outerjoin(count_subq, Category.id == count_subq.c.category_id)
        .where(Category.shop_id == shop_id)
        .order_by(Category.name.asc())
    ).all()
    return [_to_response(cat, int(cnt)) for cat, cnt in rows]


@router.post("", response_model=CategoryResponse, status_code=status.HTTP_201_CREATED)
def create_category(
    payload: CategoryCreate,
    request: Request,
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> CategoryResponse:
    existing = db.scalar(
        select(Category).where(
            Category.shop_id == shop_id,
            func.lower(Category.name) == payload.name.lower(),
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A category with this name already exists in your shop.",
        )

    if payload.parent_id is not None:
        parent = db.scalar(
            select(Category).where(
                Category.id == payload.parent_id,
                Category.shop_id == shop_id,
            )
        )
        if parent is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Parent category not found.",
            )

    category = Category(
        shop_id=shop_id,
        name=payload.name,
        slug=_unique_slug(db, shop_id, payload.name),
        description=payload.description,
        parent_id=payload.parent_id,
        is_active=payload.is_active,
    )
    db.add(category)
    db.flush()

    log_audit(
        db,
        actor_id=manager.id,
        shop_id=shop_id,
        action="category.create",
        entity_type="category",
        entity_id=category.id,
        new_values={"name": category.name, "slug": category.slug},
        request=request,
    )
    db.commit()
    db.refresh(category)
    return _to_response(category, 0)


@router.put("/{category_id}", response_model=CategoryResponse)
def update_category(
    category_id: int,
    payload: CategoryUpdate,
    request: Request,
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> CategoryResponse:
    category = db.scalar(
        select(Category).where(Category.id == category_id, Category.shop_id == shop_id)
    )
    if category is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Category not found.",
        )

    old_values = {
        "name": category.name,
        "description": category.description,
        "is_active": category.is_active,
    }
    updates = payload.model_dump(exclude_unset=True)

    if "name" in updates and updates["name"] is not None:
        conflict = db.scalar(
            select(Category).where(
                Category.shop_id == shop_id,
                func.lower(Category.name) == updates["name"].lower(),
                Category.id != category_id,
            )
        )
        if conflict is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Another category with this name already exists.",
            )
        category.name = updates["name"]
        category.slug = _unique_slug(db, shop_id, updates["name"], exclude_id=category_id)

    if "parent_id" in updates:
        parent_id = updates["parent_id"]
        if parent_id == category_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A category cannot be its own parent.",
            )
        if parent_id is not None:
            parent = db.scalar(
                select(Category).where(
                    Category.id == parent_id,
                    Category.shop_id == shop_id,
                )
            )
            if parent is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Parent category not found.",
                )
        category.parent_id = parent_id

    if "description" in updates:
        category.description = updates["description"]
    if "is_active" in updates and updates["is_active"] is not None:
        category.is_active = updates["is_active"]

    log_audit(
        db,
        actor_id=manager.id,
        shop_id=shop_id,
        action="category.update",
        entity_type="category",
        entity_id=category.id,
        old_values=old_values,
        new_values={
            "name": category.name,
            "description": category.description,
            "is_active": category.is_active,
        },
        request=request,
    )
    db.commit()
    db.refresh(category)

    product_count = int(
        db.scalar(
            select(func.count(Product.id)).where(
                Product.category_id == category_id,
                Product.shop_id == shop_id,
            )
        )
        or 0
    )
    return _to_response(category, product_count)


@router.delete("/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_category(
    category_id: int,
    request: Request,
    manager: User = Depends(require_roles(UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> None:
    category = db.scalar(
        select(Category).where(Category.id == category_id, Category.shop_id == shop_id)
    )
    if category is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Category not found.",
        )

    product_count = int(
        db.scalar(
            select(func.count(Product.id)).where(
                Product.category_id == category_id,
                Product.shop_id == shop_id,
            )
        )
        or 0
    )
    if product_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete category with {product_count} product(s). Reassign or deactivate them first.",
        )

    old_values = {"name": category.name, "slug": category.slug}
    db.delete(category)
    log_audit(
        db,
        actor_id=manager.id,
        shop_id=shop_id,
        action="category.delete",
        entity_type="category",
        entity_id=category_id,
        old_values=old_values,
        request=request,
    )
    db.commit()
