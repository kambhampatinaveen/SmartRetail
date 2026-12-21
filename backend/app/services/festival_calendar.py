"""Andhra Pradesh & India-wide festival calendar seeder and keyword fallback table.

Uses Python `holidays` package (India / AP) where dates are provided, plus
approximate fallback dates for lunar/regional festivals and recurring windows.
Marked `is_approximate=True` so the manager knows to verify exact lunar dates.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import holidays
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.analytics import Festival

# Built-in fallback dates for lunar/regional festivals that `holidays` may omit
# or shift year-to-year. Always marked `is_approximate=True` ("approximate, please verify").
_FALLBACK_FESTIVALS: dict[str, dict[int, tuple[int, int, int, int]]] = {
    # festival_name: {year: (month, day, prep_window_days, duration_days)}
    "Sankranti": {
        2023: (1, 15, 14, 3),
        2024: (1, 15, 14, 3),
        2025: (1, 14, 14, 3),
        2026: (1, 14, 14, 3),
        2027: (1, 15, 14, 3),
        2028: (1, 15, 14, 3),
        2029: (1, 14, 14, 3),
    },
    "Ugadi": {
        2023: (3, 22, 14, 1),
        2024: (4, 9, 14, 1),
        2025: (3, 30, 14, 1),
        2026: (3, 19, 14, 1),
        2027: (4, 7, 14, 1),
        2028: (3, 27, 14, 1),
        2029: (4, 14, 14, 1),
    },
    "Sri Rama Navami": {
        2023: (3, 30, 10, 1),
        2024: (4, 17, 10, 1),
        2025: (4, 6, 10, 1),
        2026: (3, 27, 10, 1),
        2027: (4, 15, 10, 1),
        2028: (4, 3, 10, 1),
        2029: (4, 22, 10, 1),
    },
    "Vinayaka Chavithi": {
        2023: (9, 19, 14, 2),
        2024: (9, 7, 14, 2),
        2025: (8, 27, 14, 2),
        2026: (9, 14, 14, 2),
        2027: (9, 4, 14, 2),
        2028: (8, 23, 14, 2),
        2029: (9, 11, 14, 2),
    },
    "Dasara": {
        2023: (10, 24, 14, 3),
        2024: (10, 12, 14, 3),
        2025: (10, 2, 14, 3),
        2026: (10, 20, 14, 3),
        2027: (10, 10, 14, 3),
        2028: (9, 28, 14, 3),
        2029: (10, 17, 14, 3),
    },
    "Diwali": {
        2023: (11, 12, 21, 2),
        2024: (11, 1, 21, 2),
        2025: (10, 20, 21, 2),
        2026: (11, 8, 21, 2),
        2027: (10, 29, 21, 2),
        2028: (10, 17, 21, 2),
        2029: (11, 5, 21, 2),
    },
    "Karthika Masam": {
        2023: (11, 14, 10, 14),
        2024: (11, 2, 10, 14),
        2025: (10, 22, 10, 14),
        2026: (11, 10, 10, 14),
        2027: (10, 30, 10, 14),
        2028: (10, 19, 10, 14),
        2029: (11, 7, 10, 14),
    },
    "Holi": {
        2023: (3, 8, 10, 1),
        2024: (3, 25, 10, 1),
        2025: (3, 14, 10, 1),
        2026: (3, 4, 10, 1),
        2027: (3, 22, 10, 1),
        2028: (3, 11, 10, 1),
        2029: (3, 1, 10, 1),
    },
    "Eid": {
        2023: (4, 22, 14, 1),
        2024: (4, 11, 14, 1),
        2025: (3, 31, 14, 1),
        2026: (3, 21, 14, 1),
        2027: (3, 10, 14, 1),
        2028: (2, 27, 14, 1),
        2029: (2, 15, 14, 1),
    },
    "Raksha Bandhan": {
        2023: (8, 30, 10, 1),
        2024: (8, 19, 10, 1),
        2025: (8, 9, 10, 1),
        2026: (8, 28, 10, 1),
        2027: (8, 17, 10, 1),
        2028: (8, 5, 10, 1),
        2029: (8, 24, 10, 1),
    },
}

# Fixed-date festivals and recurring shopping windows
_FIXED_WINDOWS: list[tuple[str, str, int, int, int, int, bool]] = [
    # (name, region, month, day, prep_window_days, duration_days, is_approximate)
    ("New Year", "IN", 1, 1, 10, 1, False),
    ("Christmas", "IN", 12, 25, 14, 1, False),
    ("Back to School", "AP", 6, 12, 21, 14, True),
    ("Wedding Season", "AP", 11, 20, 14, 25, True),
]

# Keywords used only for LOW-confidence general suggestions when < 12 months of history exist
FESTIVAL_KEYWORD_MAP: dict[str, list[str]] = {
    "sankranti": ["kite", "manja", "til", "jaggery", "sweet", "laddu", "sesame", "pongal", "rice", "ghee", "muggu", "rangoli", "saree", "dhoti"],
    "ugadi": ["jaggery", "tamarind", "mango", "neem", "saree", "shirt", "kurta", "clothes", "sweet", "pachadi", "ghee"],
    "sri rama navami": ["jaggery", "panakam", "flower", "agarbatti", "camphor", "puja", "sweet", "coconut"],
    "vinayaka chavithi": ["agarbatti", "camphor", "lamp", "diya", "coconut", "modak", "sweet", "jaggery", "puja", "oil"],
    "dasara": ["saree", "kurta", "shirt", "clothes", "sweet", "dry fruit", "gift", "agarbatti", "diya"],
    "diwali": ["diya", "lamp", "candle", "sweet", "dry fruit", "chocolate", "gift", "oil", "ghee", "saree", "shirt", "kurta", "clothes", "cracker", "sparkler", "rangoli"],
    "karthika masam": ["oil", "diya", "wick", "camphor", "agarbatti", "puja", "ghee", "milk"],
    "christmas": ["cake", "chocolate", "cookie", "sweet", "gift", "decoration", "candle", "biscuit"],
    "new year": ["cake", "chocolate", "snack", "chips", "juice", "soft drink", "gift", "party"],
    "eid": ["vermicelli", "seviyan", "dates", "dry fruit", "sugar", "milk", "ghee", "sweet", "kurta", "clothes"],
    "holi": ["color", "colour", "gulal", "pichkari", "sweet", "thandai", "snack", "chips"],
    "raksha bandhan": ["rakhi", "sweet", "chocolate", "gift", "dry fruit"],
    "back to school": ["book", "notebook", "pen", "pencil", "bag", "school", "stationery", "geometry", "eraser", "uniform", "bottle", "lunch"],
    "wedding season": ["saree", "dhoti", "kurta", "shirt", "clothes", "dry fruit", "ghee", "sweet", "gift", "rice"],
}


def _lookup_holiday_date(india_holidays: Any, aliases: tuple[str, ...]) -> date | None:
    for d, name in india_holidays.items():
        low = str(name).lower()
        if any(a in low for a in aliases):
            return d
    return None


_HOLIDAY_ALIASES: dict[str, tuple[str, ...]] = {
    "Sankranti": ("makar sankranti", "pongal"),
    "Diwali": ("diwali", "deepavali"),
    "Holi": ("holi",),
    "Eid": ("eid", "id-ul-fitr"),
    "Dasara": ("dussehra", "vijayadashami"),
    "Christmas": ("christmas",),
    "New Year": ("new year",),
}


def seed_festivals_for_shop(
    db: Session,
    shop_id: int,
    *,
    years: list[int] | None = None,
    base_year: int | None = None,
) -> int:
    """Idempotently seed Andhra Pradesh & India festivals for past + upcoming years.

    Returns the number of newly inserted festival rows.
    """
    if years is None:
        yr = base_year or date.today().year
        years = [yr - 2, yr - 1, yr, yr + 1, yr + 2]

    inserted = 0
    existing_keys = {
        (f.name.lower(), f.year)
        for f in db.scalars(select(Festival).where(Festival.shop_id == shop_id)).all()
    }

    for yr in years:
        try:
            in_hols = holidays.India(subdiv="AP", years=yr)
        except Exception:
            in_hols = {}

        # Lunar / regional festivals
        for fname, year_map in _FALLBACK_FESTIVALS.items():
            if (fname.lower(), yr) in existing_keys:
                continue
            pkg_date = None
            aliases = _HOLIDAY_ALIASES.get(fname)
            if aliases and in_hols:
                pkg_date = _lookup_holiday_date(in_hols, aliases)

            meta = year_map.get(yr)
            if pkg_date is not None:
                f_date = pkg_date
                prep_days = meta[2] if meta else 14
                dur_days = meta[3] if meta else 1
                source = "HOLIDAYS_PKG"
                note = "From India/AP holidays package; lunar dates are approximate, please verify."
            elif meta is not None:
                m, d, prep_days, dur_days = meta
                f_date = date(yr, m, d)
                source = "SEED"
                note = "Approximate lunar date — please verify before ordering."
            else:
                continue

            start_d = f_date - timedelta(days=prep_days)
            end_d = f_date + timedelta(days=max(0, dur_days - 1))
            db.add(
                Festival(
                    shop_id=shop_id,
                    name=fname,
                    region="AP" if fname in ("Sankranti", "Ugadi", "Sri Rama Navami", "Vinayaka Chavithi", "Karthika Masam") else "IN",
                    start_date=start_d,
                    end_date=end_d,
                    festival_date=f_date,
                    prep_window_days=prep_days,
                    year=yr,
                    is_active=True,
                    source=source,
                    is_approximate=True,
                    notes=note,
                )
            )
            existing_keys.add((fname.lower(), yr))
            inserted += 1

        # Fixed / recurring seasonal windows
        for fname, region, m, d, prep_days, dur_days, is_approx in _FIXED_WINDOWS:
            if (fname.lower(), yr) in existing_keys:
                continue
            f_date = date(yr, m, d)
            start_d = f_date - timedelta(days=prep_days)
            end_d = f_date + timedelta(days=max(0, dur_days - 1))
            note = (
                "Recurring seasonal window — adjust dates to match local calendar."
                if is_approx
                else "Fixed calendar date."
            )
            db.add(
                Festival(
                    shop_id=shop_id,
                    name=fname,
                    region=region,
                    start_date=start_d,
                    end_date=end_d,
                    festival_date=f_date,
                    prep_window_days=prep_days,
                    year=yr,
                    is_active=True,
                    source="SEED",
                    is_approximate=is_approx,
                    notes=note,
                )
            )
            existing_keys.add((fname.lower(), yr))
            inserted += 1

    db.flush()
    return inserted


def keyword_match_festival(product_name: str, category_name: str, festival_name: str) -> bool:
    """Return True if a product/category matches known general festival keywords."""
    keywords = FESTIVAL_KEYWORD_MAP.get(festival_name.strip().lower(), [])
    if not keywords:
        return False
    hay = f"{product_name} {category_name}".lower()
    return any(kw in hay for kw in keywords)
