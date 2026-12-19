from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.analytics import AuditLog
from app.models.catalog import Category
from app.models.enums import StockMovementType, UserRole
from app.models.inventory import Inventory, InventoryBatch, StockMovement
from app.models.shop import Shop
from app.models.user import User


def _default_shop(db: Session) -> Shop:
    shop = db.scalar(select(Shop).where(Shop.slug == "test-phase3-shop"))
    if shop is None:
        shop = Shop(
            name="Test Phase 3 Shop",
            slug="test-phase3-shop",
            phone="9876543210",
            address_line1="1 Test Road",
            city="Kakinada",
            state="Andhra Pradesh",
            pincode="533001",
            is_active=True,
        )
        db.add(shop)
        db.flush()
    return shop


def _auth_header(client: TestClient, db: Session, email: str, role: UserRole) -> tuple[User, dict[str, str]]:
    shop_id = _default_shop(db).id if role in (UserRole.MANAGER, UserRole.EMPLOYEE) else None
    user = User(
        full_name=f"Test {role.value.title()}",
        email=email,
        password_hash=hash_password("TestPassword123!"),
        role=role,
        shop_id=shop_id,
        is_active=True,
    )
    db.add(user)
    db.flush()
    resp = client.post(
        "/api/auth/login",
        json={"email": email, "password": "TestPassword123!"},
    )
    assert resp.status_code == 200
    token = resp.json()["access_token"]
    return user, {"Authorization": f"Bearer {token}"}


def _create_category(db: Session, name: str = "Test Dairy", slug: str = "test-dairy") -> Category:
    shop = _default_shop(db)
    cat = Category(shop_id=shop.id, name=name, slug=slug, is_active=True)
    db.add(cat)
    db.flush()
    return cat


def test_create_product_with_decimal_prices_and_margin(
    client: TestClient, db_session: Session
) -> None:
    _, headers = _auth_header(client, db_session, "mgr.prod@example.com", UserRole.MANAGER)
    category = _create_category(db_session)

    response = client.post(
        "/api/products",
        json={
            "name": "Amul Milk Test",
            "barcode": "9990001112223",
            "category_id": category.id,
            "price": "30.00",
            "purchase_price": "25.00",
            "min_stock": 20,
            "initial_stock": 100,
            "unit": "500ml",
        },
        headers=headers,
    )

    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "Amul Milk Test"
    assert data["barcode"] == "9990001112223"
    assert Decimal(data["price"]) == Decimal("30.00")
    assert Decimal(data["purchase_price"]) == Decimal("25.00")
    assert Decimal(data["margin_amount"]) == Decimal("5.00")
    assert data["available_quantity"] == 100
    assert data["is_low_stock"] is False


def test_duplicate_barcode_rejected(client: TestClient, db_session: Session) -> None:
    _, headers = _auth_header(client, db_session, "mgr.dup@example.com", UserRole.MANAGER)
    category = _create_category(db_session, name="Dup Cat", slug="dup-cat")

    payload = {
        "name": "First Item",
        "barcode": "DUP-BARCODE-001",
        "category_id": category.id,
        "price": "50.00",
        "purchase_price": "35.00",
        "min_stock": 5,
    }
    first = client.post("/api/products", json=payload, headers=headers)
    assert first.status_code == 201

    second = client.post(
        "/api/products",
        json={**payload, "name": "Second Item"},
        headers=headers,
    )
    assert second.status_code == 409


def test_add_stock_updates_inventory_and_creates_batch_and_movement(
    client: TestClient, db_session: Session
) -> None:
    manager, headers = _auth_header(client, db_session, "mgr.stock@example.com", UserRole.MANAGER)
    category = _create_category(db_session, name="Stock Cat", slug="stock-cat")

    prod_resp = client.post(
        "/api/products",
        json={
            "name": "Butter Pack",
            "barcode": "STK-001",
            "category_id": category.id,
            "price": "60.00",
            "purchase_price": "45.00",
            "min_stock": 10,
            "initial_stock": 5,
        },
        headers=headers,
    )
    product_id = prod_resp.json()["id"]

    add_resp = client.post(
        f"/api/inventory/{product_id}/add-stock",
        json={
            "quantity": 25,
            "batch_number": "B-2026-01",
            "expiry_date": "2027-01-31",
            "reason": "Morning supplier delivery",
        },
        headers=headers,
    )
    assert add_resp.status_code == 200
    assert add_resp.json()["available_quantity"] == 30
    assert add_resp.json()["is_low_stock"] is False

    inv = db_session.scalar(select(Inventory).where(Inventory.product_id == product_id))
    assert inv is not None and inv.available_quantity == 30

    batch = db_session.scalar(
        select(InventoryBatch).where(
            InventoryBatch.product_id == product_id,
            InventoryBatch.batch_number == "B-2026-01",
        )
    )
    assert batch is not None and batch.quantity_received == 25

    movement = db_session.scalar(
        select(StockMovement).where(
            StockMovement.product_id == product_id,
            StockMovement.batch_id == batch.id,
            StockMovement.movement_type == StockMovementType.PURCHASE_IN,
        )
    )
    assert movement is not None
    assert movement.quantity_change == 25
    assert movement.performed_by_id == manager.id
    assert movement.notes == "Morning supplier delivery"

    audit = db_session.scalar(
        select(AuditLog).where(
            AuditLog.actor_id == manager.id,
            AuditLog.action == "inventory.add_stock",
            AuditLog.entity_id == str(product_id),
        )
    )
    assert audit is not None


