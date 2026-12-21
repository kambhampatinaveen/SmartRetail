import math
from decimal import ROUND_HALF_UP, Decimal
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.core.bootstrap import get_default_shop
from app.db.session import get_db
from app.models.catalog import Category, Product
from app.models.enums import ProductStatus
from app.models.inventory import Inventory
from app.schemas.shop import (
    PublicCategoryResponse,
    PublicProductDetailResponse,
    PublicProductImageResponse,
    PublicProductListResponse,
    PublicProductResponse,
    StockStatus,
)

router = APIRouter(prefix="/catalog", tags=["catalog"])


def _q(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def compute_sellable(inventory: Inventory | None) -> int:
    if inventory is None:
        return 0
    return max(0, inventory.available_quantity - inventory.reserved_quantity)


def effective_reorder_level(product: Product) -> int:
    """Return reorder level: inventory.reorder_point -> product.min_stock -> default 5."""
    inv = product.inventory
    if inv is not None and inv.reorder_point and inv.reorder_point > 0:
        return int(inv.reorder_point)
    if product.min_stock and product.min_stock > 0:
        return int(product.min_stock)
    return 5


def compute_stock_status(product: Product) -> StockStatus:
    sellable = compute_sellable(product.inventory)
    if sellable <= 0:
        return "out_of_stock"
    if sellable <= effective_reorder_level(product):
        return "low_stock"
    return "in_stock"


def _to_public_product(product: Product) -> PublicProductResponse:
    ordered_imgs = sorted((product.images or []), key=lambda x: (x.position, x.id))
    main_url = ordered_imgs[0].image_url if ordered_imgs else product.image_url
    return PublicProductResponse(
        id=product.id,
        name=product.name,
        category_id=product.category_id,
        category_name=product.category.name if product.category else "",
        description=product.description,
        price=_q(product.price),
        unit=product.unit,
        image_url=main_url,
        stock_status=compute_stock_status(product),
    )


def _to_public_images(product: Product) -> List[PublicProductImageResponse]:
    ordered_imgs = sorted((product.images or []), key=lambda x: (x.position, x.id))
    if ordered_imgs:
        return [
            PublicProductImageResponse(id=img.id, image_url=img.image_url, position=img.position)
            for img in ordered_imgs[:3]
        ]
    if product.image_url:
        return [PublicProductImageResponse(id=0, image_url=product.image_url, position=0)]
    return []


@router.get("/categories", response_model=List[PublicCategoryResponse])
def list_public_categories(
    db: Session = Depends(get_db),
) -> List[PublicCategoryResponse]:
    """Public list of active categories with active product counts."""
    shop = get_default_shop(db)
    count_subq = (
        select(Product.category_id, func.count(Product.id).label("cnt"))
        .where(
            Product.shop_id == shop.id,
            Product.is_active.is_(True),
            Product.status == ProductStatus.ACTIVE,
            Product.is_demo.is_(False),
        )
        .group_by(Product.category_id)
        .subquery()
    )
    rows = db.execute(
        select(Category, func.coalesce(count_subq.c.cnt, 0))
        .outerjoin(count_subq, Category.id == count_subq.c.category_id)
        .where(Category.shop_id == shop.id, Category.is_active.is_(True))
        .order_by(Category.name.asc())
    ).all()
    return [
        PublicCategoryResponse(
            id=cat.id,
            name=cat.name,
            slug=cat.slug,
            description=cat.description,
            product_count=int(cnt),
        )
        for cat, cnt in rows
    ]


@router.get("/products", response_model=PublicProductListResponse)
def list_public_products(
    search: Optional[str] = Query(default=None, max_length=100),
    category_id: Optional[int] = Query(default=None),
    min_price: Optional[Decimal] = Query(default=None, ge=Decimal("0")),
    max_price: Optional[Decimal] = Query(default=None, ge=Decimal("0")),
    in_stock_only: bool = Query(default=False),
    sort: Literal["popular", "price_asc", "price_desc", "newest"] = Query(default="popular"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=12, ge=1, le=60),
    db: Session = Depends(get_db),
) -> PublicProductListResponse:
    """Public product listing with search, category, price range, sort, and pagination."""
    shop = get_default_shop(db)
    sellable_expr = (
        func.coalesce(Inventory.available_quantity, 0)
        - func.coalesce(Inventory.reserved_quantity, 0)
    )
    filters = [
        Product.shop_id == shop.id,
        Product.is_active.is_(True),
        Product.status == ProductStatus.ACTIVE,
        Product.is_demo.is_(False),
    ]
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        filters.append(or_(Product.name.ilike(pattern), Product.description.ilike(pattern)))
    if category_id is not None:
        filters.append(Product.category_id == category_id)
    if min_price is not None:
        filters.append(Product.price >= min_price)
    if max_price is not None:
        filters.append(Product.price <= max_price)
    if in_stock_only:
        filters.append(sellable_expr > 0)

    count_query = (
        select(func.count(Product.id))
        .outerjoin(Inventory, Inventory.product_id == Product.id)
        .where(*filters)
    )
    total = int(db.scalar(count_query) or 0)
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1

    if sort == "price_asc":
        order_clause = (Product.price.asc(), Product.id.asc())
    elif sort == "price_desc":
        order_clause = (Product.price.desc(), Product.id.asc())
    elif sort == "newest":
        order_clause = (Product.created_at.desc(), Product.id.desc())
    else:
        order_clause = ((sellable_expr > 0).desc(), Product.name.asc())

    products = db.scalars(
        select(Product)
        .outerjoin(Inventory, Inventory.product_id == Product.id)
        .options(joinedload(Product.category), joinedload(Product.inventory), joinedload(Product.images))
        .where(*filters)
        .order_by(*order_clause)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).unique().all()

    return PublicProductListResponse(
        items=[_to_public_product(p) for p in products],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/products/{product_id}", response_model=PublicProductDetailResponse)
def get_public_product(
    product_id: int,
    db: Session = Depends(get_db),
) -> PublicProductDetailResponse:
    """Public product detail view with related products from the same category."""
    shop = get_default_shop(db)
    product = db.scalar(
        select(Product)
        .options(joinedload(Product.category), joinedload(Product.inventory), joinedload(Product.images))
        .where(
            Product.id == product_id,
            Product.shop_id == shop.id,
            Product.is_active.is_(True),
            Product.status == ProductStatus.ACTIVE,
            Product.is_demo.is_(False),
        )
    )
    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found.",
        )

    related = db.scalars(
        select(Product)
        .options(joinedload(Product.category), joinedload(Product.inventory), joinedload(Product.images))
        .where(
            Product.shop_id == shop.id,
            Product.category_id == product.category_id,
            Product.id != product.id,
            Product.is_active.is_(True),
            Product.status == ProductStatus.ACTIVE,
            Product.is_demo.is_(False),
        )
        .order_by(Product.name.asc())
        .limit(4)
    ).unique().all()

    base = _to_public_product(product)
    return PublicProductDetailResponse(
        **base.model_dump(),
        images=_to_public_images(product),
        related_products=[_to_public_product(r) for r in related],
    )
