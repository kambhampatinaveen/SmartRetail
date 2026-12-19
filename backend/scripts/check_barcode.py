"""Debug helper to inspect barcode normalization, matches, and POS lookup outcome.

Usage:
    cd backend
    .venv\\Scripts\\python.exe -m scripts.check_barcode 11223115
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import func, select  # noqa: E402
from sqlalchemy.orm import joinedload  # noqa: E402

from app.core.barcode import (  # noqa: E402
    barcode_lookup_candidates,
    infer_barcode_type,
    normalize_barcode,
    verify_check_digit,
)
from app.core.bootstrap import get_default_shop  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models.catalog import Product  # noqa: E402
from app.models.enums import ProductStatus  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if not args:
        print("Usage: python -m scripts.check_barcode <barcode>")
        return 1

    raw = args[0]
    norm = normalize_barcode(raw)
    candidates = barcode_lookup_candidates(raw)
    btype = infer_barcode_type(norm)
    valid_chk = verify_check_digit(norm, btype)

    print(f"Raw input       : {raw!r} (len={len(raw)})")
    print(f"Normalized      : {norm!r} (len={len(norm)})")
    print(f"Detected type   : {btype}")
    print(f"Check digit OK? : {valid_chk}")
    print(f"Lookup forms    : {candidates}")

    with SessionLocal() as db:
        shop = get_default_shop(db)
        print(f"Store           : {shop.name} (shop_id={shop.id})")

        matches = db.scalars(
            select(Product)
            .options(joinedload(Product.inventory), joinedload(Product.category))
            .where(
                Product.shop_id == shop.id,
                func.upper(Product.barcode).in_(candidates),
            )
        ).all()

        if not matches:
            print("Result          : NOT FOUND — no product in this store matches these forms.")
            all_products = db.scalars(
                select(Product).where(Product.shop_id == shop.id).order_by(Product.id.asc())
            ).all()
            if all_products:
                print("\nStored barcodes in this store:")
                for p in all_products:
                    print(
                        f"  id={p.id:<4} barcode={p.barcode!r:<18} status={p.status.value:<7} name={p.name}"
                    )
            return 0

        for p in matches:
            inv = p.inventory
            avail = inv.available_quantity if inv else 0
            res = inv.reserved_quantity if inv else 0
            sellable = max(0, avail - res)
            match_kind = "exact" if p.barcode.upper() == norm else "equivalent (UPC-A/EAN-13)"
            reason = "OK — can be billed at POS"
            if p.status != ProductStatus.ACTIVE or not p.is_active:
                reason = "FAIL — past/inactive product (restock to activate)"
            elif sellable <= 0:
                reason = "FAIL — out of stock (sellable = 0)"
            print(
                f"\nMatch ({match_kind}): id={p.id}, name={p.name!r}, "
                f"stored_barcode={p.barcode!r}, status={p.status.value}, "
                f"is_active={p.is_active}, available={avail}, reserved={res}, sellable={sellable}"
            )
            print(f"POS Lookup      : {reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
