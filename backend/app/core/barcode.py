"""Shared barcode normalization, equivalence matching, and check-digit validation.

Barcodes are ALWAYS treated as text strings (never integers) so leading zeros
are preserved.
"""

from __future__ import annotations

import re

# Remove ASCII control characters (CR, LF, TAB, GS \x1d, RS, US, NUL, etc.)
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")
_WHITESPACE_RE = re.compile(r"\s+")
# Common AIM symbology identifier prefixes sent by some USB scanners (e.g. ]E0, ]C1)
_AIM_PREFIX_RE = re.compile(r"^\][A-Za-z][0-9]")


def normalize_barcode(raw: str | int | None) -> str:
    """Normalize any barcode input into a clean canonical string.

    - Converts to string (never numeric int math).
    - Strips ASCII control characters (CR, LF, TAB, GS, etc.) and whitespace.
    - Strips optional AIM symbology prefixes like ]E0 or ]C1.
    - Uppercases alphanumeric codes (Code 128 / Code 39).
    """
    if raw is None:
        return ""
    text = str(raw)
    text = _CONTROL_CHARS_RE.sub("", text)
    text = _WHITESPACE_RE.sub("", text)
    text = _AIM_PREFIX_RE.sub("", text)
    return text.upper()


def barcode_lookup_candidates(raw: str | int | None) -> list[str]:
    """Return exact normalized code first, then UPC-A <-> EAN-13 equivalent form.

    No fuzzy or partial matching is performed.
    """
    norm = normalize_barcode(raw)
    if not norm:
        return []

    candidates = [norm]
    if norm.isdigit():
        if len(norm) == 12:
            # 12-digit UPC-A equals 13-digit EAN-13 with a leading '0'.
            candidates.append(f"0{norm}")
        elif len(norm) == 13 and norm.startswith("0"):
            # 13-digit EAN-13 starting with '0' equals 12-digit UPC-A.
            candidates.append(norm[1:])
    return candidates


def is_valid_ean13(code: str) -> bool:
    if len(code) != 13 or not code.isdigit():
        return False
    digits = [int(c) for c in code]
    total = sum(digits[0:12:2]) + 3 * sum(digits[1:12:2])
    expected = (10 - (total % 10)) % 10
    return digits[12] == expected


def is_valid_ean8(code: str) -> bool:
    if len(code) != 8 or not code.isdigit():
        return False
    digits = [int(c) for c in code]
    total = 3 * (digits[0] + digits[2] + digits[4] + digits[6]) + (
        digits[1] + digits[3] + digits[5]
    )
    expected = (10 - (total % 10)) % 10
    return digits[7] == expected


def is_valid_upca(code: str) -> bool:
    if len(code) != 12 or not code.isdigit():
        return False
    digits = [int(c) for c in code]
    total = 3 * sum(digits[0:11:2]) + sum(digits[1:11:2])
    expected = (10 - (total % 10)) % 10
    return digits[11] == expected


def verify_check_digit(code: str, barcode_type: str | None = None) -> bool:
    """Validate check digit for EAN-13, EAN-8, and UPC-A barcodes.

    Non-GTIN formats (e.g., Code 128 / Code 39) pass through cleanly.
    """
    norm = normalize_barcode(code)
    if not norm:
        return False

    btype = (barcode_type or "").upper().replace("-", "_").replace(" ", "_")
    if "EAN_13" in btype or "EAN13" in btype:
        return is_valid_ean13(norm)
    if "EAN_8" in btype or "EAN8" in btype:
        return is_valid_ean8(norm)
    if "UPC_A" in btype or "UPCA" in btype:
        return is_valid_upca(norm)

    # If symbology wasn't explicitly reported, validate purely numeric 8/12/13-digit GTINs.
    if norm.isdigit():
        if len(norm) == 13:
            return is_valid_ean13(norm)
        if len(norm) == 12:
            return is_valid_upca(norm)
        if len(norm) == 8:
            return is_valid_ean8(norm)
    return True


def infer_barcode_type(code: str, reported_type: str | None = None) -> str:
    """Return a friendly display symbology label like 'EAN-8' or 'EAN-13'."""
    if reported_type:
        cleaned = reported_type.upper().replace("_", "-")
        if cleaned in {"EAN-13", "EAN-8", "UPC-A", "UPC-E", "CODE-128", "CODE-39"}:
            return cleaned
    norm = normalize_barcode(code)
    if norm.isdigit():
        if len(norm) == 13:
            return "EAN-13"
        if len(norm) == 12:
            return "UPC-A"
        if len(norm) == 8:
            return "EAN-8"
    if norm.startswith("SR") and norm[2:].isdigit():
        return "CODE-128"
    return reported_type.upper() if reported_type else "BARCODE"


def classify_barcode_enum(code: str, reported_type: str | None = None) -> tuple[str, bool]:
    """Return (BarcodeType value, is_internal) for DB storage.

    Strictly checks EAN/UPC check digits ONLY for numeric codes of length 8, 12, or 13.
    Alphanumeric internal codes like SR000076 are stored as INTERNAL_CODE128.
    """
    norm = normalize_barcode(code)
    rep = (reported_type or "").upper().replace("-", "").replace("_", "").replace(" ", "")
    if "INTERNAL" in rep or (norm.startswith("SR") and len(norm) >= 4 and norm[2:].isdigit()):
        return "INTERNAL_CODE128", True
    if norm.isdigit():
        if len(norm) == 13:
            return "EAN13", False
        if len(norm) == 12:
            return "UPCA", False
        if len(norm) == 8:
            return "EAN8", False
    if "CODE128" in rep:
        return "INTERNAL_CODE128", True
    return "OTHER", False
