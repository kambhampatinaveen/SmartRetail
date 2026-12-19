"""Comprehensive tests for Product Catalog, unified barcode lookup, and CSV/XLSX import.

All external HTTP calls are mocked — NO real internet requests are made.
"""

from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.bootstrap import ensure_default_categories, get_default_shop
from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.models.catalog import BarcodeLookupCache, CatalogProduct, Category, Product
from app.models.enums import CatalogSource, ProductStatus, UserRole
from app.models.user import User
from app.services.barcode_lookup import (
    OpenFoodFactsProvider,
    OpenLibraryProvider,
    ProviderResult,
    lookup_barcode_unified,
)


def _headers(db: Session, role: UserRole, email: str) -> dict[str, str]:
    if role == UserRole.MANAGER:
        mgr = db.scalar(select(User).where(User.email == settings.DEFAULT_MANAGER_EMAIL.lower()))
        assert mgr is not None
        return {"Authorization": f"Bearer {create_access_token(mgr.id, mgr.role.value)}"}
    shop = get_default_shop(db)
    user = User(
        full_name=f"Test {role.value}",
        email=email,
        phone="9876543210",
        password_hash=hash_password("Password123"),
        role=role,
        shop_id=None if role == UserRole.CUSTOMER else shop.id,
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


class _FakeProvider:
    def __init__(
        self,
        name: str,
        supports_prefix: str | None = None,
        result: ProviderResult | None = None,
    ) -> None:
        self.name = name
        self.supports_prefix = supports_prefix
        self.result = result or ProviderResult(provider=name, found=False)
        self.calls = 0

    def supports(self, barcode: str) -> bool:
        if self.supports_prefix is not None:
            return barcode.startswith(self.supports_prefix)
        return not barcode.startswith(("978", "979"))

    def fetch(self, barcode: str, timeout_seconds: float) -> ProviderResult:
        self.calls += 1
        return self.result


def test_lookup_order_shop_over_catalog_over_external(
    client: TestClient, db_session: Session
) -> None:
    shop = get_default_shop(db_session)
    mgr_h = _headers(db_session, UserRole.MANAGER, "")
    cat = _cat(db_session, "Snacks")

    bc = "2099000000018"  # valid EAN-13
    fake_ext = _FakeProvider(
        "open_food_facts",
        result=ProviderResult(
            provider="open_food_facts",
            found=True,
            payload={
                "name": "External Chips",
                "brand": "ExtBrand",
                "size_label": "40 g",
                "category_hint": "snacks chips",
                "image_url": "https://example.com/ext.jpg",
                "description": None,
                "suggested_price": None,
                "is_isbn": False,
            },
        ),
    )

    # 1. Not in shop or catalog -> external called
    res_ext = lookup_barcode_unified(db_session, shop.id, bc, providers=[fake_ext])
    assert res_ext.source == "external"
    assert res_ext.external_product is not None
    assert res_ext.external_product.unverified is True
    assert res_ext.external_product.suggested_category_name == "Snacks"
    assert fake_ext.calls == 1

    # 2. Second lookup hits cache -> external NOT called again
    res_cached = lookup_barcode_unified(db_session, shop.id, bc, providers=[fake_ext])
    assert res_cached.source == "external"
    assert fake_ext.calls == 1

    # 3. Insert into local catalog -> catalog wins over external (even with uncached provider)
    fresh_ext = _FakeProvider(
        "open_food_facts",
        result=ProviderResult(provider="open_food_facts", found=True, payload={"name": "Nope"}),
    )
    entry = CatalogProduct(
        barcode=bc,
        name="Catalog Chips",
        brand="CatBrand",
        size_label="50 g",
        suggested_category_id=cat.id,
        source=CatalogSource.IMPORT,
        is_verified=False,
    )
    db_session.add(entry)
    db_session.flush()

    res_cat = lookup_barcode_unified(db_session, shop.id, bc, providers=[fresh_ext])
    assert res_cat.source == "catalog"
    assert res_cat.catalog_product is not None
    assert res_cat.catalog_product.name == "Catalog Chips"
    assert fresh_ext.calls == 0

    # 4. Add to shop -> shop wins over catalog
    created = client.post(
        "/api/products",
        json={
            "name": "My Shop Chips",
            "barcode": bc,
            "category_id": cat.id,
            "price": "30.00",
            "purchase_price": "20.00",
            "min_stock": 5,
            "initial_stock": 20,
            "catalog_product_id": entry.id,
            "lookup_source": "catalog",
        },
        headers=mgr_h,
    )
    assert created.status_code == 201, created.text
    prod_id = created.json()["id"]
    assert created.json()["catalog_product_id"] == entry.id

    res_shop = lookup_barcode_unified(db_session, shop.id, f"  {bc}\r\n", providers=[fresh_ext])
    assert res_shop.source == "shop"
    assert res_shop.shop_product is not None
    assert res_shop.shop_product.name == "My Shop Chips"

    # Editing shop product must NOT alter the catalog entry
    upd = client.put(
        f"/api/products/{prod_id}",
        json={"name": "Renamed Shop Chips", "price": "35.00"},
        headers=mgr_h,
    )
    assert upd.status_code == 200
    db_session.refresh(entry)
    assert entry.name == "Catalog Chips"

    # Duplicate creation blocked (active)
    dup = client.post(
        "/api/products",
        json={
            "name": "Duplicate Chips",
            "barcode": bc,
            "category_id": cat.id,
            "price": "30.00",
            "purchase_price": "20.00",
            "min_stock": 5,
            "initial_stock": 5,
        },
        headers=mgr_h,
    )
    assert dup.status_code == 409
    assert "My Shop Chips" in dup.json()["detail"] or "Renamed Shop Chips" in dup.json()["detail"]

    # Move to past -> lookup still returns source='shop' with status='past'
    client.delete(f"/api/products/{prod_id}", headers=mgr_h)
    res_past = lookup_barcode_unified(db_session, shop.id, bc, providers=[fresh_ext])
    assert res_past.source == "shop"
    assert res_past.shop_product is not None
    assert res_past.shop_product.status == ProductStatus.PAST


def test_external_errors_and_miss_cache_ttl(db_session: Session) -> None:
    shop = get_default_shop(db_session)
    bc_err = "2099000000025"
    bc_miss = "2099000000032"

    # Transient timeout/429 returns not_found gracefully without crashing or caching
    err_prov = _FakeProvider(
        "open_food_facts",
        result=ProviderResult(provider="open_food_facts", found=False, transient_error=True),
    )
    res = lookup_barcode_unified(db_session, shop.id, bc_err, providers=[err_prov])
    assert res.source == "not_found"
    assert db_session.scalar(
        select(BarcodeLookupCache).where(BarcodeLookupCache.barcode == bc_err)
    ) is None

    # Regular miss IS cached for 24h (not re-fetched within 23h, re-fetched after 25h)
    miss_prov = _FakeProvider(
        "open_food_facts",
        result=ProviderResult(provider="open_food_facts", found=False, transient_error=False),
    )
    t0 = datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)
    r1 = lookup_barcode_unified(db_session, shop.id, bc_miss, now=t0, providers=[miss_prov])
    assert r1.source == "not_found"
    assert miss_prov.calls == 1

    lookup_barcode_unified(
        db_session, shop.id, bc_miss, now=t0 + timedelta(hours=23), providers=[miss_prov]
    )
    assert miss_prov.calls == 1

    lookup_barcode_unified(
        db_session, shop.id, bc_miss, now=t0 + timedelta(hours=25), providers=[miss_prov]
    )
    assert miss_prov.calls == 2


