import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal
from app.main import app
from app.models.analytics import AuditLog
from app.models.catalog import Category, Product
from app.models.ecommerce import Payment
from app.models.enums import PaymentStatus, SaleStatus, StockMovementType, UserRole
from app.models.inventory import Inventory, StockMovement
from app.models.sales import Sale, SaleItem
from app.models.shop import Shop
from app.models.user import User


def _default_shop(db: Session) -> Shop:
    shop = db.scalar(select(Shop).where(Shop.slug == "test-pos-shop"))
    if shop is None:
        shop = Shop(
            name="Test POS Shop",
            slug="test-pos-shop",
            phone="9876543210",
            address_line1="1 POS St",
            city="Kakinada",
            state="Andhra Pradesh",
            pincode="533001",
            is_active=True,
        )
        db.add(shop)
        db.flush()
    return shop


def _make_user(db: Session, email: str, role: UserRole, name: str | None = None) -> tuple[User, dict[str, str]]:
    shop_id = _default_shop(db).id if role in (UserRole.MANAGER, UserRole.EMPLOYEE) else None
    user = User(
        full_name=name or f"POS {role.value.title()}",
        email=email,
        password_hash=hash_password("PosPassword123!"),
        role=role,
        shop_id=shop_id,
        is_active=True,
    )
    db.add(user)
    db.flush()
    token = create_access_token(user_id=user.id, role=user.role.value)
    return user, {"Authorization": f"Bearer {token}"}


def _make_product(
    db: Session,
    category: Category,
    name: str,
    barcode: str,
    price: Decimal,
    stock: int,
    min_stock: int = 5,
) -> Product:
    product = Product(
        shop_id=category.shop_id,
        name=name,
        barcode=barcode,
        category_id=category.id,
        price=price,
        purchase_price=(price - Decimal("5.00")).max(Decimal("1.00")),
        unit="unit",
        min_stock=min_stock,
        is_active=True,
    )
    db.add(product)
    db.flush()
    db.add(
        Inventory(
            shop_id=category.shop_id,
            product_id=product.id,
            available_quantity=stock,
            reserved_quantity=0,
            reorder_point=min_stock,
        )
    )
    db.flush()
    return product


def test_barcode_lookup_found_and_not_found(client: TestClient, db_session: Session) -> None:
    _, emp_headers = _make_user(db_session, "pos.lookup@example.com", UserRole.EMPLOYEE)
    cat = Category(shop_id=_default_shop(db_session).id, name="POS Lookup Cat", slug="pos-lookup-cat", is_active=True)
    db_session.add(cat)
    db_session.flush()
    prod = _make_product(db_session, cat, "Milk Test", "POS-MILK-001", Decimal("30.00"), 100)

    found = client.get(f"/api/pos/products/barcode/{prod.barcode}", headers=emp_headers)
    assert found.status_code == 200
    assert found.json()["name"] == "Milk Test"
    assert Decimal(found.json()["price"]) == Decimal("30.00")
    assert found.json()["available_quantity"] == 100

    missing = client.get("/api/pos/products/barcode/DOES-NOT-EXIST", headers=emp_headers)
    assert missing.status_code == 404


