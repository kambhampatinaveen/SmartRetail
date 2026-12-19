"""Server-side barcode image decoder using OpenCV preprocessing + zxing-cpp + OpenCV detector.

- Validates image format (JPEG/PNG), max 2 MB, max 2000 px longest side.
- OpenCV built-in BarcodeDetector handles EAN-8, EAN-13, UPC-A, UPC-E ONLY (NOT Code 128).
- zxing-cpp handles Code 128 (e.g. SR000076) as well as EAN/UPC/Code 39 on numpy images.
- Check-digit validation applies ONLY to numeric EAN-13, EAN-8, and UPC-A codes;
  alphanumeric Code 128 values pass through with exact characters (uppercased).
- Never logs raw image bytes.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from app.core.barcode import infer_barcode_type, normalize_barcode, verify_check_digit

logger = logging.getLogger(__name__)

MAX_IMAGE_BYTES = 2 * 1024 * 1024  # 2 MB
MAX_IMAGE_DIMENSION = 2000  # px
ALLOWED_SIGNATURES = (
    b"\xff\xd8\xff",  # JPEG
    b"\x89PNG\r\n\x1a\n",  # PNG
)


class BarcodeScannerError(Exception):
    """Validation or decoding error suitable for a 4xx response."""


class OpenCVUnavailableError(Exception):
    """Raised when neither OpenCV barcode nor zxing-cpp is available."""


@dataclass(frozen=True)
class DecodedBarcode:
    code: str
    barcode_type: str


def _load_cv2_and_numpy():
    try:
        import cv2  # type: ignore[import-not-found]
        import numpy as np  # type: ignore[import-not-found]
    except ImportError as exc:
        logger.warning("OpenCV/numpy not installed: %s", exc)
        raise OpenCVUnavailableError(
            "OpenCV barcode scanner is not available; use browser ZXing fallback."
        ) from exc
    return cv2, np


def _load_zxingcpp():
    try:
        import zxingcpp  # type: ignore[import-not-found]
        return zxingcpp
    except ImportError:
        return None


def _accept_candidate(raw_value: str, raw_type: str) -> DecodedBarcode | None:
    norm = normalize_barcode(raw_value)
    if not norm:
        return None
    btype = infer_barcode_type(norm, raw_type or None)
    # Strict check-digit verification ONLY for numeric 8/12/13-digit GTIN formats.
    is_gtin_type = btype in {"EAN-13", "EAN-8", "UPC-A"}
    if is_gtin_type and norm.isdigit() and len(norm) in {8, 12, 13}:
        if not verify_check_digit(norm, btype):
            return None
    return DecodedBarcode(code=norm, barcode_type=btype)


def _run_opencv_detector(detector, img) -> list[DecodedBarcode]:
    if detector is None:
        return []
    results: list[DecodedBarcode] = []
    try:
        ok, decoded_info, decoded_types, _ = detector.detectAndDecodeMulti(img)
        if ok and decoded_info:
            for idx, raw in enumerate(decoded_info):
                rtype = (
                    str(decoded_types[idx])
                    if decoded_types is not None and idx < len(decoded_types)
                    else ""
                )
                item = _accept_candidate(str(raw), rtype)
                if item is not None:
                    results.append(item)
            if results:
                return results
    except Exception:
        pass

    try:
        out = detector.detectAndDecode(img)
        if isinstance(out, tuple) and len(out) >= 2:
            if isinstance(out[0], str):
                raw_val = out[0]
                raw_type = str(out[1]) if len(out) >= 2 else ""
                item = _accept_candidate(raw_val, raw_type)
                if item is not None:
                    results.append(item)
            elif bool(out[0]) and len(out) >= 3 and out[1]:
                vals = out[1] if isinstance(out[1], (list, tuple)) else [out[1]]
                types = out[2] if isinstance(out[2], (list, tuple)) else [out[2]]
                for idx, val in enumerate(vals):
                    rtype = str(types[idx]) if idx < len(types) else ""
                    item = _accept_candidate(str(val), rtype)
                    if item is not None:
                        results.append(item)
    except Exception:
        pass
    return results


def _run_zxing_cpp(zxingcpp, img) -> list[DecodedBarcode]:
    if zxingcpp is None:
        return []
    results: list[DecodedBarcode] = []
    try:
        hits = zxingcpp.read_barcodes(img)
    except Exception:
        return []
    for hit in hits:
        text = getattr(hit, "text", "")
        fmt = str(getattr(hit, "format", "")).replace("BarcodeFormat.", "")
        item = _accept_candidate(text, fmt)
        if item is not None:
            results.append(item)
    return results


def decode_image(image_bytes: bytes) -> list[DecodedBarcode]:
    """Validate and decode barcodes (Code 128 + EAN/UPC) from JPEG/PNG bytes."""
    if not image_bytes:
        raise BarcodeScannerError("Image file is empty.")
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise BarcodeScannerError("Image exceeds the 2 MB maximum size limit.")
    if not any(image_bytes.startswith(sig) for sig in ALLOWED_SIGNATURES):
        raise BarcodeScannerError("Only JPEG and PNG images are supported.")

    cv2, np = _load_cv2_and_numpy()
    zxingcpp = _load_zxingcpp()
    cv_detector = cv2.barcode.BarcodeDetector() if hasattr(cv2, "barcode") else None

    if cv_detector is None and zxingcpp is None:
        raise OpenCVUnavailableError(
            "No server barcode decoder is available; use browser ZXing fallback."
        )

    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise BarcodeScannerError("Could not decode the uploaded image.")

    h, w = img.shape[:2]
    longest = max(h, w)
    if longest > MAX_IMAGE_DIMENSION:
        scale = MAX_IMAGE_DIMENSION / float(longest)
        img = cv2.resize(
            img,
            (max(1, int(w * scale)), max(1, int(h * scale))),
            interpolation=cv2.INTER_AREA,
        )

    def _pad(m):
        val = (255, 255, 255) if len(m.shape) == 3 else 255
        return cv2.copyMakeBorder(m, 32, 32, 32, 32, cv2.BORDER_CONSTANT, value=val)

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    kernel = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]])
    sharpened = cv2.filter2D(clahe, -1, kernel)
    blurred_orig = cv2.GaussianBlur(img, (3, 3), 0)
    blurred_gray = cv2.GaussianBlur(gray, (3, 3), 0)
    adaptive = cv2.adaptiveThreshold(
        clahe, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 9
    )

    candidates = [
        img,
        gray,
        sharpened,
        _pad(blurred_orig),
        _pad(blurred_gray),
        _pad(cv2.rotate(sharpened, cv2.ROTATE_90_CLOCKWISE)),
        _pad(adaptive),
        _pad(cv2.rotate(gray, cv2.ROTATE_90_COUNTERCLOCKWISE)),
    ]

    dedup: dict[str, DecodedBarcode] = {}

    # 1. Try OpenCV detector (fast for EAN/UPC) and zxing-cpp (supports Code 128 + EAN/UPC).
    for stage in candidates:
        for item in _run_opencv_detector(cv_detector, stage):
            dedup.setdefault(item.code, item)
        if dedup:
            break
        for item in _run_zxing_cpp(zxingcpp, stage):
            dedup.setdefault(item.code, item)
        if dedup:
            break

    return list(dedup.values())