def test_provider_routing_and_http_mocks() -> None:
    off = OpenFoodFactsProvider()
    ol = OpenLibraryProvider()

    assert ol.supports("9780143127741") is True
    assert off.supports("9780143127741") is False
    assert off.supports("8901491200018") is True
    assert ol.supports("8901491200018") is False

    mock_client = MagicMock()
    mock_client.__enter__.return_value = mock_client
    mock_client.get.return_value = MagicMock(
        status_code=200,
        json=lambda: {
            "status": 1,
            "product": {
                "product_name": "Mock Soda",
                "brands": "FizzCo, Other",
                "quantity": "300 ml",
                "categories": "beverages, drinks",
            },
        },
    )
    with patch("app.services.barcode_lookup.httpx.Client", return_value=mock_client):
        out = off.fetch("8901491200018", 3.0)
        assert out.found is True
        assert out.payload is not None
        assert out.payload["name"] == "Mock Soda"
        assert out.payload["brand"] == "FizzCo"

    # Rate limit (429) & timeout handled cleanly
    mock_client.get.return_value = MagicMock(status_code=429)
    with patch("app.services.barcode_lookup.httpx.Client", return_value=mock_client):
        out_429 = off.fetch("8901491200018", 3.0)
        assert out_429.found is False and out_429.transient_error is True

    mock_client.get.side_effect = httpx.TimeoutException("timed out")
    with patch("app.services.barcode_lookup.httpx.Client", return_value=mock_client):
        out_to = ol.fetch("9780143127741", 3.0)
        assert out_to.found is False and out_to.transient_error is True


