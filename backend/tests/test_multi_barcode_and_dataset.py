"""Tests for multi-barcode linking, Code 128 decoding, dataset import dry-run/idempotency,
and scan-and-activate workflow (no real internet requests).
"""

from __future__ import annotations

import io
from decimal import Decimal

import cv2
import numpy as np
import zxingcpp
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.barcode import classify_barcode_enum, normalize_barcode, verify_check_digit
from app.core.bootstrap import ensure_default_categories, get_default_shop
from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.models.analytics import AuditLog
from app.models.catalog import CatalogBarcode, CatalogProduct, Category, Product, ProductBarcode
from app.models.enums import BarcodeType, ProductStatus, UserRole
from app.models.inventory import Inventory, StockMovement
from app.models.user import User
from app.services.barcode_scanner import decode_image
from app.services.catalog_import import run_catalog_import


def _headers(db: Session, role: UserRole, email: str) -> dict[str, str]:
    if role == UserRole.MANAGER:
        mgr = db.scalar(select(User).where(User.email == settings.DEFAULT_MANAGER_EMAIL.lower()))
        assert mgr is not None
        return {"Authorization": f"Bearer {create_access_token(mgr.id, mgr.role.value)}"}
    shop = get_default_shop(db)
    user = User(
        full_name=f"MB {role.value}",
        email=email,
        phone="9876543210",
        password_hash=hash_password("Password123"),
        role=role,
        shop_id=shop.id,
        is_active=True,
    )
    db.add(user)
    db.flush()
    return {"Authorization": f"Bearer {create_access_token(user.id, user.role.value)}"}


def _cat(db: Session, name: str = "Snacks") -> Category:
    shop = get_default_shop(db)
    ensure_default_categories(db, shop.id)
    cat = db.scalar(select(Category).where(Category.shop_id == shop.id, Category.name == name))
    assert cat is not None
    return cat


def test_alphanumeric_code128_accepted_without_ean_check_digit() -> None:
    assert normalize_barcode("  sr000076\r\n") == "SR000076"
    assert verify_check_digit("SR000076") is True
    btype, is_int = classify_barcode_enum("SR000076")
    assert btype == "INTERNAL_CODE128"
    assert is_int is True

    btype_ean, is_int_ean = classify_barcode_enum("8901491101837")
    assert btype_ean == "EAN13"
    assert is_int_ean is False


def test_code128_decode_via_zxing_cpp() -> None:
    # Generate a crisp Code 128 barcode PNG in memory using zxing-cpp
    barcode_img = zxingcpp.create_barcode("SR000076", zxingcpp.BarcodeFormat.Code128)
    arr = np.array(barcode_img.to_image(scale=4), dtype=np.uint8)
    if arr.ndim == 3:
        arr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
    # Add white quiet zone border
    padded = cv2.copyMakeBorder(arr, 30, 30, 30, 30, cv2.BORDER_CONSTANT, value=255)
    ok, buf = cv2.imencode(".png", padded)
    assert ok

    decoded = decode_image(buf.tobytes())
    assert any(d.code == "SR000076" for d in decoded), f"Got: {decoded}"


def test_import_dry_run_and_commit_catalog_only(db_session: Session) -> None:
    shop = get_default_shop(db_session)
    ensure_default_categories(db_session, shop.id)

    before_prod = db_session.scalar(select(func.count(Product.id)))
    before_inv = db_session.scalar(select(func.count(Inventory.id)))
    before_mov = db_session.scalar(select(func.count(StockMovement.id)))
    before_cat = db_session.scalar(select(func.count(CatalogProduct.id)))

    csv_bytes = (
        "product_id,barcode_value,barcode_type,product_name,category,product_type,brand,unit_or_pack,purchase_price_inr,selling_price_inr,stock_quantity,reorder_level,expiry_date,supplier_name,is_active\n"
        "SR990001,SR990001,INTERNAL_CODE128,Test Dairy Pack - 500 ml,Dairy,Milk,TestBrand,500 ml,22,27,999,50,,TestSupp,True\n"
        "SR990002,SR990002,INTERNAL_CODE128,Test Shampoo - 100 ml,Personal Care,Shampoo,TestCare,100 ml,80,110,500,20,,TestSupp,True\n"
    ).encode("utf-8")

    # 1. Dry run writes NOTHING
    dry = run_catalog_import(
        db_session, shop.id, filename="t.csv", content=csv_bytes, dry_run=True
    )
    assert dry.dry_run is True
    assert dry.inserted == 2
    assert dry.warnings == 0
    assert "Dairy -> Groceries" in dry.mapped_categories
    assert "Personal Care" in dry.unmapped_categories
    assert db_session.scalar(select(func.count(CatalogProduct.id))) == before_cat

    # 2. Commit inserts ONLY into catalog_products & catalog_barcodes
    real = run_catalog_import(
        db_session, shop.id, filename="t.csv", content=csv_bytes, dry_run=False
    )
    assert real.inserted == 2
    assert db_session.scalar(select(func.count(Product.id))) == before_prod
    assert db_session.scalar(select(func.count(Inventory.id))) == before_inv
    assert db_session.scalar(select(func.count(StockMovement.id))) == before_mov

    entry = db_session.scalar(
        select(CatalogProduct).where(CatalogProduct.barcode == "SR990001")
    )
    assert entry is not None
    assert entry.suggested_purchase_price == Decimal("22.00")
    assert entry.suggested_price == Decimal("27.00")
    assert entry.extra_data is not None
    assert entry.extra_data.get("supplier_name") == "TestSupp"
    # Operational stock columns must NOT leak into extra_data or inventory
    assert "stock_quantity" not in entry.extra_data
    assert "is_active" not in entry.extra_data

    # 3. Second commit run is idempotent (0 inserted, 0 updated)
    again = run_catalog_import(
        db_session, shop.id, filename="t.csv", content=csv_bytes, dry_run=False
    )
    assert again.inserted == 0
    assert again.updated == 0


