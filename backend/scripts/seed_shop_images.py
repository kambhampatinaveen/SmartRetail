"""Generate crisp local SVG product artwork for seeded products without images.

Files are saved under backend/uploads/products/ and served via /uploads/products/.

Usage:
    cd backend
    .venv\\Scripts\\python.exe scripts/seed_shop_images.py
"""

from __future__ import annotations

import html
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import joinedload  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models.catalog import Product  # noqa: E402

CATEGORY_ACCENTS: dict[str, tuple[str, str]] = {
    "dairy-eggs": ("#eef2ff", "#2f63ff"),
    "bakery": ("#f7f8fa", "#111111"),
    "beverages": ("#eef2ff", "#1f4fe0"),
    "pantry-staples": ("#f4f5f7", "#2f63ff"),
    "snacks-biscuits": ("#eef2ff", "#111111"),
}


def _build_svg(product_name: str, category_name: str, unit: str, slug: str) -> str:
    bg, accent = CATEGORY_ACCENTS.get(slug, ("#eef2ff", "#2f63ff"))
    words = product_name.upper().split()
    lines: list[str] = []
    cur = ""
    for word in words:
        candidate = f"{cur} {word}".strip()
        if len(candidate) <= 13:
            cur = candidate
        else:
            if cur:
                lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    lines = lines[:3]

    text_y_start = 240 - (len(lines) - 1) * 26
    text_svg = "\n".join(
        f'  <text x="48" y="{text_y_start + i * 50}" font-family="Impact, Arial Narrow, sans-serif" '
        f'font-size="44" fill="#111111" letter-spacing="0.5">{html.escape(line)}</text>'
        for i, line in enumerate(lines)
    )
    cat_label = html.escape(category_name.upper())
    unit_label = html.escape(unit.upper())

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="480" height="480" viewBox="0 0 480 480">
  <rect width="480" height="480" fill="{bg}"/>
  <rect x="24" y="24" width="432" height="432" fill="none" stroke="#d9dbe0" stroke-width="2"/>
  <rect x="48" y="48" width="52" height="8" fill="{accent}"/>
  <text x="48" y="88" font-family="monospace" font-size="14" font-weight="600" fill="#5d6270" letter-spacing="2">{cat_label}</text>
  <circle cx="384" cy="112" r="34" fill="{accent}" opacity="0.14"/>
  <circle cx="384" cy="112" r="14" fill="{accent}"/>
{text_svg}
  <line x1="48" y1="396" x2="432" y2="396" stroke="#d9dbe0" stroke-width="1.5"/>
  <text x="48" y="426" font-family="monospace" font-size="14" font-weight="600" fill="{accent}" letter-spacing="2">{unit_label}</text>
  <text x="432" y="426" text-anchor="end" font-family="monospace" font-size="12" fill="#6b6f78" letter-spacing="2">SAI SMARTRETAIL</text>
</svg>
'''


def main() -> int:
    out_dir = Path(settings.UPLOAD_DIR) / "products"
    out_dir.mkdir(parents=True, exist_ok=True)
    updated = 0

    with SessionLocal() as db:
        products = db.scalars(
            select(Product).options(joinedload(Product.category))
        ).all()
        for product in products:
            if product.image_url:
                continue
            slug = product.category.slug if product.category else "general"
            cat_name = product.category.name if product.category else "Store"
            filename = f"seed-{product.id:03d}.svg"
            svg = _build_svg(product.name, cat_name, product.unit, slug)
            (out_dir / filename).write_text(svg, encoding="utf-8")
            product.image_url = f"/uploads/products/{filename}"
            updated += 1
        db.commit()

    print(f"Shop images generated for {updated} product(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