def test_checkout_reduces_stock_once_and_ignores_client_price(
    client: TestClient, db_session: Session
) -> None:
    emp, emp_headers = _make_user(db_session, "pos.chk@example.com", UserRole.EMPLOYEE)
    cat = Category(shop_id=_default_shop(db_session).id, name="POS Chk Cat", slug="pos-chk-cat", is_active=True)
    db_session.add(cat)
    db_session.flush()

    milk = _make_product(db_session, cat, "Milk", "CHK-MILK", Decimal("30.00"), 100)
    bread = _make_product(db_session, cat, "Bread", "CHK-BREAD", Decimal("40.00"), 20)
    rice = _make_product(db_session, cat, "Rice", "CHK-RICE", Decimal("60.00"), 15)

    resp = client.post(
        "/api/pos/checkout",
        json={
            "items": [
                {"product_id": milk.id, "quantity": 2, "price": "1.00"},  # ignored!
                {"product_id": bread.id, "quantity": 1},
                {"product_id": rice.id, "quantity": 1},
            ],
            "payment_method": "cash",
            "amount_received": "200.00",
            "customer_name": "Walk-in Guest",
            "idempotency_key": f"idem-{uuid.uuid4().hex}",
        },
        headers=emp_headers,
    )
    assert resp.status_code == 200
    inv = resp.json()
    assert inv["invoice_number"].startswith("INV-")
    assert Decimal(inv["total_amount"]) == Decimal("160.00")
    assert Decimal(inv["amount_received"]) == Decimal("200.00")
    assert Decimal(inv["change_returned"]) == Decimal("40.00")

    milk_inv = db_session.scalar(select(Inventory).where(Inventory.product_id == milk.id))
    assert milk_inv is not None and milk_inv.available_quantity == 98

    sale_movs = db_session.scalars(
        select(StockMovement).where(
            StockMovement.reference_type == "sale",
            StockMovement.reference_id == inv["sale_id"],
            StockMovement.movement_type == StockMovementType.SALE_OUT,
        )
    ).all()
    assert len(sale_movs) == 3

    audit = db_session.scalar(
        select(AuditLog).where(
            AuditLog.actor_id == emp.id,
            AuditLog.action == "pos.checkout",
            AuditLog.entity_id == str(inv["sale_id"]),
        )
    )
    assert audit is not None


def test_checkout_insufficient_stock_saves_nothing(
    client: TestClient, db_session: Session
) -> None:
    emp, emp_headers = _make_user(db_session, "pos.insuff@example.com", UserRole.EMPLOYEE)
    cat = Category(shop_id=_default_shop(db_session).id, name="POS Insuff Cat", slug="pos-insuff-cat", is_active=True)
    db_session.add(cat)
    db_session.flush()

    ok_item = _make_product(db_session, cat, "Ok Item", "INS-OK", Decimal("10.00"), 10)
    low_item = _make_product(db_session, cat, "Low Item", "INS-LOW", Decimal("50.00"), 1)

    resp = client.post(
        "/api/pos/checkout",
        json={
            "items": [
                {"product_id": ok_item.id, "quantity": 2},
                {"product_id": low_item.id, "quantity": 5},
            ],
            "payment_method": "upi",
        },
        headers=emp_headers,
    )
    assert resp.status_code == 400

    assert db_session.scalar(select(Sale).where(Sale.cashier_id == emp.id)) is None
    ok_inv = db_session.scalar(select(Inventory).where(Inventory.product_id == ok_item.id))
    assert ok_inv is not None and ok_inv.available_quantity == 10


def test_idempotency_key_prevents_double_sale(
    client: TestClient, db_session: Session
) -> None:
    emp, emp_headers = _make_user(db_session, "pos.idem@example.com", UserRole.EMPLOYEE)
    cat = Category(shop_id=_default_shop(db_session).id, name="POS Idem Cat", slug="pos-idem-cat", is_active=True)
    db_session.add(cat)
    db_session.flush()
    prod = _make_product(db_session, cat, "Idem Milk", "IDEM-001", Decimal("30.00"), 10)

    key = f"double-click-{uuid.uuid4().hex}"
    body = {
        "items": [{"product_id": prod.id, "quantity": 2}],
        "payment_method": "card",
        "idempotency_key": key,
    }
    first = client.post("/api/pos/checkout", json=body, headers=emp_headers)
    second = client.post("/api/pos/checkout", json=body, headers=emp_headers)

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["sale_id"] == second.json()["sale_id"]
    assert first.json()["invoice_number"] == second.json()["invoice_number"]

    sales = db_session.scalars(select(Sale).where(Sale.cashier_id == emp.id)).all()
    assert len(sales) == 1

    inv = db_session.scalar(select(Inventory).where(Inventory.product_id == prod.id))
    assert inv is not None and inv.available_quantity == 8