def test_activate_catalog_item_idempotency_and_multi_barcode_linking(
    client: TestClient, db_session: Session
) -> None:
    mgr_h = _headers(db_session, UserRole.MANAGER, "")
    emp_h = _headers(db_session, UserRole.EMPLOYEE, "mb.emp@example.com")
    snacks = _cat(db_session, "Snacks")

    # Use a fresh internal barcode entry in catalog
    cat_entry = CatalogProduct(
        barcode="SR990076",
        name="Test Lay's Classic - 50 g",
        brand="PepsiCo",
        size_label="50 g",
        suggested_category_id=snacks.id,
        suggested_purchase_price=Decimal("15.00"),
        suggested_price=Decimal("20.00"),
        is_verified=False,
    )
    db_session.add(cat_entry)
    db_session.flush()
    db_session.add(
        CatalogBarcode(
            catalog_product_id=cat_entry.id,
            barcode="SR990076",
            barcode_type=BarcodeType.INTERNAL_CODE128,
            is_internal=True,
        )
    )
    db_session.flush()

    # Lookup SR990076 finds catalog item with BOTH suggested prices
    lk = client.get("/api/products/lookup-barcode/sr990076", headers=emp_h)
    assert lk.status_code == 200
    assert lk.json()["source"] == "catalog"
    assert lk.json()["catalog_product"]["suggested_purchase_price"] == "15.00"
    assert lk.json()["catalog_product"]["suggested_price"] == "20.00"

    # Activation requires initial_stock >= 1
    bad_stock = client.post(
        "/api/products",
        json={
            "name": "Test Lay's Classic - 50 g",
            "barcode": "SR990076",
            "category_id": snacks.id,
            "price": "20.00",
            "purchase_price": "15.00",
            "min_stock": 10,
            "initial_stock": 0,
            "catalog_product_id": cat_entry.id,
            "lookup_source": "catalog",
        },
        headers=emp_h,
    )
    assert bad_stock.status_code == 422

    # Activate with idempotency key (double-click returns SAME product ID!)
    idem = "idem-test-sr990076"
    act1 = client.post(
        "/api/products",
        json={
            "name": "Test Lay's Classic - 50 g",
            "barcode": "SR990076",
            "category_id": snacks.id,
            "price": "20.00",
            "purchase_price": "15.00",
            "min_stock": 10,
            "initial_stock": 50,
            "catalog_product_id": cat_entry.id,
            "lookup_source": "catalog",
            "idempotency_key": idem,
        },
        headers=emp_h,
    )
    assert act1.status_code == 201, act1.text
    prod_id = act1.json()["id"]

    act2 = client.post(
        "/api/products",
        json={
            "name": "Test Lay's Classic - 50 g",
            "barcode": "SR990076",
            "category_id": snacks.id,
            "price": "20.00",
            "purchase_price": "15.00",
            "min_stock": 10,
            "initial_stock": 50,
            "catalog_product_id": cat_entry.id,
            "lookup_source": "catalog",
            "idempotency_key": idem,
        },
        headers=emp_h,
    )
    assert act2.status_code == 201
    assert act2.json()["id"] == prod_id

    # Employee is BLOCKED (403) from linking barcodes
    real_ean = "8901491101837"
    assert (
        client.post(
            f"/api/products/{prod_id}/barcodes",
            json={"barcode": real_ean},
            headers=emp_h,
        ).status_code
        == 403
    )

    # Manager links real EAN-13 to the product -> mirrored to catalog_barcodes too!
    link_res = client.post(
        f"/api/products/{prod_id}/barcodes",
        json={"barcode": real_ean},
        headers=mgr_h,
    )
    assert link_res.status_code == 201, link_res.text
    linked_bc_id = link_res.json()["id"]

    # BOTH internal SR990076 AND real EAN-13 find the SAME product at POS!
    pos_int = client.get("/api/pos/products/barcode/SR990076", headers=emp_h)
    pos_ean = client.get(f"/api/pos/products/barcode/{real_ean}", headers=emp_h)
    assert pos_int.status_code == 200 and pos_ean.status_code == 200
    assert pos_int.json()["id"] == prod_id
    assert pos_ean.json()["id"] == prod_id

    # Duplicate linking rejected with 409
    assert (
        client.post(
            f"/api/products/{prod_id}/barcodes",
            json={"barcode": real_ean},
            headers=mgr_h,
        ).status_code
        == 409
    )

    # Audit log recorded for barcode link
    audit = db_session.scalar(
        select(AuditLog).where(
            AuditLog.action == "product.barcode_link",
            AuditLog.entity_id == str(prod_id),
        )
    )
    assert audit is not None

    # Can remove extra barcode, but CANNOT remove the last remaining barcode
    assert (
        client.delete(
            f"/api/products/{prod_id}/barcodes/{linked_bc_id}",
            headers=mgr_h,
        ).status_code
        == 200
    )
    remaining = db_session.scalars(
        select(ProductBarcode).where(ProductBarcode.product_id == prod_id)
    ).all()
    assert len(remaining) == 1
    assert (
        client.delete(
            f"/api/products/{prod_id}/barcodes/{remaining[0].id}",
            headers=mgr_h,
        ).status_code
        == 400
    )
