"""Shared CSV / XLSX catalog dataset import engine (batched, idempotent, safe).

Imports ONLY into reference tables (`catalog_products` and `catalog_barcodes`).
NEVER creates rows in `products`, `inventory`, `stock_movements`, or `sales`.
"""

from __future__ import annotations

import csv
import io
import json
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterator, Optional

from fastapi import HTTPException, status
from openpyxl import load_workbook
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import log_audit
from app.core.barcode import classify_barcode_enum, normalize_barcode, verify_check_digit
from app.core.config import settings
from app.models.catalog import CatalogBarcode, CatalogProduct, Category
from app.models.enums import BarcodeType, CatalogSource
from app.schemas.product_catalog import (
    CatalogImportPreviewResponse,
    CatalogImportProblemRow,
    CatalogImportSummaryResponse,
)
from app.services.barcode_lookup import map_category_hint
from app.services.event_bus import schedule_event

ALLOWED_EXTENSIONS = {".csv", ".xlsx"}
BATCH_SIZE = 500
DEFAULT_CATEGORY_MAP_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "category_map.json"

CANONICAL_FIELDS = [
    "barcode",
    "name",
    "brand",
    "category",
    "size",
    "image_url",
    "description",
    "suggested_price",
    "suggested_purchase_price",
]

# Columns intentionally ignored for shop activation/stock (never imported as shop data)
_IGNORED_SHOP_COLUMNS = {"stock_quantity", "reorder_level", "is_active"}

_HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "barcode": ("barcode_value", "barcode", "gtin", "ean", "ean13", "ean8", "upc", "code", "isbn"),
    "name": ("product_name", "name", "title", "product", "item_name"),
    "brand": ("brand", "manufacturer", "publisher", "company", "author"),
    "category": ("category", "category_hint", "department", "group"),
    "size": ("unit_or_pack", "size", "size_label", "quantity", "net_weight", "weight", "pack_size"),
    "image_url": ("image_url", "image", "img_url", "photo", "thumbnail"),
    "description": ("description", "desc", "details", "notes"),
    "suggested_price": ("selling_price_inr", "suggested_price", "mrp", "selling_price", "retail_price", "list_price", "price"),
    "suggested_purchase_price": ("purchase_price_inr", "suggested_purchase_price", "purchase_price", "cost_price", "buy_price"),
}


def load_category_map(path: Optional[Path] = None) -> dict[str, str]:
    target = path or DEFAULT_CATEGORY_MAP_PATH
    if not target.is_file():
        return {}
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {str(k).strip().lower(): str(v).strip() for k, v in raw.items() if str(k).strip() and str(v).strip()}
    except Exception:
        pass
    return {}


def validate_import_file(filename: str, content: bytes) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported file type. Please upload a .csv or .xlsx file.",
        )
    if len(content) > settings.CATALOG_IMPORT_MAX_BYTES:
        mb = settings.CATALOG_IMPORT_MAX_BYTES // (1024 * 1024)
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"File is too large. Maximum allowed size is {mb} MB.",
        )
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The uploaded file is empty.",
        )
    return ext


def auto_detect_mapping(headers: list[str]) -> dict[str, Optional[str]]:
    normalized = {h: h.strip().lower().replace(" ", "_").replace("-", "_") for h in headers}
    mapping: dict[str, Optional[str]] = {f: None for f in CANONICAL_FIELDS}
    used: set[str] = set()

    for field, aliases in _HEADER_ALIASES.items():
        for alias in aliases:
            for raw_h, norm_h in normalized.items():
                if raw_h in used:
                    continue
                if norm_h == alias:
                    mapping[field] = raw_h
                    used.add(raw_h)
                    break
            if mapping[field] is not None:
                break
        if mapping[field] is None:
            for raw_h, norm_h in normalized.items():
                if raw_h in used:
                    continue
                if field == "suggested_price" and "purchase" in norm_h:
                    continue
                if any(a in norm_h for a in aliases):
                    mapping[field] = raw_h
                    used.add(raw_h)
                    break
    return mapping