def test_partial_and_full_returns_restore_stock_and_block_over_return(
    client: TestClient, db_session: Session
) -> None:
    emp, emp_headers = _make_user(db_session, "pos.ret@example.com", UserRole.EMPLOYEE)
    cat = Category(shop_id=_default_shop(db_session).id, name="POS Ret Cat", slug="pos-ret-cat", is_active=True)
    db_session.add(cat)
    db_session.flush()
    prod = _make_product(db_session, cat, "Returnable Tea", "RET-001", Decimal("50.00"), 10)

    sale = client.post(
        "/api/pos/checkout",
        json={
            "items": [{"product_id": prod.id, "quantity": 4}],
            "payment_method": "cash",
            "amount_received": "200.00",
        },
        headers=emp_headers,
    ).json()
    sale_id = sale["sale_id"]
    sale_item_id = sale["items"][0]["sale_item_id"]

    # Partial return: 1 of 4
    r1 = client.post(
        f"/api/pos/sales/{sale_id}/return",
        json={
            "items": [{"sale_item_id": sale_item_id, "quantity": 1}],
            "reason": "Damaged seal",
        },
        headers=emp_headers,
    )
    assert r1.status_code == 200
    assert Decimal(r1.json()["refund_amount"]) == Decimal("50.00")
    assert r1.json()["sale_status"] == SaleStatus.COMPLETED.value

    inv = db_session.scalar(select(Inventory).where(Inventory.product_id == prod.id))
    assert inv is not None and inv.available_quantity == 7  # 10 - 4 + 1

    # Over-return blocked (only 3 left)
    over = client.post(
        f"/api/pos/sales/{sale_id}/return",
        json={
            "items": [{"sale_item_id": sale_item_id, "quantity": 4}],
            "reason": "Trying too many",
        },
        headers=emp_headers,
    )
    assert over.status_code == 400

    # Return remaining 3 -> full refund
    r2 = client.post(
        f"/api/pos/sales/{sale_id}/return",
        json={
            "items": [{"sale_item_id": sale_item_id, "quantity": 3}],
            "reason": "Customer cancelled rest",
        },
        headers=emp_headers,
    )
    assert r2.status_code == 200
    assert Decimal(r2.json()["refund_amount"]) == Decimal("150.00")
    assert r2.json()["sale_status"] == SaleStatus.REFUNDED.value

    db_session.expire_all()
    inv = db_session.scalar(select(Inventory).where(Inventory.product_id == prod.id))
    assert inv is not None and inv.available_quantity == 10

    refunds = db_session.scalars(
        select(Payment).where(Payment.sale_id == sale_id, Payment.status == PaymentStatus.REFUNDED)
    ).all()
    assert len(refunds) == 2

    refund_audits = db_session.scalars(
        select(AuditLog).where(
            AuditLog.actor_id == emp.id,
            AuditLog.action == "pos.refund",
            AuditLog.entity_id == str(sale_id),
        )
    ).all()
    assert len(refund_audits) == 2


def test_employee_blocked_from_manager_and_customer_blocked_from_pos(
    client: TestClient, db_session: Session
) -> None:
    _, emp_headers = _make_user(db_session, "pos.rbac.emp@example.com", UserRole.EMPLOYEE)
    _, cust_headers = _make_user(db_session, "pos.rbac.cust@example.com", UserRole.CUSTOMER)

    assert client.get("/api/dashboard/summary", headers=emp_headers).status_code == 403
    # Employees can view read-only inventory, but cannot adjust stock or manage employees.
    assert client.get("/api/inventory", headers=emp_headers).status_code == 200
    assert client.get("/api/inventory/low-stock", headers=emp_headers).status_code == 403
    assert client.get("/api/employees", headers=emp_headers).status_code == 403
    assert client.get("/api/pos/products/search?q=Milk", headers=cust_headers).status_code == 403
    assert client.get("/api/pos/sales", headers=cust_headers).status_code == 403


