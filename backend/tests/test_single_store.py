from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.bootstrap import bootstrap_default_store_and_manager, get_default_shop
from app.core.config import settings
from app.core.security import verify_password
from app.models.shop import Shop
from app.models.user import User
from scripts.reset_database import reset_database


def test_public_multi_shop_endpoints_removed(client: TestClient) -> None:
    assert client.get("/api/shops").status_code == 404
    assert client.get(f"/api/shops/{settings.STORE_SLUG}").status_code == 404
    assert client.get(f"/api/shops/{settings.STORE_SLUG}/products").status_code == 404


def test_bootstrap_is_idempotent_and_preserves_changed_password(
    db_session: Session,
) -> None:
    shop, created_mgr = bootstrap_default_store_and_manager(db=db_session)
    assert shop.name == settings.STORE_NAME
    # Manager already exists from reset/startup, so bootstrap does not recreate it.
    assert created_mgr is None

    manager = db_session.scalar(
        select(User).where(User.email == settings.DEFAULT_MANAGER_EMAIL.lower())
    )
    assert manager is not None
    original_hash = manager.password_hash

    # Simulate manager changing their password
    changed_hash = "$2b$12$CustomChangedHashValueForTestOnly12345678901234567890"
    manager.password_hash = changed_hash
    db_session.flush()

    shop2, created_mgr2 = bootstrap_default_store_and_manager(db=db_session)
    assert shop2.id == shop.id
    assert created_mgr2 is None
    db_session.refresh(manager)
    assert manager.password_hash == changed_hash
    assert manager.password_hash != original_hash


def test_single_store_catalog_cart_and_checkout_without_slug(
    client: TestClient, db_session: Session
) -> None:
    # Public store info
    info_resp = client.get("/api/store")
    assert info_resp.status_code == 200
    assert info_resp.json()["name"] == settings.STORE_NAME

    # Manager logs in and creates category + product
    mgr_login = client.post(
        "/api/auth/login",
        json={
            "email": settings.DEFAULT_MANAGER_EMAIL,
            "password": settings.DEFAULT_MANAGER_PASSWORD,
        },
    )
    assert mgr_login.status_code == 200
    mgr_headers = {"Authorization": f"Bearer {mgr_login.json()['access_token']}"}

    cat_resp = client.post(
        "/api/categories",
        json={"name": "Single Store Dairy"},
        headers=mgr_headers,
    )
    assert cat_resp.status_code == 201
    cat_id = cat_resp.json()["id"]

    prod_resp = client.post(
        "/api/products",
        json={
            "name": "Sai Fresh Milk",
            "barcode": "SS-MILK-001",
            "category_id": cat_id,
            "price": "30.00",
            "purchase_price": "25.00",
            "min_stock": 5,
            "initial_stock": 20,
        },
        headers=mgr_headers,
    )
    assert prod_resp.status_code == 201
    product_id = prod_resp.json()["id"]

    # Public catalog works with no slug
    prods = client.get("/api/store/products").json()["items"]
    assert any(p["id"] == product_id and p["name"] == "Sai Fresh Milk" for p in prods)
    assert any(c["id"] == cat_id for c in client.get("/api/store/categories").json())

    # Customer registers, adds to cart, checks out via /api/store/* (no slug)
    reg = client.post(
        "/api/auth/register/customer",
        json={
            "full_name": "Single Store Buyer",
            "email": "buyer.single@example.com",
            "phone": "9876543299",
            "password": "Password123",
            "confirm_password": "Password123",
        },
    )
    assert reg.status_code == 201
    cust_headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    cart_resp = client.post(
        "/api/store/cart/items",
        json={"product_id": product_id, "quantity": 2},
        headers=cust_headers,
    )
    assert cart_resp.status_code == 200
    assert cart_resp.json()["item_count"] == 2

    order_resp = client.post(
        "/api/store/orders/checkout",
        json={"fulfillment_type": "pickup", "payment_method": "cod"},
        headers=cust_headers,
    )
    assert order_resp.status_code == 201
    assert order_resp.json()["status"] == "confirmed"
    assert order_resp.json()["total_amount"] == "60.00"

    # Confirm default shop has manager as owner and verified password
    default_shop = get_default_shop(db_session)
    assert default_shop.name == settings.STORE_NAME
    mgr_user = db_session.scalar(
        select(User).where(User.email == settings.DEFAULT_MANAGER_EMAIL.lower())
    )
    assert mgr_user is not None
    assert verify_password(settings.DEFAULT_MANAGER_PASSWORD, mgr_user.password_hash)
    assert db_session.scalar(select(Shop.id).where(Shop.id == default_shop.id)) == default_shop.id


def test_reset_database_safety_guards(monkeypatch) -> None:
    # Refuses without --yes
    assert reset_database(yes=False) == 2

    # Refuses when ENVIRONMENT=production even if --yes is passed
    monkeypatch.setenv("ENVIRONMENT", "production")
    assert reset_database(yes=True) == 1
