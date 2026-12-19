import hashlib
import hmac
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.bootstrap import get_default_shop
from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.main import app
from app.models.analytics import AuditLog
from app.models.catalog import Category, Product
from app.models.ecommerce import (
    Address,
    Cart,
    CartItem,
    Order,
    OrderItem,
    OrderStatusHistory,
    Payment,
)
from app.models.enums import OrderStatus, PaymentStatus, UserRole
from app.models.inventory import Inventory, StockMovement
from app.models.sales import Sale, SaleItem
from app.models.shop import Shop
from app.models.user import User


def _default_shop(db: Session) -> Shop:
    return get_default_shop(db)


def _user_with_header(db: Session, email: str, role: UserRole) -> tuple[User, dict[str, str]]:
    shop_id = _default_shop(db).id if role in (UserRole.MANAGER, UserRole.EMPLOYEE) else None
    user = User(
        full_name=f"P5 {role.value.title()}",
        email=email,
        password_hash=hash_password("Phase5Pass123!"),
        role=role,
        shop_id=shop_id,
        is_active=True,
    )
    db.add(user)
    db.flush()
    token = create_access_token(user_id=user.id, role=user.role.value)
    return user, {"Authorization": f"Bearer {token}"}


def _make_product(db: Session, cat: Category, name: str, barcode: str, price: Decimal, stock: int, min_stock: int = 5) -> Product:
    prod = Product(
        shop_id=cat.shop_id,
        name=name,
        barcode=barcode,
        category_id=cat.id,
        price=price,
        purchase_price=(price - Decimal("5.00")).max(Decimal("1.00")),
        unit="unit",
        min_stock=min_stock,
        is_active=True,
    )
    db.add(prod)
    db.flush()
    db.add(Inventory(shop_id=cat.shop_id, product_id=prod.id, available_quantity=stock, reserved_quantity=0, reorder_point=min_stock))
    db.flush()
    return prod


def _sign_payment(order_id: str, payment_id: str, secret: str) -> str:
    msg = f"{order_id}|{payment_id}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def test_public_catalog_without_login_hides_exact_stock(
    client: TestClient, db_session: Session
) -> None:
    cat = Category(shop_id=_default_shop(db_session).id, name="P5 Pub Cat", slug="p5-pub-cat", is_active=True)
    db_session.add(cat)
    db_session.flush()
    active_p = _make_product(db_session, cat, "Public Milk", "P5-PUB-1", Decimal("30.00"), 100, min_stock=20)
    inactive_p = _make_product(db_session, cat, "Hidden Item", "P5-PUB-2", Decimal("20.00"), 50)
    inactive_p.is_active = False
    db_session.flush()

    resp = client.get("/api/catalog/products?search=Public")
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert any(p["id"] == active_p.id for p in items)
    sample = next(p for p in items if p["id"] == active_p.id)
    assert sample["stock_status"] == "in_stock"
    assert "available_quantity" not in sample
    assert "reserved_quantity" not in sample

    hidden = client.get(f"/api/catalog/products/{inactive_p.id}")
    assert hidden.status_code == 404


def test_cart_stock_validation(client: TestClient, db_session: Session) -> None:
    _, headers = _user_with_header(db_session, "p5.cart@example.com", UserRole.CUSTOMER)
    cat = Category(shop_id=_default_shop(db_session).id, name="P5 Cart Cat", slug="p5-cart-cat", is_active=True)
    db_session.add(cat)
    db_session.flush()
    prod = _make_product(db_session, cat, "Scarce Jam", "P5-CART-1", Decimal("90.00"), 2)

    ok = client.post("/api/cart/items", json={"product_id": prod.id, "quantity": 2}, headers=headers)
    assert ok.status_code == 200
    assert ok.json()["item_count"] == 2

    too_many = client.post("/api/cart/items", json={"product_id": prod.id, "quantity": 1}, headers=headers)
    assert too_many.status_code == 400