def test_manual_and_external_save_creates_catalog_entry(
    client: TestClient, db_session: Session
) -> None:
    emp_h = _headers(db_session, UserRole.EMPLOYEE, "cat.emp@example.com")
    cat = _cat(db_session, "Groceries")

    bc_manual = "2099000000049"
    r_manual = client.post(
        "/api/products",
        json={
            "name": "Local Homemade Jam",
            "barcode": bc_manual,
            "brand": "SaiKitchen",
            "size_label": "250 g",
            "category_id": cat.id,
            "price": "120.00",
            "purchase_price": "80.00",
            "min_stock": 5,
            "initial_stock": 10,
            "lookup_source": "not_found",
        },
        headers=emp_h,
    )
    assert r_manual.status_code == 201, r_manual.text
    c_manual = db_session.scalar(
        select(CatalogProduct).where(CatalogProduct.barcode == bc_manual)
    )
    assert c_manual is not None
    assert c_manual.source == CatalogSource.MANUAL
    assert c_manual.is_verified is True
    assert c_manual.brand == "SaiKitchen"

    # Optional no-barcode product also works cleanly
    r_nobc = client.post(
        "/api/products",
        json={
            "name": "Loose Jaggery Block",
            "no_barcode": True,
            "category_id": cat.id,
            "price": "60.00",
            "purchase_price": "40.00",
            "min_stock": 3,
            "initial_stock": 15,
        },
        headers=emp_h,
    )
    assert r_nobc.status_code == 201, r_nobc.text
    assert r_nobc.json()["barcode"] is None