def test_concurrent_checkouts_for_last_unit_only_one_succeeds() -> None:
    """Real multi-session PostgreSQL concurrency test verifying SELECT ... FOR UPDATE."""
    suffix = uuid.uuid4().hex[:8]
    created_sale_ids: list[int] = []

    with SessionLocal() as setup_db:
        shop = Shop(
            name=f"Conc Shop {suffix}",
            slug=f"conc-shop-{suffix}",
            phone="9876543210",
            address_line1="1 Race Rd",
            city="Kakinada",
            state="Andhra Pradesh",
            pincode="533001",
            is_active=True,
        )
        setup_db.add(shop)
        setup_db.flush()
        emp = User(
            full_name="Concurrent Cashier",
            email=f"conc.{suffix}@example.com",
            password_hash=hash_password("ConcPassword123!"),
            role=UserRole.EMPLOYEE,
            shop_id=shop.id,
            is_active=True,
        )
        cat = Category(shop_id=shop.id, name=f"Conc Cat {suffix}", slug=f"conc-cat-{suffix}", is_active=True)
        setup_db.add_all([emp, cat])
        setup_db.flush()
        prod = _make_product(setup_db, cat, "Last Unit Item", f"LAST-{suffix}", Decimal("99.00"), 1)
        setup_db.commit()

        shop_id, emp_id, cat_id, prod_id = shop.id, emp.id, cat.id, prod.id
        headers = {"Authorization": f"Bearer {create_access_token(emp_id, emp.role.value)}"}

    barrier = threading.Barrier(2)

    def attempt_buy(idx: int) -> int:
        # Use separate real TestClient instances without dependency override
        # so each thread opens its own independent PostgreSQL connection.
        with TestClient(app) as tc:
            barrier.wait()
            res = tc.post(
                "/api/pos/checkout",
                json={
                    "items": [{"product_id": prod_id, "quantity": 1}],
                    "payment_method": "upi",
                    "idempotency_key": f"conc-{suffix}-{idx}",
                },
                headers=headers,
            )
            if res.status_code == 200:
                created_sale_ids.append(res.json()["sale_id"])
            return res.status_code

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(attempt_buy, [1, 2]))

        assert sorted(statuses) == [200, 400], f"Expected [200, 400], got {statuses}"
        assert len(created_sale_ids) == 1

        with SessionLocal() as check_db:
            inv = check_db.scalar(select(Inventory).where(Inventory.product_id == prod_id))
            assert inv is not None and inv.available_quantity == 0
    finally:
        # Clean up committed concurrency test rows so Neon stays spotless.
        with SessionLocal() as clean_db:
            if created_sale_ids:
                clean_db.execute(delete(Payment).where(Payment.sale_id.in_(created_sale_ids)))
                clean_db.execute(
                    delete(StockMovement).where(
                        StockMovement.reference_type == "sale",
                        StockMovement.reference_id.in_(created_sale_ids),
                    )
                )
                clean_db.execute(delete(SaleItem).where(SaleItem.sale_id.in_(created_sale_ids)))
                clean_db.execute(delete(Sale).where(Sale.id.in_(created_sale_ids)))
            clean_db.execute(delete(AuditLog).where(AuditLog.actor_id == emp_id))
            clean_db.execute(delete(StockMovement).where(StockMovement.product_id == prod_id))
            clean_db.execute(delete(Inventory).where(Inventory.product_id == prod_id))
            clean_db.execute(delete(Product).where(Product.id == prod_id))
            clean_db.execute(delete(Category).where(Category.id == cat_id))
            clean_db.execute(delete(User).where(User.id == emp_id))
            clean_db.execute(delete(Shop).where(Shop.id == shop_id))
            clean_db.commit()
