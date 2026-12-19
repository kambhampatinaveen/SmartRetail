"""Image storage abstraction.

Currently stores files locally under `backend/uploads/` and returns public
relative URLs served by FastAPI's StaticFiles mount. To migrate to Cloudflare
R2 later, add an R2 implementation of `StorageBackend` and swap `get_storage()`.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Protocol

from fastapi import HTTPException, UploadFile, status

from app.core.config import settings

ALLOWED_IMAGE_TYPES: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}


def _looks_like_image(data: bytes, content_type: str) -> bool:
    """Basic magic-byte verification to guard against spoofed MIME headers."""
    if content_type == "image/jpeg":
        return data.startswith(b"\xff\xd8\xff")
    if content_type == "image/png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if content_type == "image/gif":
        return data.startswith((b"GIF87a", b"GIF89a"))
    if content_type == "image/webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


class StorageBackend(Protocol):
    """Interface for image storage backends (local disk, Cloudflare R2, S3)."""

    async def save_image(self, file: UploadFile, folder: str = "products") -> str:
        """Persist an uploaded image and return its public URL."""
        ...

    def delete_image(self, url: str) -> None:
        """Remove an image by its public URL if supported."""
        ...


class LocalStorageBackend:
    """Stores uploaded images on the local filesystem inside `UPLOAD_DIR`."""

    def __init__(self, base_dir: Path | str) -> None:
        self.base_dir = Path(base_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    async def save_image(self, file: UploadFile, folder: str = "products") -> str:
        content_type = (file.content_type or "").lower()
        if content_type not in ALLOWED_IMAGE_TYPES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Only JPEG, PNG, WebP, or GIF images are allowed.",
            )

        data = await file.read(settings.MAX_UPLOAD_SIZE_BYTES + 1)
        if not data:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded file is empty.",
            )
        if len(data) > settings.MAX_UPLOAD_SIZE_BYTES:
            max_mb = settings.MAX_UPLOAD_SIZE_BYTES // (1024 * 1024)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Image exceeds the maximum size limit of {max_mb} MB.",
            )

        if not _looks_like_image(data, content_type):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded file content does not match a valid image format.",
            )

        safe_folder = folder.strip("/").replace("..", "")
        target_dir = (self.base_dir / safe_folder).resolve()
        if self.base_dir not in target_dir.parents and target_dir != self.base_dir:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid upload folder.",
            )
        target_dir.mkdir(parents=True, exist_ok=True)

        filename = f"{uuid.uuid4().hex}{ALLOWED_IMAGE_TYPES[content_type]}"
        destination = target_dir / filename
        destination.write_bytes(data)

        return f"/uploads/{safe_folder}/{filename}"

    def delete_image(self, url: str) -> None:
        prefix = "/uploads/"
        if not url.startswith(prefix):
            return
        rel_path = url[len(prefix) :]
        target = (self.base_dir / rel_path).resolve()
        if self.base_dir in target.parents and target.is_file():
            target.unlink(missing_ok=True)


_storage_backend = LocalStorageBackend(Path(settings.UPLOAD_DIR))


def get_storage() -> StorageBackend:
    """Return the active storage backend."""
    return _storage_backend