def test_shared_inventory_pos_and_online(client: TestClient, db_session: Session) -> None:
    """Example: Milk 100 -> POS sells 10 -> online buys 15 & verifies -> 75 remaining."""
    _, emp_h = _user_with_header(db_session, "p5.shared.emp@example.com", UserRole.EMPLOYEE)
    _, cust_h = _user_with_header(db_session, "p5.shared.cust@example.com", UserRole.CUSTOMER)

    cat = Category(shop_id=_default_shop(db_session).id, name="P5 Shared Cat", slug="p5-shared-cat", is_active=True)
    db_session.add(cat)
    db_session.flush()
    milk = _make_product(db_session, cat, "Shared Milk", "P5-MILK-100", Decimal("30.00"), 100, min_stock=10)

    # 1. POS sells 10 -> physical 90, reserved 0
    pos_resp = client.post(
        "/api/pos/checkout",
        json={"items": [{"product_id": milk.id, "quantity": 10}], "payment_method": "upi"},
        headers=emp_h,
    )
    assert pos_resp.status_code == 200

    # 2. Customer adds 15 and checks out online (pickup, COD) -> physical 90, reserved 15
    assert client.post("/api/cart/items", json={"product_id": milk.id, "quantity": 15}, headers=cust_h).status_code == 200
    order_resp = client.post(
        "/api/orders/checkout",
        json={"fulfillment_type": "pickup", "payment_method": "cod"},
        headers=cust_h,
    )
    assert order_resp.status_code == 201
    order_id = order_resp.json()["id"]

    # POS immediately sees only 75 sellable!
    pos_lookup = client.get(f"/api/pos/products/barcode/{milk.barcode}", headers=emp_h)
    assert pos_lookup.json()["available_quantity"] == 75

    # Staff completes COD order: packed -> ready_for_pickup -> completed
    assert client.patch(f"/api/staff/orders/{order_id}/status", json={"status": "packed"}, headers=emp_h).status_code == 200
    assert client.patch(f"/api/staff/orders/{order_id}/status", json={"status": "ready_for_pickup"}, headers=emp_h).status_code == 200
    assert client.patch(f"/api/staff/orders/{order_id}/status", json={"status": "completed"}, headers=emp_h).status_code == 200

    db_session.expire_all()
    inv = db_session.scalar(select(Inventory).where(Inventory.product_id == milk.id))
    assert inv is not None
    assert inv.available_quantity == 75
    assert inv.reserved_quantity == 0


def test_razorpay_verify_valid_and_invalid_signature(
    client: TestClient, db_session: Session, monkeypatch
) -> None:
    monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", "test_rzp_secret_123")
    _, cust_h = _user_with_header(db_session, "p5.rzp@example.com", UserRole.CUSTOMER)

    cat = Category(shop_id=_default_shop(db_session).id, name="P5 RZP Cat", slug="p5-rzp-cat", is_active=True)
    db_session.add(cat)
    db_session.flush()
    prod = _make_product(db_session, cat, "Online Coffee", "P5-RZP-1", Decimal("200.00"), 10)

    client.post("/api/cart/items", json={"product_id": prod.id, "quantity": 2}, headers=cust_h)
    order_data = client.post(
        "/api/orders/checkout",
        json={"fulfillment_type": "pickup", "payment_method": "online"},
        headers=cust_h,
    ).json()
    order_id = order_data["id"]

    # Attach simulated test razorpay_order_id
    order_row = db_session.get(Order, order_id)
    assert order_row is not None
    order_row.razorpay_order_id = "order_TestABC123"
    db_session.flush()

    # Invalid signature rejected
    bad = client.post(
        f"/api/orders/{order_id}/verify-payment",
        json={
            "razorpay_order_id": "order_TestABC123",
            "razorpay_payment_id": "pay_Test999",
            "razorpay_signature": "invalid_signature_value",
        },
        headers=cust_h,
    )
    assert bad.status_code == 400

    # Valid signature confirms & deducts reservation
    valid_sig = _sign_payment("order_TestABC123", "pay_Test999", "test_rzp_secret_123")
    good = client.post(
        f"/api/orders/{order_id}/verify-payment",
        json={
            "razorpay_order_id": "order_TestABC123",
            "razorpay_payment_id": "pay_Test999",
            "razorpay_signature": valid_sig,
        },
        headers=cust_h,
    )
    assert good.status_code == 200
    assert good.json()["status"] == OrderStatus.CONFIRMED.value
    assert good.json()["payment_status"] == PaymentStatus.COMPLETED.value

    db_session.expire_all()
    inv = db_session.scalar(select(Inventory).where(Inventory.product_id == prod.id))
    assert inv is not None and inv.available_quantity == 8 and inv.reserved_quantity == 0


