"""Tests for Supabase Storage multi-image product support (0, 1, 3 images, validation, cleanup, perms)."""

from __future__ import annotations

import io
from decimal import Decimal
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.bootstrap import get_default_shop
from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.core.storage import TARGET_IMAGE_SIZE, process_image_to_square
from app.models.catalog import Category, Product, ProductImage
from app.models.enums import UserRole
from app.models.user import User


def _make_image_bytes(fmt: str, size: tuple[int, int] = (200, 100), color=(220, 40, 40), mode="RGB") -> bytes:
    buf = io.BytesIO()
    Image.new(mode, size, color).save(buf, format=fmt)
    return buf.getvalue()


_VALID_PNG = _make_image_bytes("PNG", (200, 100), (20, 120, 220), "RGB")
_VALID_JPG = _make_image_bytes("JPEG", (300, 600), (220, 60, 40), "RGB")
_VALID_WEBP = _make_image_bytes("WEBP", (400, 200), (40, 180, 90), "RGB")
_VALID_GIF = b"GIF89a" + b"\x00" * 32


def _auth(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user.id, user.role.value)}"}


def _make_user(db: Session, shop_id: int | None, role: UserRole, email: str) -> User:
    u = User(
        full_name=f"Img {role.value}",
        email=email,
        phone="9876543210",
        password_hash=hash_password("Pass@123"),
        role=role,
        shop_id=shop_id,
        is_active=True,
        must_change_password=False,
    )
    db.add(u)
    db.flush()
    return u


def _get_cat(db: Session, shop_id: int) -> Category:
    cat = db.scalar(select(Category).where(Category.shop_id == shop_id).limit(1))
    if cat is None:
        cat = Category(shop_id=shop_id, name="ImgCat", slug="img-cat", is_active=True)
        db.add(cat)
        db.flush()
    return cat


def _product_payload(cat_id: int, name: str, barcode: str, images=None) -> dict:
    body = {
        "name": name,
        "barcode": barcode,
        "category_id": cat_id,
        "price": "99.00",
        "purchase_price": "60.00",
        "min_stock": 5,
        "initial_stock": 10,
        "unit": "unit",
    }
    if images is not None:
        body["images"] = images
    return body