def test_manual_adjustment_blocks_negative_stock(
    client: TestClient, db_session: Session
) -> None:
    _, headers = _auth_header(client, db_session, "mgr.adj@example.com", UserRole.MANAGER)
    category = _create_category(db_session, name="Adj Cat", slug="adj-cat")

    product_id = client.post(
        "/api/products",
        json={
            "name": "Juice Box",
            "barcode": "ADJ-001",
            "category_id": category.id,
            "price": "40.00",
            "purchase_price": "30.00",
            "min_stock": 5,
            "initial_stock": 10,
        },
        headers=headers,
    ).json()["id"]

    too_low = client.post(
        f"/api/inventory/{product_id}/adjust",
        json={"quantity_change": -15, "reason": "Damaged units"},
        headers=headers,
    )
    assert too_low.status_code == 400

    valid_adj = client.post(
        f"/api/inventory/{product_id}/adjust",
        json={"quantity_change": -3, "reason": "Spilled carton during restock"},
        headers=headers,
    )
    assert valid_adj.status_code == 200
    assert valid_adj.json()["available_quantity"] == 7


def test_non_manager_blocked_from_manager_endpoints(
    client: TestClient, db_session: Session
) -> None:
    _, customer_headers = _auth_header(
        client, db_session, "cust.blk@example.com", UserRole.CUSTOMER
    )
    _, employee_headers = _auth_header(
        client, db_session, "emp.blk@example.com", UserRole.EMPLOYEE
    )

    # Customers are blocked from all staff/manager endpoints
    assert client.get("/api/products", headers=customer_headers).status_code == 403
    assert client.get("/api/categories", headers=customer_headers).status_code == 403
    assert client.get("/api/inventory/low-stock", headers=customer_headers).status_code == 403
    assert client.get("/api/suppliers", headers=customer_headers).status_code == 403
    assert client.get("/api/dashboard/summary", headers=customer_headers).status_code == 403

    # Employees can read active products & categories, but are blocked from manager-only endpoints
    assert client.get("/api/products", headers=employee_headers).status_code == 200
    assert client.get("/api/categories", headers=employee_headers).status_code == 200
    assert client.post("/api/categories", json={"name": "Blocked"}, headers=employee_headers).status_code == 403
    assert client.get("/api/inventory/low-stock", headers=employee_headers).status_code == 403
    assert client.get("/api/suppliers", headers=employee_headers).status_code == 403
    assert client.get("/api/dashboard/summary", headers=employee_headers).status_code == 403


def test_low_stock_list_and_dashboard_summary(
    client: TestClient, db_session: Session
) -> None:
    _, headers = _auth_header(client, db_session, "mgr.low@example.com", UserRole.MANAGER)
    category = _create_category(db_session, name="Low Cat", slug="low-cat")

    client.post(
        "/api/products",
        json={
            "name": "Low Item Exact",
            "barcode": "LOW-001",
            "category_id": category.id,
            "price": "100.00",
            "purchase_price": "80.00",
            "min_stock": 10,
            "initial_stock": 10,  # Equal to min_stock -> low stock
        },
        headers=headers,
    )
    client.post(
        "/api/products",
        json={
            "name": "Healthy Stock Item",
            "barcode": "HIGH-001",
            "category_id": category.id,
            "price": "50.00",
            "purchase_price": "40.00",
            "min_stock": 5,
            "initial_stock": 25,
        },
        headers=headers,
    )

    low_resp = client.get("/api/inventory/low-stock", headers=headers)
    assert low_resp.status_code == 200
    low_barcodes = [item["barcode"] for item in low_resp.json()]
    assert "LOW-001" in low_barcodes
    assert "HIGH-001" not in low_barcodes

    summary_resp = client.get("/api/dashboard/summary", headers=headers)
    assert summary_resp.status_code == 200
    summary = summary_resp.json()
    assert summary["low_stock_count"] >= 1
    assert Decimal(summary["total_stock_value"]) >= Decimal("1800.00")


def test_image_upload_rejects_non_image_and_accepts_png(
    client: TestClient, db_session: Session
) -> None:
    _, headers = _auth_header(client, db_session, "mgr.img@example.com", UserRole.MANAGER)

    bad = client.post(
        "/api/products/upload-image",
        files={"file": ("notes.txt", b"not an image", "text/plain")},
        headers=headers,
    )
    assert bad.status_code == 400

    # Minimal valid 1x1 PNG bytes
    png_bytes = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00"
        b"\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    good = client.post(
        "/api/products/upload-image",
        files={"file": ("sample.png", png_bytes, "image/png")},
        headers=headers,
    )
    assert good.status_code == 200
    image_url = good.json()["image_url"]
    assert image_url.startswith("/uploads/products/")

    # Clean up the test upload from local disk
    from app.core.storage import get_storage

    get_storage().delete_image(image_url)
