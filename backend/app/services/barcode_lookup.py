"""Unified barcode lookup service (shop -> local catalog -> external API -> not_found).

External providers use a clean Protocol interface, strict 3-second timeouts,
no retries on the request path, proper User-Agent headers, and DB caching
(`barcode_lookup_cache`: 30 days for hits, 24 hours for misses).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional, Protocol

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.core.barcode import (
    barcode_lookup_candidates,
    classify_barcode_enum,
    normalize_barcode,
)
from app.core.config import settings
from app.models.catalog import (
    BarcodeLookupCache,
    CatalogBarcode,
    CatalogProduct,
    Category,
    Product,
)
from app.models.enums import BarcodeType, CatalogSource, ProductStatus
from app.models.user import User
from app.schemas.product_catalog import (
    CatalogProductItem,
    CatalogShopStatus,
    ExternalProductPreview,
    ShopProductMatch,
    UnifiedBarcodeLookupResponse,
)
from app.services.event_bus import schedule_event
from app.services.product_service import find_product_by_barcode, quantize_money

logger = logging.getLogger(__name__)

CACHE_HIT_TTL = timedelta(days=30)
CACHE_MISS_TTL = timedelta(hours=24)

# Simple deterministic keyword mapping to store categories.
_CATEGORY_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    (
        "Snacks",
        (
            "snack",
            "chips",
            "crisp",
            "biscuit",
            "cookie",
            "cracker",
            "namkeen",
            "wafer",
            "chocolate",
            "candy",
            "popcorn",
            "mixture",
            "bhujia",
            "noodles",
            "instant",
            "confectionery",
            "sweet",
            "bar",
        ),
    ),
    (
        "Groceries",
        (
            "beverage",
            "drink",
            "juice",
            "tea",
            "coffee",
            "dairy",
            "milk",
            "butter",
            "cheese",
            "curd",
            "yogurt",
            "rice",
            "flour",
            "atta",
            "grain",
            "cereal",
            "pulse",
            "dal",
            "oil",
            "ghee",
            "spice",
            "masala",
            "sugar",
            "salt",
            "sauce",
            "grocery",
            "groceries",
            "bread",
            "pasta",
            "staple",
            "honey",
            "jam",
            "soap",
            "detergent",
        ),
    ),
    (
        "Books",
        (
            "book",
            "isbn",
            "novel",
            "fiction",
            "notebook",
            "stationery",
            "textbook",
            "literature",
            "magazine",
        ),
    ),
    (
        "Clothes",
        (
            "cloth",
            "apparel",
            "shirt",
            "t-shirt",
            "tshirt",
            "jeans",
            "trouser",
            "dress",
            "saree",
            "kurta",
            "garment",
            "sock",
            "jacket",
        ),
    ),
]


def _user_agent() -> str:
    email = settings.BARCODE_LOOKUP_USER_AGENT_EMAIL or "contact@sairetail.com"
    return f"SaiSmartRetail/1.0 ({email})"


def map_category_hint(
    db: Session,
    shop_id: int,
    category_hint: Optional[str],
    *,
    is_isbn: bool = False,
) -> tuple[Optional[int], Optional[str]]:
    """Map free-text category hint to one of the shop's categories if confident."""
    target_name: Optional[str] = None
    if is_isbn:
        target_name = "Books"
    elif category_hint and category_hint.strip():
        lowered = category_hint.lower()
        for cat_name, keywords in _CATEGORY_KEYWORDS:
            if any(kw in lowered for kw in keywords):
                target_name = cat_name
                break

    if not target_name:
        return None, None

    cat = db.scalar(
        select(Category).where(
            Category.shop_id == shop_id,
            func.lower(Category.name) == target_name.lower(),
        )
    )
    if cat is None:
        return None, None
    return cat.id, cat.name


@dataclass
class ProviderResult:
    """Result from an external barcode provider call."""

    provider: str
    found: bool
    transient_error: bool = False
    payload: Optional[dict] = None


class BarcodeProvider(Protocol):
    name: str

    def supports(self, barcode: str) -> bool: ...

    def fetch(self, barcode: str, timeout_seconds: float) -> ProviderResult: ...


def _is_isbn13(barcode: str) -> bool:
    return barcode.isdigit() and len(barcode) == 13 and barcode.startswith(("978", "979"))


