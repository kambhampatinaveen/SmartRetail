"""CLI tool to import a CSV or XLSX dataset into catalog_products ONLY.

Defaults to `--dry-run` (writes NOTHING). Pass `--commit` to write changes.
Never prints database URLs or credentials — prints only the masked host & DB name.

Usage:
    cd backend
    .venv\\Scripts\\python.exe -m scripts.import_catalog data/smartretail_large_products_dataset.csv
    .venv\\Scripts\\python.exe -m scripts.import_catalog data/smartretail_large_products_dataset.csv --commit
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from urllib.parse import urlparse

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import func, select  # noqa: E402

from app.core.bootstrap import ensure_default_categories, get_default_shop  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models.catalog import CatalogProduct, Product  # noqa: E402
from app.models.enums import ProductStatus  # noqa: E402
from app.models.inventory import Inventory, StockMovement  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services.catalog_import import run_catalog_import  # noqa: E402


def _masked_db_target(database_url: str) -> str:
    parsed = urlparse(database_url)
    host = parsed.hostname or "(unknown-host)"
    db_name = (parsed.path or "").lstrip("/") or "(unknown-db)"
    return f"host={host}, database={db_name}"


def _snapshot_counts(db, shop_id: int) -> dict[str, int]:
    return {
        "catalog": int(db.scalar(select(func.count(CatalogProduct.id))) or 0),
        "active_products": int(
            db.scalar(
                select(func.count(Product.id)).where(
                    Product.shop_id == shop_id, Product.status == ProductStatus.ACTIVE
                )
            )
            or 0
        ),
        "past_products": int(
            db.scalar(
                select(func.count(Product.id)).where(
                    Product.shop_id == shop_id, Product.status == ProductStatus.PAST
                )
            )
            or 0
        ),
        "inventory": int(
            db.scalar(
                select(func.count(Inventory.id)).where(Inventory.shop_id == shop_id)
            )
            or 0
        ),
        "stock_movements": int(
            db.scalar(
                select(func.count(StockMovement.id)).where(
                    StockMovement.shop_id == shop_id
                )
            )
            or 0
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Import CSV/XLSX into Product Catalog ONLY (defaults to --dry-run)."
    )
    parser.add_argument("file", help="Path to .csv or .xlsx file")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        default=True,
        help="Validate and print full report without writing to DB (default).",
    )
    mode.add_argument(
        "--commit",
        action="store_true",
        help="Write changes to the Product Catalog tables.",
    )
    parser.add_argument(
        "--overwrite-edited",
        "--overwrite-verified",
        dest="overwrite_verified",
        action="store_true",
        help="Allow overwriting catalog rows that were manually verified or edited.",
    )
    parser.add_argument(
        "--category-map",
        default=None,
        help="Optional path to category_map.json (defaults to backend/data/category_map.json).",
    )
    parser.add_argument(
        "--source-note",
        default=None,
        help="Optional note stored on imported catalog entries.",
    )
    args = parser.parse_args(argv)
    dry_run = not args.commit

    path = Path(args.file)
    if not path.is_file():
        print(f"ERROR: File not found: {path}", file=sys.stderr)
        return 1

    print(f"Target DB: {_masked_db_target(settings.DATABASE_URL)}")
    print(f"Mode     : {'DRY-RUN (no writes)' if dry_run else 'COMMIT (writing to catalog_products ONLY)'}")

    content = path.read_bytes()
    cat_map_path = Path(args.category_map) if args.category_map else None

    with SessionLocal() as db:
        shop = get_default_shop(db)
        ensure_default_categories(db, shop.id)
        if not dry_run:
            db.commit()
        before = _snapshot_counts(db, shop.id)
        actor = db.scalar(
            select(User).where(User.email == settings.DEFAULT_MANAGER_EMAIL.lower())
        )
        summary = run_catalog_import(
            db,
            shop.id,
            filename=path.name,
            content=content,
            overwrite_verified=args.overwrite_verified,
            source_note=args.source_note,
            actor_id=(actor.id if actor and not dry_run else None),
            dry_run=dry_run,
            category_map_path=cat_map_path,
        )
        after = _snapshot_counts(db, shop.id)

    print(f"\n=== Import Report for '{path.name}' ===")
    print(f"Detected mapping:")
    for field, col in summary.detected_mapping.items():
        print(f"  {field:26s} <- {col or '(not mapped)'}")
    print(f"\nCounts:")
    print(f"  Rows read : {summary.rows_read}")
    print(f"  Inserted  : {summary.inserted}")
    print(f"  Updated   : {summary.updated}")
    print(f"  Skipped   : {summary.skipped}")
    print(f"  Invalid   : {summary.invalid}")
    print(f"  Warnings  : {summary.warnings}")

    print(f"\nMapped categories:")
    for k, v in sorted(summary.mapped_categories.items()):
        print(f"  {k}: {v}")
    print(f"Unmapped categories (user chooses at activation):")
    if summary.unmapped_categories:
        for k, v in sorted(summary.unmapped_categories.items()):
            print(f"  {k}: {v}")
    else:
        print("  (none)")

    print(f"\nDB Snapshot (before -> after):")
    for k in before:
        print(f"  {k:18s}: {before[k]} -> {after[k]}")

    if summary.problem_rows:
        print(f"\nProblem rows (up to 10):")
        for row in summary.problem_rows[:10]:
            print(f"  [{row.severity.upper()}] row {row.row_number} ({row.barcode!r}): {row.reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