def _iter_rows(
    ext: str, content: bytes
) -> tuple[list[str], Iterator[tuple[int, dict[str, str]]]]:
    if ext == ".csv":
        text = content.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        headers = [str(h).strip() for h in (reader.fieldnames or []) if h is not None]

        def _gen_csv() -> Iterator[tuple[int, dict[str, str]]]:
            for idx, row in enumerate(reader, start=2):
                cleaned = {
                    (k.strip() if k is not None else ""): (
                        "" if v is None else str(v).strip()
                    )
                    for k, v in row.items()
                }
                yield idx, cleaned

        return headers, _gen_csv()

    wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    ws = wb.active
    rows_iter = ws.iter_rows(values_only=True)
    try:
        raw_headers = next(rows_iter)
    except StopIteration:
        wb.close()
        return [], iter(())

    headers = [str(h).strip() if h is not None else f"col_{i}" for i, h in enumerate(raw_headers)]

    def _gen_xlsx() -> Iterator[tuple[int, dict[str, str]]]:
        try:
            for idx, values in enumerate(rows_iter, start=2):
                if values is None or all(v is None or str(v).strip() == "" for v in values):
                    continue
                row_dict: dict[str, str] = {}
                for col_idx, header in enumerate(headers):
                    val = values[col_idx] if col_idx < len(values) else None
                    if val is None:
                        row_dict[header] = ""
                    elif isinstance(val, float) and val.is_integer():
                        row_dict[header] = str(int(val))
                    else:
                        row_dict[header] = str(val).strip()
                yield idx, row_dict
        finally:
            wb.close()

    return headers, _gen_xlsx()


def preview_import_file(filename: str, content: bytes) -> CatalogImportPreviewResponse:
    ext = validate_import_file(filename, content)
    headers, row_gen = _iter_rows(ext, content)
    if not headers:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Could not find header columns in the uploaded file.",
        )
    sample_rows: list[dict[str, str]] = []
    count = 0
    for _row_num, row in row_gen:
        count += 1
        if len(sample_rows) < 5:
            sample_rows.append(row)
    return CatalogImportPreviewResponse(
        filename=filename,
        total_rows_estimate=count,
        headers=headers,
        sample_rows=sample_rows,
        suggested_mapping=auto_detect_mapping(headers),
    )


def _parse_decimal(raw: str) -> Optional[Decimal]:
    cleaned = raw.replace("₹", "").replace(",", "").strip()
    if not cleaned:
        return None
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return None
    if value < Decimal("0"):
        return None
    return value.quantize(Decimal("0.01"))


def _build_error_csv(problem_rows: list[CatalogImportProblemRow]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["row_number", "barcode", "name", "severity", "reason"])
    for r in problem_rows:
        writer.writerow([r.row_number, r.barcode, r.name, r.severity, r.reason])
    return buf.getvalue()