class OpenFoodFactsProvider:
    name = "open_food_facts"

    def supports(self, barcode: str) -> bool:
        return barcode.isdigit() and not _is_isbn13(barcode)

    def fetch(self, barcode: str, timeout_seconds: float) -> ProviderResult:
        url = f"https://world.openfoodfacts.org/api/v2/product/{barcode}.json"
        headers = {"User-Agent": _user_agent()}
        try:
            with httpx.Client(timeout=timeout_seconds, follow_redirects=True) as client:
                resp = client.get(url, headers=headers)
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            logger.warning("OpenFoodFacts lookup failed for %s: %s", barcode, exc)
            return ProviderResult(provider=self.name, found=False, transient_error=True)

        if resp.status_code == 404:
            return ProviderResult(provider=self.name, found=False, payload=None)
        if resp.status_code == 429 or resp.status_code >= 500:
            logger.warning(
                "OpenFoodFacts HTTP %s for %s (falling back to not_found)",
                resp.status_code,
                barcode,
            )
            return ProviderResult(provider=self.name, found=False, transient_error=True)
        if resp.status_code != 200:
            return ProviderResult(provider=self.name, found=False, transient_error=True)

        try:
            data = resp.json()
        except ValueError:
            return ProviderResult(provider=self.name, found=False, transient_error=True)

        if data.get("status") != 1 or not isinstance(data.get("product"), dict):
            return ProviderResult(provider=self.name, found=False, payload=None)

        prod = data["product"]
        name = (
            prod.get("product_name_en")
            or prod.get("product_name")
            or prod.get("generic_name")
            or ""
        ).strip()
        if not name:
            return ProviderResult(provider=self.name, found=False, payload=None)

        brands = (prod.get("brands") or "").split(",")[0].strip() or None
        size_label = (prod.get("quantity") or "").strip() or None
        cats_raw = prod.get("categories") or ""
        if not cats_raw and isinstance(prod.get("categories_tags"), list):
            cats_raw = ", ".join(
                str(t).split(":")[-1].replace("-", " ")
                for t in prod["categories_tags"][:5]
            )
        image_url = (
            prod.get("image_front_small_url")
            or prod.get("image_front_url")
            or prod.get("image_url")
            or None
        )
        description = (prod.get("generic_name") or "").strip() or None

        return ProviderResult(
            provider=self.name,
            found=True,
            payload={
                "name": name[:200],
                "brand": brands[:120] if brands else None,
                "size_label": size_label[:64] if size_label else None,
                "category_hint": cats_raw[:120] if cats_raw else None,
                "image_url": image_url[:500] if image_url else None,
                "description": description[:1000] if description else None,
                "suggested_price": None,
                "is_isbn": False,
            },
        )


class OpenLibraryProvider:
    name = "open_library"

    def supports(self, barcode: str) -> bool:
        return _is_isbn13(barcode)

    def fetch(self, barcode: str, timeout_seconds: float) -> ProviderResult:
        bibkey = f"ISBN:{barcode}"
        url = f"https://openlibrary.org/api/books?bibkeys={bibkey}&format=json&jscmd=data"
        headers = {"User-Agent": _user_agent()}
        try:
            with httpx.Client(timeout=timeout_seconds, follow_redirects=True) as client:
                resp = client.get(url, headers=headers)
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            logger.warning("OpenLibrary lookup failed for %s: %s", barcode, exc)
            return ProviderResult(provider=self.name, found=False, transient_error=True)

        if resp.status_code == 404:
            return ProviderResult(provider=self.name, found=False, payload=None)
        if resp.status_code == 429 or resp.status_code >= 500:
            logger.warning(
                "OpenLibrary HTTP %s for %s (falling back to not_found)",
                resp.status_code,
                barcode,
            )
            return ProviderResult(provider=self.name, found=False, transient_error=True)
        if resp.status_code != 200:
            return ProviderResult(provider=self.name, found=False, transient_error=True)

        try:
            data = resp.json()
        except ValueError:
            return ProviderResult(provider=self.name, found=False, transient_error=True)

        book = data.get(bibkey) if isinstance(data, dict) else None
        if not isinstance(book, dict):
            return ProviderResult(provider=self.name, found=False, payload=None)

        title = (book.get("title") or "").strip()
        if not title:
            return ProviderResult(provider=self.name, found=False, payload=None)

        authors = [
            a.get("name", "").strip()
            for a in (book.get("authors") or [])
            if isinstance(a, dict) and a.get("name")
        ]
        publishers = [
            p.get("name", "").strip()
            for p in (book.get("publishers") or [])
            if isinstance(p, dict) and p.get("name")
        ]
        brand = (publishers[0] if publishers else (authors[0] if authors else None))
        pages = book.get("number_of_pages")
        size_label = f"{pages} pages" if pages else None
        cover = book.get("cover") if isinstance(book.get("cover"), dict) else {}
        image_url = cover.get("medium") or cover.get("large") or cover.get("small")
        desc = f"By {', '.join(authors)}" if authors else None

        return ProviderResult(
            provider=self.name,
            found=True,
            payload={
                "name": title[:200],
                "brand": brand[:120] if brand else None,
                "size_label": size_label[:64] if size_label else None,
                "category_hint": "Books",
                "image_url": image_url[:500] if image_url else None,
                "description": desc[:1000] if desc else None,
                "suggested_price": None,
                "is_isbn": True,
            },
        )