def test_create_products_with_0_1_and_3_images_and_public_gallery(
    client: TestClient, db_session: Session
) -> None:
    shop = get_default_shop(db_session)
    mgr = _make_user(db_session, shop.id, UserRole.MANAGER, "img_mgr@test.com")
    emp = _make_user(db_session, shop.id, UserRole.EMPLOYEE, "img_emp@test.com")
    cat = _get_cat(db_session, shop.id)

    # 0 images (optional)
    r0 = client.post(
        "/api/products",
        json=_product_payload(cat.id, "Zero Img Product", "990000000001", images=[]),
        headers=_auth(emp),
    )
    assert r0.status_code == 201
    p0 = r0.json()
    assert p0["image_url"] is None
    assert p0["images"] == []

    # 1 image
    img1 = {"image_url": "https://proj.supabase.co/storage/v1/object/public/product-images/products/1/a.jpg", "image_path": "products/1/a.jpg"}
    r1 = client.post(
        "/api/products",
        json=_product_payload(cat.id, "One Img Product", "990000000002", images=[img1]),
        headers=_auth(emp),
    )
    assert r1.status_code == 201
    p1 = r1.json()
    assert p1["image_url"] == img1["image_url"]
    assert len(p1["images"]) == 1
    assert p1["images"][0]["position"] == 0

    # 3 images
    imgs3 = [
        {"image_url": "https://proj.supabase.co/storage/v1/object/public/product-images/products/1/1.jpg", "image_path": "products/1/1.jpg"},
        {"image_url": "https://proj.supabase.co/storage/v1/object/public/product-images/products/1/2.png", "image_path": "products/1/2.png"},
        {"image_url": "https://proj.supabase.co/storage/v1/object/public/product-images/products/1/3.webp", "image_path": "products/1/3.webp"},
    ]
    r3 = client.post(
        "/api/products",
        json=_product_payload(cat.id, "Three Img Product", "990000000003", images=imgs3),
        headers=_auth(mgr),
    )
    assert r3.status_code == 201
    p3 = r3.json()
    assert p3["image_url"] == imgs3[0]["image_url"]
    assert [i["position"] for i in p3["images"]] == [0, 1, 2]

    # Public detail shows main + all 3 images, NO internal image_path leaked
    pub = client.get(f"/api/store/products/{p3['id']}")
    assert pub.status_code == 200
    pub_body = pub.json()
    assert pub_body["image_url"] == imgs3[0]["image_url"]
    assert len(pub_body["images"]) == 3
    for pi in pub_body["images"]:
        assert "image_path" not in pi

    # Edit: remove image 1, promote image 2 -> deletes removed file from Supabase!
    with patch("app.core.storage.SupabaseStorageBackend.delete_object") as mock_del:
        upd = client.put(
            f"/api/products/{p3['id']}",
            json={"images": [imgs3[1], imgs3[2]]},
            headers=_auth(mgr),
        )
        assert upd.status_code == 200
        assert upd.json()["image_url"] == imgs3[1]["image_url"]
        assert len(upd.json()["images"]) == 2
        mock_del.assert_called_once_with("products/1/1.jpg")

    # Delete single image via dedicated endpoint -> promotes remaining image to pos 0
    rem_id = upd.json()["images"][0]["id"]
    with patch("app.core.storage.SupabaseStorageBackend.delete_object") as mock_del2:
        del_r = client.delete(
            f"/api/products/{p3['id']}/images/{rem_id}",
            headers=_auth(mgr),
        )
        assert del_r.status_code == 200
        assert del_r.json()["image_url"] == imgs3[2]["image_url"]
        assert len(del_r.json()["images"]) == 1
        assert del_r.json()["images"][0]["position"] == 0
        mock_del2.assert_called_once_with("products/1/2.png")

    # Reject 4 images
    imgs4 = imgs3 + [{"image_url": "https://x/4.jpg", "image_path": "products/1/4.jpg"}]
    r4 = client.post(
        "/api/products",
        json=_product_payload(cat.id, "Too Many", "990000000004", images=imgs4),
        headers=_auth(mgr),
    )
    assert r4.status_code == 422


