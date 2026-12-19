from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.barcode import (
    barcode_lookup_candidates,
    normalize_barcode,
    verify_check_digit,
)
from app.core.bootstrap import ensure_default_categories, get_default_shop
from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.models.catalog import Category, Product
from app.models.enums import ProductStatus, UserRole
from app.models.inventory import Inventory
from app.models.user import User


def _headers(db: Session, role: UserRole, email: str) -> dict[str, str]:
    if role == UserRole.MANAGER:
        mgr = db.scalar(select(User).where(User.email == settings.DEFAULT_MANAGER_EMAIL.lower()))
        assert mgr is not None
        return {"Authorization": f"Bearer {create_access_token(mgr.id, mgr.role.value)}"}

    shop = get_default_shop(db)
    user = User(
        full_name="BC Employee",
        email=email,
        phone="9876543211",
        password_hash=hash_password("Password123"),
        role=role,
        shop_id=shop.id,
        is_active=True,
    )
    db.add(user)
    db.flush()
    return {"Authorization": f"Bearer {create_access_token(user.id, user.role.value)}"}


def _cat(db: Session) -> Category:
    shop = get_default_shop(db)
    ensure_default_categories(db, shop.id)
    cat = db.scalar(select(Category).where(Category.shop_id == shop.id, Category.name == "Snacks"))
    assert cat is not None
    return cat


def test_normalize_and_check_digit_validation() -> None:
    assert normalize_barcode("  0012345\r\n\t\x1d ") == "0012345"
    assert normalize_barcode("]E0ab-123\n") == "AB-123"
    assert barcode_lookup_candidates("789456687521") == ["789456687521", "0789456687521"]
    assert barcode_lookup_candidates("0789456687521") == ["0789456687521", "789456687521"]

    # Valid check digits
    assert verify_check_digit("11210696", "EAN-8") is True
    assert verify_check_digit("789456687521", "UPC-A") is True
    assert verify_check_digit("4006381333931", "EAN-13") is True
    # Invalid check digits rejected
    assert verify_check_digit("11210699", "EAN-8") is False
    assert verify_check_digit("123956710892", "UPC-A") is False
    assert verify_check_digit("4006381333930", "EAN-13") is False
    # Alphanumeric Code 128 passes through
    assert verify_check_digit("SKU-AB12", "CODE-128") is True


def test_whitespace_leading_zeros_and_upca_ean13_equivalence(
    client: TestClient, db_session: Session
) -> None:
    emp_h = _headers(db_session, UserRole.EMPLOYEE, "bc.emp@example.com")
    cat = _cat(db_session)

    # Create with surrounding spaces, CR/LF, and leading zeros
    r1 = client.post(
        "/api/products",
        json={
            "name": "Leading Zero Item",
            "barcode": "  0012345678905\r\n",
            "category_id": cat.id,
            "price": "15.00",
            "purchase_price": "10.00",
            "min_stock": 2,
            "initial_stock": 10,
        },
        headers=emp_h,
    )
    assert r1.status_code == 201, r1.text
    assert r1.json()["barcode"] == "0012345678905"

    # Lookup exact clean value
    assert client.get("/api/pos/products/barcode/0012345678905", headers=emp_h).status_code == 200
    # Lookup equivalent 12-digit UPC-A form (leading '0' stripped)
    assert client.get("/api/pos/products/barcode/012345678905", headers=emp_h).status_code == 200

    # Reverse: store as 12-digit UPC-A, lookup as 13-digit EAN-13 with leading '0'
    r2 = client.post(
        "/api/products",
        json={
            "name": "UPC Stored Item",
            "barcode": "036000291452",
            "category_id": cat.id,
            "price": "20.00",
            "purchase_price": "12.00",
            "min_stock": 2,
            "initial_stock": 10,
        },
        headers=emp_h,
    )
    assert r2.status_code == 201, r2.text
    assert client.get("/api/pos/products/barcode/0036000291452", headers=emp_h).status_code == 200

    # Uniqueness enforced on normalized / equivalent form
    dup = client.post(
        "/api/products",
        json={
            "name": "Dup Equivalent",
            "barcode": " 0036000291452\n",
            "category_id": cat.id,
            "price": "25.00",
            "purchase_price": "15.00",
            "min_stock": 2,
            "initial_stock": 5,
        },
        headers=emp_h,
    )
    assert dup.status_code == 409
    assert "UPC Stored Item" in dup.json()["detail"]


def test_pos_lookup_distinguishes_all_four_cases(
    client: TestClient, db_session: Session
) -> None:
    mgr_h = _headers(db_session, UserRole.MANAGER, "")
    emp_h = _headers(db_session, UserRole.EMPLOYEE, "bc.cases@example.com")
    cat = _cat(db_session)

    # 1. In stock
    client.post(
        "/api/products",
        json={
            "name": "InStock Bar",
            "barcode": "BC-INSTOCK-1",
            "category_id": cat.id,
            "price": "10.00",
            "purchase_price": "5.00",
            "min_stock": 2,
            "initial_stock": 5,
        },
        headers=mgr_h,
    )
    # 2. Out of stock (active, 0 stock)
    client.post(
        "/api/products",
        json={
            "name": "Empty Bar",
            "barcode": "BC-EMPTY-1",
            "category_id": cat.id,
            "price": "10.00",
            "purchase_price": "5.00",
            "min_stock": 2,
            "initial_stock": 0,
        },
        headers=mgr_h,
    )
    # 3. Past product
    p3 = client.post(
        "/api/products",
        json={
            "name": "Old Bar",
            "barcode": "BC-PAST-1",
            "category_id": cat.id,
            "price": "10.00",
            "purchase_price": "5.00",
            "min_stock": 2,
            "initial_stock": 0,
        },
        headers=mgr_h,
    ).json()
    client.delete(f"/api/products/{p3['id']}", headers=mgr_h)

    ok = client.get("/api/pos/products/barcode/bc-instock-1", headers=emp_h)
    assert ok.status_code == 200
    assert ok.json()["name"] == "InStock Bar"

    oos = client.get("/api/pos/products/barcode/BC-EMPTY-1", headers=emp_h)
    assert oos.status_code == 409
    assert oos.json()["code"] == "out_of_stock"
    assert oos.json()["detail"] == "Empty Bar is out of stock."

    past = client.get("/api/pos/products/barcode/BC-PAST-1", headers=emp_h)
    assert past.status_code == 409
    assert past.json()["code"] == "past_product"
    assert "past product" in past.json()["detail"].lower()

    missing = client.get("/api/pos/products/barcode/11223115", headers=emp_h)
    assert missing.status_code == 404
    assert missing.json()["code"] == "not_found"
    assert "11223115" in missing.json()["detail"]
    assert "not linked to any product" in missing.json()["detail"]