def default_providers() -> list[BarcodeProvider]:
    return [OpenLibraryProvider(), OpenFoodFactsProvider()]


def find_catalog_by_barcode(
    db: Session,
    raw_barcode: str,
) -> Optional[CatalogProduct]:
    """Find a reference catalog entry by ANY of its barcodes (primary or catalog_barcodes)."""
    candidates = barcode_lookup_candidates(raw_barcode)
    if not candidates:
        return None
    opts = (
        joinedload(CatalogProduct.suggested_category),
        joinedload(CatalogProduct.barcodes),
    )
    # 1. Exact normalized match on catalog_barcodes or catalog_products.barcode
    cb_exact = db.scalar(
        select(CatalogBarcode.catalog_product_id).where(
            func.upper(CatalogBarcode.barcode) == candidates[0]
        )
    )
    if cb_exact is not None:
        entry = db.scalars(select(CatalogProduct).options(*opts).where(CatalogProduct.id == cb_exact)).unique().first()
        if entry is not None:
            return entry

    exact = db.scalars(
        select(CatalogProduct)
        .options(*opts)
        .where(func.upper(CatalogProduct.barcode) == candidates[0])
    ).unique().first()
    if exact is not None:
        return exact

    # 2. Equivalent UPC-A (12-digit) <-> EAN-13 (13-digit leading '0')
    if len(candidates) > 1:
        cb_equiv = db.scalar(
            select(CatalogBarcode.catalog_product_id).where(
                func.upper(CatalogBarcode.barcode).in_(candidates[1:])
            )
        )
        if cb_equiv is not None:
            entry = db.scalars(select(CatalogProduct).options(*opts).where(CatalogProduct.id == cb_equiv)).unique().first()
            if entry is not None:
                return entry
        return db.scalars(
            select(CatalogProduct)
            .options(*opts)
            .where(func.upper(CatalogProduct.barcode).in_(candidates[1:]))
        ).unique().first()
    return None


def catalog_entry_to_item(
    entry: CatalogProduct,
    shop_product: Optional[Product] = None,
) -> CatalogProductItem:
    shop_status: CatalogShopStatus = "not_stocked"
    shop_product_id: Optional[int] = None
    shop_product_name: Optional[str] = None
    shop_stock: Optional[int] = None

    if shop_product is not None:
        shop_product_id = shop_product.id
        shop_product_name = shop_product.name
        if shop_product.inventory is not None:
            shop_stock = max(
                0,
                shop_product.inventory.available_quantity
                - shop_product.inventory.reserved_quantity,
            )
        else:
            shop_stock = 0
        if shop_product.status == ProductStatus.ACTIVE and shop_product.is_active:
            shop_status = "in_shop"
        else:
            shop_status = "past"

    return CatalogProductItem(
        id=entry.id,
        barcode=entry.barcode,
        name=entry.name,
        brand=entry.brand,
        size_label=entry.size_label,
        category_hint=entry.category_hint,
        suggested_category_id=entry.suggested_category_id,
        suggested_category_name=(
            entry.suggested_category.name if entry.suggested_category else None
        ),
        image_url=entry.image_url,
        description=entry.description,
        suggested_price=(
            quantize_money(entry.suggested_price)
            if entry.suggested_price is not None
            else None
        ),
        suggested_purchase_price=(
            quantize_money(entry.suggested_purchase_price)
            if entry.suggested_purchase_price is not None
            else None
        ),
        extra_data=entry.extra_data,
        barcodes=[
            {
                "id": cb.id,
                "barcode": cb.barcode,
                "barcode_type": cb.barcode_type.value,
                "is_internal": cb.is_internal,
            }
            for cb in (entry.barcodes or [])
        ],
        source=entry.source,
        is_verified=entry.is_verified,
        source_note=entry.source_note,
        created_by=entry.created_by,
        shop_status=shop_status,
        shop_product_id=shop_product_id,
        shop_product_name=shop_product_name,
        shop_stock=shop_stock,
        created_at=entry.created_at,
        updated_at=entry.updated_at,
    )