def run_catalog_import(
    db: Session,
    shop_id: int,
    *,
    filename: str,
    content: bytes,
    mapping_json: Optional[str] = None,
    overwrite_verified: bool = False,
    source_note: Optional[str] = None,
    actor_id: Optional[int] = None,
    dry_run: bool = False,
    category_map_path: Optional[Path] = None,
) -> CatalogImportSummaryResponse:
    """Import CSV/XLSX into `catalog_products` + `catalog_barcodes` only.

    When `dry_run=True`, performs full validation, mapping, and DB diff checks
    without writing anything.
    """
    ext = validate_import_file(filename, content)
    headers, row_gen = _iter_rows(ext, content)
    if not headers:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The file does not contain any header row.",
        )

    mapping = auto_detect_mapping(headers)
    if mapping_json:
        try:
            user_map = json.loads(mapping_json)
            if isinstance(user_map, dict):
                for field in CANONICAL_FIELDS:
                    if field in user_map:
                        val = user_map[field]
                        mapping[field] = str(val) if val else None
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid column mapping JSON.",
            ) from exc

    if not mapping.get("barcode") or not mapping.get("name"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Both 'barcode' and 'name' columns must be mapped before importing.",
        )

    mapped_source_cols = {v for v in mapping.values() if v}
    extra_cols = [
        h
        for h in headers
        if h not in mapped_source_cols
        and h.strip().lower() not in _IGNORED_SHOP_COLUMNS
        and h.strip().lower() != "source_note"
    ]

    cat_map_dict = load_category_map(category_map_path)
    store_categories = {
        c.name.lower(): c
        for c in db.scalars(select(Category).where(Category.shop_id == shop_id)).all()
    }
    mapped_cats: Counter[str] = Counter()
    unmapped_cats: Counter[str] = Counter()

    def _get(row: dict[str, str], field: str) -> str:
        col = mapping.get(field)
        return row.get(col, "").strip() if col else ""

    def _resolve_category(hint: str) -> Optional[int]:
        if not hint:
            return None
        key = hint.strip().lower()
        target_name = cat_map_dict.get(key)
        if target_name and target_name.lower() in store_categories:
            mapped_cats[f"{hint} -> {store_categories[target_name.lower()].name}"] += 1
            return store_categories[target_name.lower()].id
        if key in store_categories:
            mapped_cats[f"{hint} -> {store_categories[key].name}"] += 1
            return store_categories[key].id
        # Fallback to keyword map for external/generic datasets (only if in store_categories)
        kw_id, kw_name = map_category_hint(
            db, shop_id, hint, is_isbn=("isbn" in key or "book" in key)
        )
        if kw_id is not None and kw_name:
            mapped_cats[f"{hint} -> {kw_name}"] += 1
            return kw_id
        unmapped_cats[hint] += 1
        return None

    rows_read = 0
    inserted = 0
    updated = 0
    skipped = 0
    invalid = 0
    warnings = 0
    problem_rows: list[CatalogImportProblemRow] = []
    seen_barcodes: set[str] = set()

    def _flush_batch(batch: list[tuple[int, dict[str, object]]]) -> None:
        nonlocal inserted, updated, skipped
        if not batch:
            return
        batch_barcodes = [str(item[1]["barcode"]) for item in batch]

        existing_rows = db.scalars(
            select(CatalogProduct).where(
                func.upper(CatalogProduct.barcode).in_(batch_barcodes)
            )
        ).all()
        existing_map = {r.barcode.upper(): r for r in existing_rows}

        # Also check catalog_barcodes table so linked secondary/internal codes match!
        cb_rows = db.scalars(
            select(CatalogBarcode).where(
                func.upper(CatalogBarcode.barcode).in_(batch_barcodes)
            )
        ).all()
        cb_by_bc = {cb.barcode.upper(): cb for cb in cb_rows}
        if cb_by_bc:
            extra_cids = {cb.catalog_product_id for cb in cb_by_bc.values()}
            extra_entries = db.scalars(
                select(CatalogProduct).where(CatalogProduct.id.in_(extra_cids))
            ).all()
            extra_by_id = {e.id: e for e in extra_entries}
            for bc_upper, cb in cb_by_bc.items():
                if bc_upper not in existing_map and cb.catalog_product_id in extra_by_id:
                    existing_map[bc_upper] = extra_by_id[cb.catalog_product_id]

        for _rnum, data in batch:
            bc = str(data["barcode"])
            btype_str, is_int = classify_barcode_enum(bc, data.get("barcode_type_hint"))  # type: ignore[arg-type]
            existing = existing_map.get(bc)

            if existing is None:
                inserted += 1
                if not dry_run:
                    entry = CatalogProduct(
                        barcode=bc,
                        name=str(data["name"]),
                        brand=data["brand"],  # type: ignore[arg-type]
                        size_label=data["size_label"],  # type: ignore[arg-type]
                        category_hint=data["category_hint"],  # type: ignore[arg-type]
                        suggested_category_id=data["suggested_category_id"],  # type: ignore[arg-type]
                        image_url=data["image_url"],  # type: ignore[arg-type]
                        description=data["description"],  # type: ignore[arg-type]
                        suggested_price=data["suggested_price"],  # type: ignore[arg-type]
                        suggested_purchase_price=data["suggested_purchase_price"],  # type: ignore[arg-type]
                        extra_data=data["extra_data"],  # type: ignore[arg-type]
                        source=CatalogSource.IMPORT,
                        is_verified=False,
                        source_note=data["source_note"],  # type: ignore[arg-type]
                        created_by=actor_id,
                    )
                    db.add(entry)
                    db.flush()
                    db.add(
                        CatalogBarcode(
                            catalog_product_id=entry.id,
                            barcode=bc,
                            barcode_type=BarcodeType(btype_str),
                            is_internal=is_int,
                            created_by=actor_id,
                        )
                    )
                    existing_map[bc] = entry
                    cb_by_bc[bc] = CatalogBarcode(catalog_product_id=entry.id, barcode=bc)
            else:
                if existing.is_verified and not overwrite_verified:
                    skipped += 1
                    continue

                changed = False
                for col_attr in (
                    "name",
                    "brand",
                    "size_label",
                    "category_hint",
                    "suggested_category_id",
                    "image_url",
                    "description",
                    "suggested_price",
                    "suggested_purchase_price",
                    "extra_data",
                    "source_note",
                ):
                    new_val = data[col_attr]
                    if new_val is not None and getattr(existing, col_attr) != new_val:
                        changed = True
                        if not dry_run:
                            setattr(existing, col_attr, new_val)

                if changed:
                    updated += 1
                    if not dry_run:
                        existing.source = CatalogSource.IMPORT
                else:
                    skipped += 1

                if not dry_run and bc not in cb_by_bc:
                    db.add(
                        CatalogBarcode(
                            catalog_product_id=existing.id,
                            barcode=bc,
                            barcode_type=BarcodeType(btype_str),
                            is_internal=is_int,
                            created_by=actor_id,
                        )
                    )
                    cb_by_bc[bc] = CatalogBarcode(catalog_product_id=existing.id, barcode=bc)

        if not dry_run:
            db.flush()

    batch: list[tuple[int, dict[str, object]]] = []
    for row_num, row in row_gen:
        rows_read += 1
        raw_bc = _get(row, "barcode")
        raw_name = _get(row, "name")
        norm_bc = normalize_barcode(raw_bc)

        if not norm_bc:
            invalid += 1
            problem_rows.append(
                CatalogImportProblemRow(
                    row_number=row_num,
                    barcode=raw_bc,
                    name=raw_name,
                    severity="error",
                    reason="Missing barcode",
                )
            )
            continue
        if not raw_name:
            invalid += 1
            problem_rows.append(
                CatalogImportProblemRow(
                    row_number=row_num,
                    barcode=norm_bc,
                    name="",
                    severity="error",
                    reason="Missing product name",
                )
            )
            continue
        if norm_bc in seen_barcodes:
            skipped += 1
            problem_rows.append(
                CatalogImportProblemRow(
                    row_number=row_num,
                    barcode=norm_bc,
                    name=raw_name,
                    severity="warning",
                    reason="Duplicate barcode inside file (skipped)",
                )
            )
            continue
        seen_barcodes.add(norm_bc)

        # Apply EAN/UPC check-digit rule ONLY to numeric codes of length 8, 12, or 13.
        if norm_bc.isdigit() and len(norm_bc) in {8, 12, 13} and not verify_check_digit(norm_bc):
            warnings += 1
            problem_rows.append(
                CatalogImportProblemRow(
                    row_number=row_num,
                    barcode=norm_bc,
                    name=raw_name,
                    severity="warning",
                    reason="Invalid GTIN check digit (still imported)",
                )
            )

        category_hint = _get(row, "category") or None
        raw_price = _get(row, "suggested_price")
        sug_price = _parse_decimal(raw_price) if raw_price else None
        if raw_price and sug_price is None:
            warnings += 1
            problem_rows.append(
                CatalogImportProblemRow(
                    row_number=row_num,
                    barcode=norm_bc,
                    name=raw_name,
                    severity="warning",
                    reason=f"Invalid suggested_price '{raw_price}' ignored",
                )
            )

        raw_pur = _get(row, "suggested_purchase_price")
        sug_pur = _parse_decimal(raw_pur) if raw_pur else None
        if raw_pur and sug_pur is None:
            warnings += 1
            problem_rows.append(
                CatalogImportProblemRow(
                    row_number=row_num,
                    barcode=norm_bc,
                    name=raw_name,
                    severity="warning",
                    reason=f"Invalid suggested_purchase_price '{raw_pur}' ignored",
                )
            )

        brand = _get(row, "brand") or None
        size_label = _get(row, "size") or None
        image_url = _get(row, "image_url") or None
        description = _get(row, "description") or None
        row_note = row.get("source_note", "").strip() or source_note
        barcode_type_hint = row.get("barcode_type", "").strip() or None

        extra_data: dict[str, str] = {}
        for col in extra_cols:
            val = row.get(col, "").strip()
            if val:
                extra_data[col] = val

        batch.append(
            (
                row_num,
                {
                    "barcode": norm_bc,
                    "barcode_type_hint": barcode_type_hint,
                    "name": raw_name[:200],
                    "brand": brand[:120] if brand else None,
                    "size_label": size_label[:64] if size_label else None,
                    "category_hint": category_hint[:120] if category_hint else None,
                    "suggested_category_id": _resolve_category(category_hint or ""),
                    "image_url": image_url[:500] if image_url else None,
                    "description": description[:2000] if description else None,
                    "suggested_price": sug_price,
                    "suggested_purchase_price": sug_pur,
                    "extra_data": extra_data or None,
                    "source_note": row_note[:120] if row_note else None,
                },
            )
        )
        if len(batch) >= BATCH_SIZE:
            _flush_batch(batch)
            batch.clear()

    _flush_batch(batch)

    if not dry_run:
        if actor_id is not None:
            log_audit(
                db,
                actor_id=actor_id,
                shop_id=shop_id,
                action="catalog.import",
                entity_type="catalog_product",
                entity_id=None,
                new_values={
                    "filename": filename,
                    "rows_read": rows_read,
                    "inserted": inserted,
                    "updated": updated,
                    "skipped": skipped,
                    "invalid": invalid,
                    "warnings": warnings,
                    "overwrite_verified": overwrite_verified,
                },
            )
        if inserted > 0 or updated > 0:
            schedule_event(db, "catalog_changed", shop_id=shop_id)
        db.commit()

    return CatalogImportSummaryResponse(
        rows_read=rows_read,
        inserted=inserted,
        updated=updated,
        skipped=skipped,
        invalid=invalid,
        warnings=warnings,
        dry_run=dry_run,
        detected_mapping=mapping,
        mapped_categories=dict(mapped_cats),
        unmapped_categories=dict(unmapped_cats),
        problem_rows=problem_rows[:200],
        error_csv=_build_error_csv(problem_rows),
    )
