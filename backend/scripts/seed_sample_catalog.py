"""Generate and import fictional sample Product Catalog entries (valid EAN-13 codes).

Usage:
    cd backend
    .venv\\Scripts\\python.exe -m scripts.seed_sample_catalog
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.bootstrap import ensure_default_categories, get_default_shop  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.services.catalog_import import run_catalog_import  # noqa: E402

SAMPLE_CSV_PATH = BACKEND_DIR / "data" / "sample_catalog.csv"
SOURCE_NOTE = "sample/test data"


def make_ean13(prefix12: str) -> str:
    """Compute a valid EAN-13 barcode from a 12-digit numeric prefix."""
    assert len(prefix12) == 12 and prefix12.isdigit(), f"Bad prefix: {prefix12}"
    digits = [int(c) for c in prefix12]
    total = sum(digits[0:12:2]) + 3 * sum(digits[1:12:2])
    check = (10 - (total % 10)) % 10
    return f"{prefix12}{check}"


# Strictly fictional sample/test products using GS1 test/fictional prefix 200...
# (books use fictional 978-0-00... range so ISBN detection can also be tested).
_SAMPLE_SPECS: list[tuple[str, str, str, str, str, str, str, str]] = [
    # Snacks
    ("200100000001", "Crispy Salted Potato Wafers", "SunCrunch", "Snacks", "52 g", "30.00", "", "Lightly salted wavy potato wafers (sample/test data)"),
    ("200100000002", "Classic Masala Magic Chips", "SunCrunch", "Snacks", "50 g", "20.00", "", "Spiced potato chips pack (sample/test data)"),
    ("200100000003", "Cream Choco Sandwich Biscuits", "BisketJoy", "Snacks", "120 g", "35.00", "", "Chocolate cream filled biscuits (sample/test data)"),
    ("200100000004", "Roasted Salted Peanuts", "NutriBite", "Snacks", "150 g", "45.00", "", "Crunchy oven-roasted peanuts (sample/test data)"),
    # Groceries
    ("200200000001", "Premium Basmati Rice", "GrainGold", "Groceries", "1 kg", "120.00", "", "Long-grain aged basmati rice (sample/test data)"),
    ("200200000002", "Cold Pressed Sunflower Oil", "PureDrop", "Groceries", "1 L", "165.00", "", "Refined cooking sunflower oil pouch (sample/test data)"),
    ("200200000003", "Full Cream Toned Milk", "FreshValley", "Groceries", "500 ml", "32.00", "", "Pasteurized dairy milk pack (sample/test data)"),
    ("200200000004", "Assam Leaf Tea Pouch", "MorningMist", "Groceries", "250 g", "110.00", "", "Strong aroma Assam black tea (sample/test data)"),
    # Books (ISBN-13 978 prefix)
    ("978000000001", "Everyday Python Handbook", "CodePress", "Books", "320 pages", "450.00", "", "Fictional programming handbook (sample/test data)"),
    ("978000000002", "Ruled A4 Spiral Notebook", "NoteCraft", "Books", "200 pages", "95.00", "", "Single-line ruled student notebook (sample/test data)"),
    ("978000000003", "Stories from the Coast", "HarborBooks", "Books", "180 pages", "250.00", "", "Fictional short story anthology (sample/test data)"),
    ("978000000004", "Sketching Made Simple", "ArtLeaf", "Books", "128 pages", "299.00", "", "Beginner pencil sketching guide (sample/test data)"),
    # Clothes
    ("200400000001", "Cotton Crew Neck T-Shirt", "SoftWeave", "Clothes", "Size M", "399.00", "", "Breathable everyday cotton tee (sample/test data)"),
    ("200400000002", "Ankle Length Cotton Socks", "StrideWear", "Clothes", "Pack of 3", "199.00", "", "Stretch cotton ankle socks (sample/test data)"),
    ("200400000003", "Handloom Cotton Handkerchiefs", "LoomPure", "Clothes", "Pack of 6", "149.00", "", "Soft woven white handkerchiefs (sample/test data)"),
    ("200400000004", "Classic Linen Polo Shirt", "SoftWeave", "Clothes", "Size L", "699.00", "", "Lightweight linen-blend polo shirt (sample/test data)"),
]


def write_sample_catalog_csv(path: Path = SAMPLE_CSV_PATH) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "barcode",
                "name",
                "brand",
                "category",
                "size",
                "suggested_price",
                "image_url",
                "description",
                "source_note",
            ]
        )
        for prefix12, name, brand, cat, size, price, img, desc in _SAMPLE_SPECS:
            writer.writerow(
                [make_ean13(prefix12), name, brand, cat, size, price, img, desc, SOURCE_NOTE]
            )
    return path


def seed_sample_catalog(db=None, shop_id: int | None = None) -> tuple[int, int]:
    csv_path = write_sample_catalog_csv()
    content = csv_path.read_bytes()

    if db is not None and shop_id is not None:
        summary = run_catalog_import(
            db,
            shop_id,
            filename=csv_path.name,
            content=content,
            source_note=SOURCE_NOTE,
        )
        return summary.inserted, summary.updated

    with SessionLocal() as session:
        shop = get_default_shop(session)
        ensure_default_categories(session, shop.id)
        session.commit()
        summary = run_catalog_import(
            session,
            shop.id,
            filename=csv_path.name,
            content=content,
            source_note=SOURCE_NOTE,
        )
        return summary.inserted, summary.updated


def main() -> int:
    inserted, updated = seed_sample_catalog()
    print(
        f"Sample catalog seeded from {SAMPLE_CSV_PATH.relative_to(BACKEND_DIR)} "
        f"(inserted={inserted}, updated={updated}, note='{SOURCE_NOTE}')."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
