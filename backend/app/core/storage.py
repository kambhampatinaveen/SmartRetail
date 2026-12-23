"""Image storage abstraction with Supabase Storage backend (via REST API + httpx).

Database remains Aiven PostgreSQL — Supabase is used ONLY for product image storage.
All uploads and deletes happen strictly through the FastAPI backend; the secret
service-role key is NEVER sent to the frontend or printed in logs.

Validation rules for product images:
- Allowed MIME types: JPG/JPEG, PNG, WEBP only (magic-byte verified).
- Maximum size: 5 MB per image.
- Unique UUID filenames so files never collide.
"""

from __future__ import annotations

import io
import logging
import uuid
from pathlib import Path
from typing import Optional

import httpx
from fastapi import HTTPException, UploadFile, status
from PIL import Image, ImageOps

from app.core.config import settings

logger = logging.getLogger(__name__)

MAX_PRODUCT_IMAGES = 3
MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB
TARGET_IMAGE_SIZE = 800  # Exact 800x800 square with white padding

ALLOWED_IMAGE_TYPES: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


def _supabase_url() -> str:
    return (settings.SUPABASE_URL or "").strip().rstrip("/")


def _supabase_key() -> str:
    return (settings.SUPABASE_SECRET_KEY or settings.SUPABASE_SERVICE_ROLE_KEY or "").strip()


def _supabase_bucket() -> str:
    return (settings.SUPABASE_BUCKET or settings.SUPABASE_STORAGE_BUCKET or "product-images").strip()


def is_supabase_configured() -> bool:
    return bool(_supabase_url() and _supabase_key() and _supabase_bucket())


def _looks_like_image(data: bytes, content_type: str) -> bool:
    """Magic-byte verification to guard against spoofed MIME headers."""
    if content_type == "image/jpeg":
        return data.startswith(b"\xff\xd8\xff")
    if content_type == "image/png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if content_type == "image/webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


async def validate_image_upload(file: UploadFile) -> tuple[bytes, str, str]:
    """Validate MIME type, size (<=5 MB), and magic bytes. Returns (data, content_type, ext)."""
    content_type = (file.content_type or "").lower().strip()
    if content_type == "image/jpg":
        content_type = "image/jpeg"

    if content_type not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only JPG, PNG, and WEBP images are allowed.",
        )

    data = await file.read(MAX_IMAGE_SIZE_BYTES + 1)
    if not data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded image file is empty.",
        )
    if len(data) > MAX_IMAGE_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Image exceeds the maximum size limit of 5 MB.",
        )
    if not _looks_like_image(data, content_type):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file content does not match a valid JPG, PNG, or WEBP image.",
        )
    return data, content_type, ALLOWED_IMAGE_TYPES[content_type]


def process_image_to_square(data: bytes, content_type: str) -> bytes:
    """Fit any JPG/PNG/WEBP image into an exact 800x800 white square without cropping or stretching."""
    try:
        with Image.open(io.BytesIO(data)) as raw_img:
            img = ImageOps.exif_transpose(raw_img)
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                rgba = img.convert("RGBA")
                bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[3])
                img = bg.convert("RGB")
            elif img.mode != "RGB":
                img = img.convert("RGB")

            w, h = img.size
            if w <= 0 or h <= 0:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Uploaded image has invalid dimensions.",
                )

            scale = min(TARGET_IMAGE_SIZE / w, TARGET_IMAGE_SIZE / h)
            new_w = max(1, min(TARGET_IMAGE_SIZE, round(w * scale)))
            new_h = max(1, min(TARGET_IMAGE_SIZE, round(h * scale)))
            resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)

            canvas = Image.new("RGB", (TARGET_IMAGE_SIZE, TARGET_IMAGE_SIZE), (255, 255, 255))
            offset_x = (TARGET_IMAGE_SIZE - new_w) // 2
            offset_y = (TARGET_IMAGE_SIZE - new_h) // 2
            canvas.paste(resized, (offset_x, offset_y))

            out = io.BytesIO()
            if content_type == "image/png":
                canvas.save(out, format="PNG", optimize=True)
            elif content_type == "image/webp":
                canvas.save(out, format="WEBP", quality=80, method=6)
            else:
                canvas.save(out, format="JPEG", quality=80, optimize=True)
            return out.getvalue()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Could not read or process the uploaded image file.",
        ) from exc


