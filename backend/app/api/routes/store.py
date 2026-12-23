"""Single-store public and customer endpoints (/api/store/*).

All routes resolve the single store automatically via get_default_shop() with no
shop slug in the URL.
"""

import math
from decimal import Decimal
from typing import List, Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.api.deps import require_roles
from app.api.routes.cart import (
    _get_or_create_active_cart,
    _serialize_cart,
)
from app.api.routes.catalog import _to_public_images, _to_public_product, compute_sellable
from app.api.routes.orders import (
    cancel_customer_order,
    checkout_order,
    create_online_payment,
    get_customer_order,
    list_customer_orders,
    verify_online_payment,
)
from app.core.bootstrap import get_default_shop
from app.db.session import get_db
from app.models.analytics import AIReport, Festival, ProductFestivalTag
from app.models.catalog import Category, Product
from app.models.ecommerce import Cart, CartItem, StockNotification
from app.models.enums import CartStatus, ProductStatus, UserRole
from app.models.inventory import Inventory
from app.models.user import User
from app.services.analytics_service import get_customer_analytics
from app.services.sales_query import today_in_store_tz
from app.schemas.multi_shop import ShopPublicDetail
from app.schemas.shop import (
    CartItemAddRequest,
    CartItemUpdateRequest,
    CartResponse,
    CreateRazorpayPaymentResponse,
    OrderCancelRequest,
    OrderCheckoutRequest,
    OrderDetailResponse,
    OrderListResponse,
    PublicCategoryResponse,
    PublicProductDetailResponse,
    PublicProductListResponse,
    StockNotifyResponse,
    VerifyRazorpayPaymentRequest,
)

router = APIRouter(prefix="/store", tags=["store"])


@router.get("", response_model=ShopPublicDetail)
def get_store_info(db: Session = Depends(get_db)) -> ShopPublicDetail:
    """Public single-store profile (name, address, phone, opening hours)."""
    shop = get_default_shop(db)
    return ShopPublicDetail.model_validate(shop)


_CAT_CACHE_LOCK = __import__("threading").Lock()
_CAT_CACHE: dict[int, tuple[float, List[PublicCategoryResponse]]] = {}
_CAT_CACHE_TTL = 60.0


@router.get("/categories", response_model=List[PublicCategoryResponse])
def list_store_categories(db: Session = Depends(get_db)) -> List[PublicCategoryResponse]:
    import time as _t

    shop = get_default_shop(db)
    now_mono = _t.monotonic()
    with _CAT_CACHE_LOCK:
        cached = _CAT_CACHE.get(shop.id)
        if cached is not None and (now_mono - cached[0]) < _CAT_CACHE_TTL:
            return cached[1]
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
    result = [
        PublicCategoryResponse(
            id=cat.id,
            name=cat.name,
            slug=cat.slug,
            description=cat.description,
            product_count=int(cnt),
        )
        for cat, cnt in rows
    ]
    with _CAT_CACHE_LOCK:
        _CAT_CACHE[shop.id] = (now_mono, result)
    return result