def test_expired_payment_cleanup_and_cancel_release_stock(
    client: TestClient, db_session: Session
) -> None:
    _, mgr_h = _user_with_header(db_session, "p5.exp.mgr@example.com", UserRole.MANAGER)
    _, cust_h = _user_with_header(db_session, "p5.exp.cust@example.com", UserRole.CUSTOMER)
    cat = Category(shop_id=_default_shop(db_session).id, name="P5 Exp Cat", slug="p5-exp-cat", is_active=True)
    db_session.add(cat)
    db_session.flush()
    prod = _make_product(db_session, cat, "Timeout Oil", "P5-EXP-1", Decimal("150.00"), 5)

    # Order 1: expired unpaid online order
    client.post("/api/cart/items", json={"product_id": prod.id, "quantity": 2}, headers=cust_h)
    o1 = client.post(
        "/api/orders/checkout",
        json={"fulfillment_type": "pickup", "payment_method": "online"},
        headers=cust_h,
    ).json()
    o1_row = db_session.get(Order, o1["id"])
    assert o1_row is not None
    o1_row.payment_expires_at = datetime.now(timezone.utc) - timedelta(minutes=2)
    db_session.flush()

    cleanup = client.post("/api/orders/cleanup-expired", headers=mgr_h)
    assert cleanup.status_code == 200
    assert o1["order_number"] in cleanup.json()["cancelled_order_numbers"]

    db_session.expire_all()
    inv = db_session.scalar(select(Inventory).where(Inventory.product_id == prod.id))
    assert inv is not None and inv.reserved_quantity == 0 and inv.available_quantity == 5

    # Order 2: customer cancels COD order before packing -> reserved stock released
    client.post("/api/cart/items", json={"product_id": prod.id, "quantity": 3}, headers=cust_h)
    o2 = client.post(
        "/api/orders/checkout",
        json={"fulfillment_type": "pickup", "payment_method": "cod"},
        headers=cust_h,
    ).json()
    cancel = client.post(f"/api/orders/{o2['id']}/cancel", headers=cust_h)
    assert cancel.status_code == 200
    assert cancel.json()["status"] == OrderStatus.CANCELLED.value

    db_session.expire_all()
    inv = db_session.scalar(select(Inventory).where(Inventory.product_id == prod.id))
    assert inv is not None and inv.reserved_quantity == 0 and inv.available_quantity == 5


def test_invalid_status_transition_and_customer_isolation(
    client: TestClient, db_session: Session
) -> None:
    _, emp_h = _user_with_header(db_session, "p5.iso.emp@example.com", UserRole.EMPLOYEE)
    _, c1_h = _user_with_header(db_session, "p5.iso.c1@example.com", UserRole.CUSTOMER)
    _, c2_h = _user_with_header(db_session, "p5.iso.c2@example.com", UserRole.CUSTOMER)

    cat = Category(shop_id=_default_shop(db_session).id, name="P5 Iso Cat", slug="p5-iso-cat", is_active=True)
    db_session.add(cat)
    db_session.flush()
    prod = _make_product(db_session, cat, "Iso Bread", "P5-ISO-1", Decimal("45.00"), 10)

    client.post("/api/cart/items", json={"product_id": prod.id, "quantity": 1}, headers=c1_h)
    o = client.post(
        "/api/orders/checkout",
        json={"fulfillment_type": "pickup", "payment_method": "cod"},
        headers=c1_h,
    ).json()
    oid = o["id"]

    # Customer 2 cannot view or cancel Customer 1's order
    assert client.get(f"/api/orders/{oid}", headers=c2_h).status_code == 403
    assert client.post(f"/api/orders/{oid}/cancel", headers=c2_h).status_code == 403

    # Cannot jump directly from CONFIRMED -> COMPLETED
    bad_jump = client.patch(
        f"/api/staff/orders/{oid}/status",
        json={"status": "completed"},
        headers=emp_h,
    )
    assert bad_jump.status_code == 400


