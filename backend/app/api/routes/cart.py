from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.api.deps import require_roles
from app.api.routes.catalog import compute_sellable, compute_stock_status
from app.core.bootstrap import get_default_shop
from app.core.config import settings
from app.db.session import get_db
from app.models.catalog import Product
from app.models.ecommerce import Cart, CartItem
from app.models.enums import CartStatus, ProductStatus, UserRole
from app.models.shop import Shop
from app.models.user import User
from app.schemas.shop import (
    CartItemAddRequest,
    CartItemResponse,
    CartItemUpdateRequest,
    CartResponse,
)

router = APIRouter(prefix="/cart", tags=["cart"])


def _q(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def compute_delivery_fee(subtotal: Decimal, fulfillment_type: str = "delivery") -> Decimal:
    if fulfillment_type == "pickup" or subtotal <= Decimal("0.00"):
        return Decimal("0.00")
    if subtotal >= settings.FREE_DELIVERY_THRESHOLD:
        return Decimal("0.00")
    return _q(settings.DELIVERY_FEE)


def _resolve_shop(db: Session, shop_slug: Optional[str] = None) -> Shop:
    # Single-store mode: always resolve the default store.
    _ = shop_slug
    return get_default_shop(db)


def _get_or_create_active_cart(db: Session, customer_id: int, shop_id: int) -> Cart:
    cart = db.scalar(
        select(Cart).where(
            Cart.customer_id == customer_id,
            Cart.shop_id == shop_id,
            Cart.status == CartStatus.ACTIVE,
        )
    )
    if cart is None:
        cart = Cart(customer_id=customer_id, shop_id=shop_id, status=CartStatus.ACTIVE)
        db.add(cart)
        db.flush()
    return cart


def _serialize_cart(db: Session, cart: Cart) -> CartResponse:
    items = db.scalars(
        select(CartItem)
        .options(
            joinedload(CartItem.product).joinedload(Product.category),
            joinedload(CartItem.product).joinedload(Product.inventory),
        )
        .where(CartItem.cart_id == cart.id)
        .order_by(CartItem.id.asc())
    ).all()

    subtotal = Decimal("0.00")
    item_count = 0
    response_items: list[CartItemResponse] = []

    for ci in items:
        product = ci.product
        current_price = _q(product.price)
        saved_price = _q(ci.unit_price)
        sellable = compute_sellable(product.inventory) if product.is_active else 0
        line_total = _q(current_price * ci.quantity)
        subtotal += line_total
        item_count += ci.quantity

        response_items.append(
            CartItemResponse(
                id=ci.id,
                product_id=product.id,
                product_name=product.name,
                category_name=product.category.name if product.category else "",
                unit=product.unit,
                image_url=product.image_url,
                unit_price=current_price,
                quantity=ci.quantity,
                line_total=line_total,
                stock_status=compute_stock_status(product) if product.is_active else "out_of_stock",
                max_orderable=sellable,
                exceeds_stock=ci.quantity > sellable,
                price_changed=current_price != saved_price,
            )
        )

    subtotal = _q(subtotal)
    delivery_fee = compute_delivery_fee(subtotal, "delivery")
    return CartResponse(
        items=response_items,
        item_count=item_count,
        subtotal=subtotal,
        delivery_fee=delivery_fee,
        free_delivery_threshold=_q(settings.FREE_DELIVERY_THRESHOLD),
        total_amount=_q(subtotal + delivery_fee),
    )


@router.get("", response_model=CartResponse)
def get_cart(
    shop_slug: Optional[str] = Query(default=None),
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> CartResponse:
    shop = _resolve_shop(db, shop_slug)
    cart = _get_or_create_active_cart(db, customer.id, shop.id)
    db.commit()
    return _serialize_cart(db, cart)


@router.post("/items", response_model=CartResponse)
def add_to_cart(
    payload: CartItemAddRequest,
    shop_slug: Optional[str] = Query(default=None),
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> CartResponse:
    if shop_slug:
        shop = _resolve_shop(db, shop_slug)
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
    else:
        product = db.scalar(
            select(Product)
            .options(joinedload(Product.inventory))
            .where(
                Product.id == payload.product_id,
                Product.is_active.is_(True),
                Product.status == ProductStatus.ACTIVE,
            )
        )
    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found in this shop.",
        )

    sellable = compute_sellable(product.inventory)
    if sellable <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Product unavailable.",
        )
    cart = _get_or_create_active_cart(db, customer.id, product.shop_id)
    existing = db.scalar(
        select(CartItem).where(
            CartItem.cart_id == cart.id,
            CartItem.product_id == product.id,
        )
    )
    next_qty = (existing.quantity + payload.quantity) if existing else payload.quantity
    if next_qty > sellable:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Insufficient stock for '{product.name}'. "
                f"You can order up to {sellable}."
            ),
        )

    if existing:
        existing.quantity = next_qty
        existing.unit_price = _q(product.price)
    else:
        db.add(
            CartItem(
                cart_id=cart.id,
                product_id=product.id,
                quantity=payload.quantity,
                unit_price=_q(product.price),
            )
        )

    db.commit()
    return _serialize_cart(db, cart)


@router.put("/items/{item_id}", response_model=CartResponse)
def update_cart_item(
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
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Cart item not found.",
        )

    sellable = compute_sellable(item.product.inventory) if item.product.is_active else 0
    if payload.quantity > sellable:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Insufficient stock for '{item.product.name}'. "
                f"Only {sellable} available."
            ),
        )

    item.quantity = payload.quantity
    item.unit_price = _q(item.product.price)
    cart = db.get(Cart, item.cart_id)
    db.commit()
    return _serialize_cart(db, cart)  # type: ignore[arg-type]


@router.delete("/items/{item_id}", response_model=CartResponse)
def remove_cart_item(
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
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Cart item not found.",
        )
    cart = db.get(Cart, item.cart_id)
    db.delete(item)
    db.commit()
    return _serialize_cart(db, cart)  # type: ignore[arg-type]


@router.delete("", response_model=CartResponse)
def clear_cart(
    shop_slug: Optional[str] = Query(default=None),
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> CartResponse:
    shop = _resolve_shop(db, shop_slug)
    cart = _get_or_create_active_cart(db, customer.id, shop.id)
    items = db.scalars(select(CartItem).where(CartItem.cart_id == cart.id)).all()
    for item in items:
        db.delete(item)
    db.commit()
    return _serialize_cart(db, cart)