def _lookup_cached_external(
    db: Session,
    barcode: str,
    provider: BarcodeProvider,
    now: datetime,
) -> ProviderResult:
    cache_row = db.scalar(
        select(BarcodeLookupCache).where(
            BarcodeLookupCache.barcode == barcode,
            BarcodeLookupCache.provider == provider.name,
        )
    )
    if cache_row is not None:
        fetched = cache_row.fetched_at
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=timezone.utc)
        ttl = CACHE_HIT_TTL if cache_row.found else CACHE_MISS_TTL
        if now - fetched < ttl:
            return ProviderResult(
                provider=provider.name,
                found=cache_row.found,
                payload=cache_row.payload,
            )

    result = provider.fetch(barcode, settings.BARCODE_LOOKUP_TIMEOUT_SECONDS)

    # Do not cache transient network/rate-limit/5xx errors.
    if result.transient_error:
        return result

    if cache_row is None:
        cache_row = BarcodeLookupCache(
            barcode=barcode,
            provider=provider.name,
            found=result.found,
            payload=result.payload,
            fetched_at=now,
        )
        db.add(cache_row)
    else:
        cache_row.found = result.found
        cache_row.payload = result.payload
        cache_row.fetched_at = now
    db.commit()
    return result


def lookup_barcode_unified(
    db: Session,
    shop_id: int,
    raw_barcode: str,
    *,
    now: Optional[datetime] = None,
    providers: Optional[list[BarcodeProvider]] = None,
) -> UnifiedBarcodeLookupResponse:
    """Resolve barcode in strict order: shop -> local catalog -> external API -> not_found."""
    current_time = now or datetime.now(timezone.utc)
    shop_product, norm = find_product_by_barcode(db, shop_id, raw_barcode)
    if not norm:
        return UnifiedBarcodeLookupResponse(
            source="not_found",
            barcode="",
            message="Please enter or scan a valid barcode.",
        )

    # 1. Shop's own products (active or past)
    if shop_product is not None:
        avail = shop_product.inventory.available_quantity if shop_product.inventory else 0
        reserved = shop_product.inventory.reserved_quantity if shop_product.inventory else 0
        sellable = max(0, avail - reserved)
        match = ShopProductMatch(
            id=shop_product.id,
            name=shop_product.name,
            barcode=shop_product.barcode,
            status=shop_product.status,
            available_quantity=avail,
            reserved_quantity=reserved,
            sellable_quantity=sellable,
            price=quantize_money(shop_product.price),
            category_id=shop_product.category_id,
            category_name=shop_product.category.name if shop_product.category else "",
            image_url=shop_product.image_url,
            min_stock=shop_product.min_stock,
        )
        if shop_product.status == ProductStatus.ACTIVE and shop_product.is_active:
            msg = f"Already in your shop: {shop_product.name}"
        else:
            msg = f"{shop_product.name} is a past product."
        return UnifiedBarcodeLookupResponse(
            source="shop",
            barcode=norm,
            shop_product=match,
            message=msg,
        )

    # 2. Local catalog_products table
    catalog_entry = find_catalog_by_barcode(db, norm)
    if catalog_entry is not None:
        item = catalog_entry_to_item(catalog_entry, shop_product=None)
        if item.suggested_category_id is None and item.category_hint:
            mapped_id, mapped_name = map_category_hint(db, shop_id, item.category_hint)
            item.suggested_category_id = mapped_id
            item.suggested_category_name = mapped_name
        return UnifiedBarcodeLookupResponse(
            source="catalog",
            barcode=norm,
            catalog_product=item,
            message="Product found in catalog.",
        )

    # 3. External API lookup (feature-flagged, cached)
    if settings.ENABLE_EXTERNAL_BARCODE_LOOKUP:
        active_providers = providers if providers is not None else default_providers()
        for provider in active_providers:
            if not provider.supports(norm):
                continue
            ext = _lookup_cached_external(db, norm, provider, current_time)
            if ext.found and ext.payload:
                hint = ext.payload.get("category_hint")
                is_isbn = bool(ext.payload.get("is_isbn"))
                cat_id, cat_name = map_category_hint(
                    db, shop_id, hint, is_isbn=is_isbn
                )
                sug_price = ext.payload.get("suggested_price")
                price_dec: Optional[Decimal] = None
                if sug_price is not None:
                    try:
                        price_dec = quantize_money(Decimal(str(sug_price)))
                    except Exception:
                        price_dec = None

                return UnifiedBarcodeLookupResponse(
                    source="external",
                    barcode=norm,
                    external_product=ExternalProductPreview(
                        barcode=norm,
                        provider=ext.provider,
                        name=str(ext.payload["name"]),
                        brand=ext.payload.get("brand"),
                        size_label=ext.payload.get("size_label"),
                        category_hint=hint,
                        suggested_category_id=cat_id,
                        suggested_category_name=cat_name,
                        image_url=ext.payload.get("image_url"),
                        description=ext.payload.get("description"),
                        suggested_price=price_dec,
                        unverified=True,
                    ),
                    message="Found online. Please check the details before saving.",
                )

    # 4. Not found anywhere
    return UnifiedBarcodeLookupResponse(
        source="not_found",
        barcode=norm,
        message="Not found. Enter the details manually. It will be saved for future scans.",
    )