def test_two_customers_race_for_last_unit_only_one_succeeds() -> None:
    """Real multi-thread PostgreSQL row-locking test for two customers buying the last unit."""
    suffix = uuid.uuid4().hex[:8]
    created_order_ids: list[int] = []

    with SessionLocal() as setup_db:
        shop = get_default_shop(setup_db)
        c1 = User(
            full_name="Race One",
            email=f"race1.{suffix}@example.com",
            password_hash=hash_password("RacePass123!"),
            role=UserRole.CUSTOMER,
            is_active=True,
        )
        c2 = User(
            full_name="Race Two",
            email=f"race2.{suffix}@example.com",
            password_hash=hash_password("RacePass123!"),
            role=UserRole.CUSTOMER,
            is_active=True,
        )
        cat = Category(shop_id=shop.id, name=f"P5 Race {suffix}", slug=f"p5-race-{suffix}", is_active=True)
        setup_db.add_all([c1, c2, cat])
        setup_db.flush()
        prod = _make_product(setup_db, cat, "Last Online Item", f"P5-LAST-{suffix}", Decimal("120.00"), 1)
        cart1 = Cart(shop_id=shop.id, customer_id=c1.id)
        cart2 = Cart(shop_id=shop.id, customer_id=c2.id)
        setup_db.add_all([cart1, cart2])
        setup_db.flush()
        setup_db.add_all([
            CartItem(cart_id=cart1.id, product_id=prod.id, quantity=1, unit_price=Decimal("120.00")),
            CartItem(cart_id=cart2.id, product_id=prod.id, quantity=1, unit_price=Decimal("120.00")),
        ])
        setup_db.commit()

        shop_id, c1_id, c2_id, cat_id, prod_id = shop.id, c1.id, c2.id, cat.id, prod.id
        h1 = {"Authorization": f"Bearer {create_access_token(c1_id, 'customer')}"}
        h2 = {"Authorization": f"Bearer {create_access_token(c2_id, 'customer')}"}

    barrier = threading.Barrier(2)

    def place(headers: dict[str, str]) -> int:
        with TestClient(app) as tc:
            barrier.wait()
            resp = tc.post(
                "/api/orders/checkout",
                json={"fulfillment_type": "pickup", "payment_method": "cod"},
                headers=headers,
            )
            if resp.status_code == 201:
                created_order_ids.append(resp.json()["id"])
            return resp.status_code

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(place, [h1, h2]))

        assert sorted(statuses) == [201, 400], f"Expected [201, 400], got {statuses}"
        assert len(created_order_ids) == 1

        with SessionLocal() as check_db:
            inv = check_db.scalar(select(Inventory).where(Inventory.product_id == prod_id))
            assert inv is not None and inv.available_quantity == 1 and inv.reserved_quantity == 1
    finally:
        with SessionLocal() as clean_db:
            if created_order_ids:
                clean_db.execute(delete(Payment).where(Payment.order_id.in_(created_order_ids)))
                clean_db.execute(delete(OrderStatusHistory).where(OrderStatusHistory.order_id.in_(created_order_ids)))
                clean_db.execute(delete(OrderItem).where(OrderItem.order_id.in_(created_order_ids)))
                clean_db.execute(delete(Order).where(Order.id.in_(created_order_ids)))
            clean_db.execute(delete(AuditLog).where(AuditLog.actor_id.in_([c1_id, c2_id])))
            clean_db.execute(delete(StockMovement).where(StockMovement.product_id == prod_id))
            clean_db.execute(delete(CartItem).where(CartItem.product_id == prod_id))
            clean_db.execute(delete(Cart).where(Cart.customer_id.in_([c1_id, c2_id])))
            clean_db.execute(delete(Address).where(Address.user_id.in_([c1_id, c2_id])))
            clean_db.execute(delete(Inventory).where(Inventory.product_id == prod_id))
            clean_db.execute(delete(Product).where(Product.id == prod_id))
            clean_db.execute(delete(Category).where(Category.id == cat_id))
            clean_db.execute(delete(User).where(User.id.in_([c1_id, c2_id])))
            clean_db.commit()