@router.get("/products", response_model=PublicProductListResponse)
def list_store_products(
    response: Response,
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
    response.headers["Cache-Control"] = "no-store"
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

    total = int(
        db.scalar(
            select(func.count(Product.id))
            .outerjoin(Inventory, Inventory.product_id == Product.id)
            .where(*filters)
        )
        or 0
    )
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
def get_store_product(
    product_id: int,
    response: Response,
    db: Session = Depends(get_db),
) -> PublicProductDetailResponse:
    response.headers["Cache-Control"] = "no-store"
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


@router.get("/products/{product_id}/notify-me", response_model=StockNotifyResponse)
def get_notify_me_status(
    product_id: int,
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> StockNotifyResponse:
    existing = db.scalar(
        select(StockNotification.id).where(
            StockNotification.product_id == product_id,
            StockNotification.customer_id == customer.id,
            StockNotification.notified_at.is_(None),
        )
    )
    requested = existing is not None
    return StockNotifyResponse(
        product_id=product_id,
        notify_requested=requested,
        message="We'll notify you" if requested else "",
    )


@router.post("/products/{product_id}/notify-me", response_model=StockNotifyResponse)
def request_notify_me(
    product_id: int,
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> StockNotifyResponse:
    """Save one active back-in-stock notification request per customer per product."""
    shop = get_default_shop(db)
    product = db.scalar(
        select(Product)
        .options(joinedload(Product.inventory))
        .where(
            Product.id == product_id,
            Product.shop_id == shop.id,
            Product.is_active.is_(True),
            Product.status == ProductStatus.ACTIVE,
        )
    )
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")

    if compute_sellable(product.inventory) > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This product is currently in stock.",
        )

    existing = db.scalar(
        select(StockNotification).where(
            StockNotification.product_id == product.id,
            StockNotification.customer_id == customer.id,
            StockNotification.notified_at.is_(None),
        )
    )
    if existing is None:
        db.add(
            StockNotification(
                shop_id=shop.id,
                product_id=product.id,
                customer_id=customer.id,
                email=customer.email,
            )
        )
        db.commit()

    return StockNotifyResponse(
        product_id=product.id,
        notify_requested=True,
        message="We'll notify you",
    )


# --- Cart (/api/store/cart) ---
@router.get("/cart", response_model=CartResponse)
def get_store_cart(
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> CartResponse:
    shop = get_default_shop(db)
    cart = _get_or_create_active_cart(db, customer.id, shop.id)
    db.commit()
    return _serialize_cart(db, cart)


@router.post("/cart/items", response_model=CartResponse)
def add_store_cart_item(
    payload: CartItemAddRequest,
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> CartResponse:
    shop = get_default_shop(db)
    product = db.scalar(
        select(Product)
        .options(joinedload(Product.inventory))
        .where(
            Product.id == payload.product_id,
            Product.shop_id == shop.id,
            Product.is_active.is_(True),
            Product.status == ProductStatus.ACTIVE,
        )
    )
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")

    sellable = compute_sellable(product.inventory)
    if sellable <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Product unavailable.",
        )
    cart = _get_or_create_active_cart(db, customer.id, shop.id)
    existing = db.scalar(
        select(CartItem).where(CartItem.cart_id == cart.id, CartItem.product_id == product.id)
    )
    next_qty = (existing.quantity + payload.quantity) if existing else payload.quantity
    if next_qty > sellable:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Insufficient stock for '{product.name}'. You can order up to {sellable}.",
        )

    if existing:
        existing.quantity = next_qty
        existing.unit_price = product.price
    else:
        db.add(
            CartItem(
                cart_id=cart.id,
                product_id=product.id,
                quantity=payload.quantity,
                unit_price=product.price,
            )
        )
    db.commit()
    return _serialize_cart(db, cart)


@router.put("/cart/items/{item_id}", response_model=CartResponse)
def update_store_cart_item(
    item_id: int,
    payload: CartItemUpdateRequest,
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> CartResponse:
    item = db.scalar(
        select(CartItem)
        .join(Cart, Cart.id == CartItem.cart_id)
        .options(joinedload(CartItem.product).joinedload(Product.inventory))
        .where(
            CartItem.id == item_id,
            Cart.customer_id == customer.id,
            Cart.status == CartStatus.ACTIVE,
        )
    )
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cart item not found.")

    sellable = compute_sellable(item.product.inventory) if item.product.is_active else 0
    if payload.quantity > sellable:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Insufficient stock for '{item.product.name}'. Only {sellable} available.",
        )

    item.quantity = payload.quantity
    item.unit_price = item.product.price
    cart = db.get(Cart, item.cart_id)
    db.commit()
    return _serialize_cart(db, cart)  # type: ignore[arg-type]


@router.delete("/cart/items/{item_id}", response_model=CartResponse)
def remove_store_cart_item(
    item_id: int,
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> CartResponse:
    item = db.scalar(
        select(CartItem)
        .join(Cart, Cart.id == CartItem.cart_id)
        .where(
            CartItem.id == item_id,
            Cart.customer_id == customer.id,
            Cart.status == CartStatus.ACTIVE,
        )
    )
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cart item not found.")
    cart = db.get(Cart, item.cart_id)
    db.delete(item)
    db.commit()
    return _serialize_cart(db, cart)  # type: ignore[arg-type]


@router.delete("/cart", response_model=CartResponse)
def clear_store_cart(
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> CartResponse:
    shop = get_default_shop(db)
    cart = _get_or_create_active_cart(db, customer.id, shop.id)
    for item in db.scalars(select(CartItem).where(CartItem.cart_id == cart.id)).all():
        db.delete(item)
    db.commit()
    return _serialize_cart(db, cart)


# --- Orders (/api/store/orders) ---
@router.post(
    "/orders/checkout",
    response_model=OrderDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
def store_checkout(
    payload: OrderCheckoutRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> OrderDetailResponse:
    shop = get_default_shop(db)
    payload.shop_slug = shop.slug
    return checkout_order(
        payload=payload,
        request=request,
        background_tasks=background_tasks,
        customer=customer,
        db=db,
    )


@router.get("/orders", response_model=OrderListResponse)
def list_store_orders(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> OrderListResponse:
    return list_customer_orders(page=page, page_size=page_size, customer=customer, db=db)


@router.get("/orders/{order_id}", response_model=OrderDetailResponse)
def get_store_order(
    order_id: int,
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> OrderDetailResponse:
    return get_customer_order(order_id=order_id, customer=customer, db=db)


@router.post("/orders/{order_id}/cancel", response_model=OrderDetailResponse)
def cancel_store_order(
    order_id: int,
    payload: OrderCancelRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> OrderDetailResponse:
    return cancel_customer_order(
        order_id=order_id,
        payload=payload,
        request=request,
        background_tasks=background_tasks,
        customer=customer,
        db=db,
    )


@router.post("/orders/{order_id}/create-payment", response_model=CreateRazorpayPaymentResponse)
def create_store_payment(
    order_id: int,
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> CreateRazorpayPaymentResponse:
    return create_online_payment(order_id=order_id, customer=customer, db=db)


@router.post("/orders/{order_id}/verify-payment", response_model=OrderDetailResponse)
def verify_store_payment(
    order_id: int,
    payload: VerifyRazorpayPaymentRequest,
    background_tasks: BackgroundTasks,
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> OrderDetailResponse:
    return verify_online_payment(
        order_id=order_id,
        payload=payload,
        background_tasks=background_tasks,
        customer=customer,
        db=db,
    )


# --- Customer Portal Insights & Public Discovery Rows ---
@router.get("/me/analytics")
def get_my_customer_analytics(
    response: Response,
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> dict:
    """Strictly private spending & order insights for the logged-in customer."""
    response.headers["Cache-Control"] = "no-store"
    shop = get_default_shop(db)
    return get_customer_analytics(db, shop.id, customer.id)


@router.get("/popular-this-week")
def get_popular_this_week(
    response: Response,
    db: Session = Depends(get_db),
) -> dict:
    """Public row of popular available products (NO sales counts or business numbers)."""
    response.headers["Cache-Control"] = "no-store"
    shop = get_default_shop(db)
    if not shop.show_popular_this_week:
        return {"enabled": False, "items": []}

    latest = db.scalar(
        select(AIReport)
        .where(
            AIReport.shop_id == shop.id,
            AIReport.agent_key == "weekly_sales",
            AIReport.includes_demo.is_(False),
        )
        .order_by(AIReport.created_at.desc(), AIReport.id.desc())
        .limit(1)
    )
    ordered_ids: list[int] = []
    if latest and latest.facts_json:
        for entry in (latest.facts_json.get("top_by_units") or []):
            pid = entry.get("product_id")
            if pid and int(pid) not in ordered_ids:
                ordered_ids.append(int(pid))

    items = []
    if ordered_ids:
        prods = db.scalars(
            select(Product)
            .options(joinedload(Product.category), joinedload(Product.inventory))
            .where(
                Product.id.in_(ordered_ids),
                Product.shop_id == shop.id,
                Product.is_active.is_(True),
                Product.status == ProductStatus.ACTIVE,
                Product.is_demo.is_(False),
            )
        ).all()
        prod_map = {p.id: p for p in prods}
        for pid in ordered_ids:
            p = prod_map.get(pid)
            if p and compute_sellable(p.inventory) > 0:
                items.append(_to_public_product(p).model_dump())

    return {"enabled": True, "items": items[:8]}


@router.get("/festival-picks")
def get_festival_picks(
    response: Response,
    db: Session = Depends(get_db),
) -> dict:
    """Public row shown ONLY while a festival is within its prep window (NO sales counts)."""
    response.headers["Cache-Control"] = "no-store"
    shop = get_default_shop(db)
    if not shop.show_festival_picks:
        return {"enabled": False, "festival_name": None, "items": []}

    today = today_in_store_tz()
    active_fest = db.scalar(
        select(Festival)
        .where(
            Festival.shop_id == shop.id,
            Festival.is_active.is_(True),
            Festival.start_date <= today,
            Festival.festival_date >= today,
        )
        .order_by(Festival.festival_date.asc())
        .limit(1)
    )
    if active_fest is None:
        return {"enabled": True, "festival_name": None, "items": []}

    # Find tagged products or categories for this festival
    tags = db.scalars(
        select(ProductFestivalTag).where(
            ProductFestivalTag.shop_id == shop.id,
            ProductFestivalTag.festival_name.ilike(active_fest.name),
        )
    ).all()
    tagged_pids = {t.product_id for t in tags if t.product_id is not None}
    tagged_cids = {t.category_id for t in tags if t.category_id is not None}

    if not tagged_pids and not tagged_cids:
        return {"enabled": True, "festival_name": active_fest.name, "items": []}

    conds = []
    if tagged_pids:
        conds.append(Product.id.in_(list(tagged_pids)))
    if tagged_cids:
        conds.append(Product.category_id.in_(list(tagged_cids)))

    prods = db.scalars(
        select(Product)
        .options(joinedload(Product.category), joinedload(Product.inventory))
        .where(
            Product.shop_id == shop.id,
            Product.is_active.is_(True),
            Product.status == ProductStatus.ACTIVE,
            Product.is_demo.is_(False),
            or_(*conds),
        )
        .order_by(Product.name.asc())
    ).all()
    items = [_to_public_product(p).model_dump() for p in prods if compute_sellable(p.inventory) > 0]
    return {"enabled": True, "festival_name": active_fest.name, "items": items[:8]}