def test_upload_validation_permissions_and_orphan_cleanup(
    client: TestClient, db_session: Session
) -> None:
    shop = get_default_shop(db_session)
    emp = _make_user(db_session, shop.id, UserRole.EMPLOYEE, "upl_emp@test.com")
    cust = _make_user(db_session, None, UserRole.CUSTOMER, "upl_cust@test.com")
    cat = _get_cat(db_session, shop.id)

    # Customer cannot upload or delete images
    assert (
        client.post(
            "/api/products/upload-image",
            files={"file": ("a.png", io.BytesIO(_VALID_PNG), "image/png")},
            headers=_auth(cust),
        ).status_code
        == 403
    )
    assert (
        client.delete(
            "/api/products/uploaded-image",
            params={"image_path": f"products/{shop.id}/x.png"},
            headers=_auth(cust),
        ).status_code
        == 403
    )

    # Unconfigured Supabase returns clean 503
    with (
        patch.object(settings, "SUPABASE_URL", ""),
        patch.object(settings, "SUPABASE_SERVICE_ROLE_KEY", ""),
    ):
        unconf = client.post(
            "/api/products/upload-image",
            files={"file": ("a.png", io.BytesIO(_VALID_PNG), "image/png")},
            headers=_auth(emp),
        )
        assert unconf.status_code == 503

    # Reject GIF, spoofed MIME, oversize > 5MB, and > 3 files
    assert (
        client.post(
            "/api/products/upload-image",
            files={"file": ("a.gif", io.BytesIO(_VALID_GIF), "image/gif")},
            headers=_auth(emp),
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/products/upload-image",
            files={"file": ("fake.png", io.BytesIO(b"not-an-image"), "image/png")},
            headers=_auth(emp),
        ).status_code
        == 400
    )
    big = _VALID_PNG + b"\x00" * (5 * 1024 * 1024 + 10)
    assert (
        client.post(
            "/api/products/upload-image",
            files={"file": ("big.png", io.BytesIO(big), "image/png")},
            headers=_auth(emp),
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/products/upload-images",
            files=[("files", (f"{i}.png", io.BytesIO(_VALID_PNG), "image/png")) for i in range(4)],
            headers=_auth(emp),
        ).status_code
        == 400
    )

    # Valid upload calls Supabase, converts to exact 800x800, and returns public URL + unique path
    captured_bytes: list[bytes] = []

    async def _fake_post(*args, **kwargs):
        captured_bytes.append(kwargs["content"])
        return MagicMock(status_code=200)

    with (
        patch.object(settings, "SUPABASE_URL", "https://demo.supabase.co"),
        patch.object(settings, "SUPABASE_SERVICE_ROLE_KEY", "fake-service-role"),
        patch.object(settings, "SUPABASE_STORAGE_BUCKET", "product-images"),
        patch("app.core.storage.SupabaseStorageBackend.ensure_bucket_exists"),
        patch("httpx.AsyncClient.post", side_effect=_fake_post),
    ):
        ok_jpg = client.post(
            "/api/products/upload-image",
            files={"file": ("item.jpg", io.BytesIO(_VALID_JPG), "image/jpeg")},
            headers=_auth(emp),
        )
        assert ok_jpg.status_code == 200
        assert ok_jpg.json()["image_path"].startswith(f"products/{shop.id}/")
        assert ok_jpg.json()["image_url"].startswith(
            "https://demo.supabase.co/storage/v1/object/public/product-images/products/"
        )

        ok_webp = client.post(
            "/api/products/upload-image",
            files={"file": ("item.webp", io.BytesIO(_VALID_WEBP), "image/webp")},
            headers=_auth(emp),
        )
        assert ok_webp.status_code == 200

    assert len(captured_bytes) == 2
    for payload_bytes in captured_bytes:
        with Image.open(io.BytesIO(payload_bytes)) as img:
            assert img.size == (TARGET_IMAGE_SIZE, TARGET_IMAGE_SIZE)

    # Portrait (300x600) padded on left/right with pure white, no cropping
    with Image.open(io.BytesIO(captured_bytes[0])) as portrait:
        assert portrait.getpixel((5, 400))[0] > 245
        assert portrait.getpixel((795, 400))[0] > 245
        assert portrait.getpixel((400, 400))[0] > 180

    # Transparent RGBA PNG flattened onto white 800x800 square
    rgba_bytes = _make_image_bytes("PNG", (1000, 500), (0, 0, 255, 180), "RGBA")
    out_rgba = process_image_to_square(rgba_bytes, "image/png")
    with Image.open(io.BytesIO(out_rgba)) as sq:
        assert sq.size == (800, 800)
        assert sq.getpixel((400, 5)) == (255, 255, 255)
        assert sq.getpixel((400, 795)) == (255, 255, 255)
        center = sq.getpixel((400, 400))
        assert center[2] > center[0] and center[2] > center[1]

    # Orphan cleanup when product create fails (duplicate barcode conflict)
    client.post(
        "/api/products",
        json=_product_payload(cat.id, "Dup First", "990000009999"),
        headers=_auth(emp),
    )
    with patch("app.core.storage.SupabaseStorageBackend.delete_object") as mock_cleanup:
        dup_r = client.post(
            "/api/products",
            json=_product_payload(
                cat.id,
                "Dup Second",
                "990000009999",
                images=[{"image_url": "https://demo.supabase.co/x.png", "image_path": f"products/{shop.id}/orphan.png"}],
            ),
            headers=_auth(emp),
        )
        assert dup_r.status_code == 409
        mock_cleanup.assert_called_once_with(f"products/{shop.id}/orphan.png")