class SupabaseStorageBackend:
    """Uploads and deletes product images in a public Supabase Storage bucket."""

    def __init__(self) -> None:
        self._bucket_ensured = False

    def _base_url(self) -> str:
        return _supabase_url()

    def _bucket(self) -> str:
        return _supabase_bucket()

    def _headers(self, content_type: Optional[str] = None) -> dict[str, str]:
        key = _supabase_key()
        hdrs = {
            "apikey": key,
        }
        # Legacy JWT service_role keys require Authorization: Bearer <jwt>.
        # New `sb_secret_...` keys authenticate via the `apikey` header.
        if key.startswith("eyJ"):
            hdrs["Authorization"] = f"Bearer {key}"
        if content_type:
            hdrs["Content-Type"] = content_type
        return hdrs

    def ensure_bucket_exists(self) -> None:
        """Idempotently ensure the public `product-images` bucket exists in Supabase."""
        if not is_supabase_configured() or self._bucket_ensured:
            return
        bucket = self._bucket()
        base = self._base_url()
        try:
            with httpx.Client(timeout=10.0) as client:
                r = client.get(f"{base}/storage/v1/bucket/{bucket}", headers=self._headers())
                if r.status_code == 200:
                    self._bucket_ensured = True
                    return
                if r.status_code in (400, 404):
                    create_r = client.post(
                        f"{base}/storage/v1/bucket",
                        headers=self._headers("application/json"),
                        json={
                            "id": bucket,
                            "name": bucket,
                            "public": True,
                            "file_size_limit": MAX_IMAGE_SIZE_BYTES,
                            "allowed_mime_types": list(ALLOWED_IMAGE_TYPES.keys()),
                        },
                    )
                    if create_r.status_code in (200, 201, 409):
                        self._bucket_ensured = True
                        logger.info("[supabase_storage] Bucket '%s' ready (public).", bucket)
                        return
                    logger.warning(
                        "[supabase_storage] Could not create bucket '%s': HTTP %s",
                        bucket,
                        create_r.status_code,
                    )
        except Exception as exc:
            logger.warning("[supabase_storage] Bucket check failed: %s", type(exc).__name__)

    async def save_image_with_path(
        self,
        file: UploadFile,
        folder: str = "products",
    ) -> tuple[str, str]:
        """Validate, pad to 800x800 white square, and upload to Supabase Storage."""
        data, content_type, ext = await validate_image_upload(file)
        data = process_image_to_square(data, content_type)
        if not is_supabase_configured():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Supabase Storage is not configured yet. Add SUPABASE_URL, "
                    "SUPABASE_SECRET_KEY, and SUPABASE_BUCKET to backend/.env and restart the backend."
                ),
            )

        self.ensure_bucket_exists()
        safe_folder = folder.strip("/").replace("..", "")
        object_path = (
            f"{safe_folder}/{uuid.uuid4().hex}{ext}"
            if safe_folder
            else f"{uuid.uuid4().hex}{ext}"
        )
        bucket = self._bucket()
        base = self._base_url()
        upload_url = f"{base}/storage/v1/object/{bucket}/{object_path}"

        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                hdrs = self._headers(content_type)
                hdrs["x-upsert"] = "false"
                resp = await client.post(upload_url, headers=hdrs, content=data)
                if resp.status_code not in (200, 201):
                    logger.error(
                        "[supabase_storage] Upload failed (HTTP %s) for %s",
                        resp.status_code,
                        object_path,
                    )
                    raise HTTPException(
                        status_code=status.HTTP_502_BAD_GATEWAY,
                        detail="Failed to upload image to Supabase Storage.",
                    )
        except HTTPException:
            raise
        except Exception as exc:
            logger.error("[supabase_storage] Upload error: %s", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Could not reach Supabase Storage.",
            ) from exc

        public_url = f"{base}/storage/v1/object/public/{bucket}/{object_path}"
        return public_url, object_path

    async def save_image(self, file: UploadFile, folder: str = "products") -> str:
        """Backwards-compatible helper returning only the public URL."""
        url, _ = await self.save_image_with_path(file, folder=folder)
        return url

    def delete_object(self, image_path: Optional[str]) -> None:
        """Delete an object from Supabase Storage by its `image_path` (safe, non-fatal)."""
        if not image_path:
            return
        if image_path.startswith("/uploads/"):
            self._delete_local(image_path)
            return
        if not is_supabase_configured():
            return

        bucket = self._bucket()
        base = self._base_url()
        clean_path = image_path.lstrip("/").replace("..", "")
        try:
            with httpx.Client(timeout=10.0) as client:
                resp = client.delete(
                    f"{base}/storage/v1/object/{bucket}/{clean_path}",
                    headers=self._headers(),
                )
                if resp.status_code not in (200, 204, 404):
                    logger.warning(
                        "[supabase_storage] Delete returned HTTP %s for %s",
                        resp.status_code,
                        clean_path,
                    )
        except Exception as exc:
            logger.warning("[supabase_storage] Delete failed for %s: %s", clean_path, type(exc).__name__)

    def delete_image(self, url: str) -> None:
        """Delete by public URL (handles both Supabase public URLs and legacy local /uploads/)."""
        if not url:
            return
        if url.startswith("/uploads/"):
            self._delete_local(url)
            return
        marker = f"/storage/v1/object/public/{self._bucket()}/"
        if marker in url:
            obj_path = url.split(marker, 1)[1]
            self.delete_object(obj_path)

    @staticmethod
    def _delete_local(url: str) -> None:
        base_dir = Path(settings.UPLOAD_DIR).resolve()
        rel_path = url[len("/uploads/") :]
        target = (base_dir / rel_path).resolve()
        if base_dir in target.parents and target.is_file():
            target.unlink(missing_ok=True)


_storage_backend = SupabaseStorageBackend()


def get_storage() -> SupabaseStorageBackend:
    """Return the active Supabase Storage backend."""
    return _storage_backend