def test_catalog_import_idempotent_validation_and_permissions(
    client: TestClient, db_session: Session
) -> None:
    mgr_h = _headers(db_session, UserRole.MANAGER, "")
    emp_h = _headers(db_session, UserRole.EMPLOYEE, "cat.imp.emp@example.com")
    cust_h = _headers(db_session, UserRole.CUSTOMER, "cat.imp.cust@example.com")

    csv_content = (
        "barcode,name,brand,category,size,suggested_price\n"
        "2088000000012,Test Import Biscuits,GoodCo,Snacks,100 g,25.00\n"
        "2088000000012,Duplicate Biscuits,GoodCo,Snacks,100 g,25.00\n"  # duplicate in file
        "2088000000099,Bad Check Digit Item,WarnCo,Groceries,1 kg,90.00\n"  # invalid check digit -> warning, still imported
        ",Missing Barcode Row,X,Snacks,10 g,5.00\n"  # invalid
        "2088000000029,,X,Snacks,10 g,5.00\n"  # invalid
    ).encode("utf-8")

    # Employee & Customer blocked from import, edit, delete
    assert client.post(
        "/api/product-catalog/import",
        files={"file": ("test.csv", csv_content, "text/csv")},
        headers=emp_h,
    ).status_code == 403
    assert client.get("/api/product-catalog", headers=cust_h).status_code == 403
    assert client.get("/api/products/lookup-barcode/2088000000012", headers=cust_h).status_code == 403

    # Wrong extension rejected
    assert client.post(
        "/api/product-catalog/import",
        files={"file": ("bad.txt", b"hello", "text/plain")},
        headers=mgr_h,
    ).status_code == 400

    # Oversize rejected (>20 MB)
    big = b"barcode,name\n" + (b"a" * (20 * 1024 * 1024 + 10))
    assert client.post(
        "/api/product-catalog/import",
        files={"file": ("big.csv", big, "text/csv")},
        headers=mgr_h,
    ).status_code == 413

    # First import
    r1 = client.post(
        "/api/product-catalog/import",
        files={"file": ("test.csv", csv_content, "text/csv")},
        headers=mgr_h,
    )
    assert r1.status_code == 200, r1.text
    s1 = r1.json()
    assert s1["inserted"] == 2
    assert s1["invalid"] == 2
    assert s1["warnings"] >= 1
    assert "Missing barcode" in s1["error_csv"]

    # Second import is idempotent (0 inserted, 0 updated)
    r2 = client.post(
        "/api/product-catalog/import",
        files={"file": ("test.csv", csv_content, "text/csv")},
        headers=mgr_h,
    )
    assert r2.status_code == 200
    assert r2.json()["inserted"] == 0
    assert r2.json()["updated"] == 0

    # Manager edits entry -> marks is_verified=True
    entry = db_session.scalar(
        select(CatalogProduct).where(CatalogProduct.barcode == "2088000000012")
    )
    assert entry is not None
    assert client.put(
        f"/api/product-catalog/{entry.id}",
        json={"name": "Manager Verified Biscuits"},
        headers=mgr_h,
    ).status_code == 200

    # Employee cannot edit or delete catalog entries
    assert client.put(
        f"/api/product-catalog/{entry.id}",
        json={"name": "Hack"},
        headers=emp_h,
    ).status_code == 403
    assert client.delete(
        f"/api/product-catalog/{entry.id}",
        headers=emp_h,
    ).status_code == 403

    # Re-importing without overwrite_verified preserves Manager's edit
    upd_csv = b"barcode,name\n2088000000012,Overwritten Name\n"
    r3 = client.post(
        "/api/product-catalog/import",
        files={"file": ("u.csv", upd_csv, "text/csv")},
        headers=mgr_h,
    )
    assert r3.status_code == 200
    db_session.refresh(entry)
    assert entry.name == "Manager Verified Biscuits"

    # With overwrite_verified=true it DOES update
    r4 = client.post(
        "/api/product-catalog/import",
        files={"file": ("u.csv", upd_csv, "text/csv")},
        data={"overwrite_verified": "true"},
        headers=mgr_h,
    )
    assert r4.status_code == 200
    db_session.refresh(entry)
    assert entry.name == "Overwritten Name"

    # Search & pagination & status filter work for employee
    lst = client.get(
        "/api/product-catalog?search=GoodCo&shop_status=not_stocked&page=1&page_size=10",
        headers=emp_h,
    )
    assert lst.status_code == 200
    assert any(i["barcode"] == "2088000000012" for i in lst.json()["items"])

    # Delete catalog entry succeeds for manager without breaking shop
    assert client.delete(f"/api/product-catalog/{entry.id}", headers=mgr_h).status_code == 200