def upsert_catalog_from_product_save(
    db: Session,
    shop_id: int,
    actor: User,
    *,
    barcode: Optional[str],
    name: str,
    brand: Optional[str],
    size_label: Optional[str],
    category_id: Optional[int],
    image_url: Optional[str],
    description: Optional[str],
    suggested_price: Optional[Decimal],
    suggested_purchase_price: Optional[Decimal] = None,
    lookup_source: Optional[str],
    existing_catalog_id: Optional[int],
) -> Optional[CatalogProduct]:
    """Persist reference catalog entry after saving a shop product (when appropriate).

    - From existing catalog entry: do NOT alter catalog.
    - From external result: insert EXTERNAL_API with is_verified=True.
    - From manual entry (with barcode): insert MANUAL with is_verified=True.
    """
    if existing_catalog_id is not None:
        return db.get(CatalogProduct, existing_catalog_id)

    norm = normalize_barcode(barcode)
    if not norm:
        return None

    found = find_catalog_by_barcode(db, norm)
    if found is not None:
        return found

    source = (
        CatalogSource.EXTERNAL_API
        if lookup_source == "external"
        else CatalogSource.MANUAL
    )
    btype_str, is_int = classify_barcode_enum(norm)
    entry = CatalogProduct(
        barcode=norm,
        name=name.strip()[:200],
        brand=brand.strip()[:120] if brand and brand.strip() else None,
        size_label=size_label.strip()[:64] if size_label and size_label.strip() else None,
        suggested_category_id=category_id,
        image_url=image_url.strip()[:500] if image_url and image_url.strip() else None,
        description=description.strip()[:2000] if description and description.strip() else None,
        suggested_price=quantize_money(suggested_price) if suggested_price is not None else None,
        suggested_purchase_price=(
            quantize_money(suggested_purchase_price)
            if suggested_purchase_price is not None
            else None
        ),
        source=source,
        is_verified=True,
        created_by=actor.id,
    )
    db.add(entry)
    db.flush()
    db.add(
        CatalogBarcode(
            catalog_product_id=entry.id,
            barcode=norm,
            barcode_type=BarcodeType(btype_str),
            is_internal=is_int,
            created_by=actor.id,
        )
    )
    db.flush()
    schedule_event(db, "catalog_changed", shop_id=shop_id, entity_id=entry.id)
    return entry
