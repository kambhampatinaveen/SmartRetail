"""Single-store lookup and idempotent startup bootstrap for Sai SmartRetail.

WARNING: Change DEFAULT_MANAGER_PASSWORD in backend/.env (or via the manager
portal's Change Password page) before any public deployment!
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.catalog import Category
from app.models.enums import UserRole
from app.models.shop import Shop
from app.models.user import User

DEFAULT_CATEGORIES: list[tuple[str, str, str]] = [
    ("Books", "books", "Books, notebooks, stationery, and reading essentials."),
    ("Clothes", "clothes", "Everyday apparel, accessories, and wearables."),
    ("Snacks", "snacks", "Chips, biscuits, noodles, and quick bites."),
    ("Groceries", "groceries", "Dairy, staples, rice, oil, beverages, and daily needs."),
]


def ensure_default_categories(db: Session, shop_id: int) -> int:
    """Idempotently ensure the 4 default store categories exist for the shop."""
    created = 0
    for name, slug, description in DEFAULT_CATEGORIES:
        existing = db.scalar(
            select(Category).where(
                Category.shop_id == shop_id,
                (func.lower(Category.name) == name.lower()) | (Category.slug == slug),
            )
        )
        if existing is None:
            db.add(
                Category(
                    shop_id=shop_id,
                    name=name,
                    slug=slug,
                    description=description,
                    is_active=True,
                )
            )
            created += 1
    if created > 0:
        db.flush()
    return created


def get_default_shop(db: Session) -> Shop:
    """Return the single active store row (Sai SmartRetail)."""
    shop = db.scalar(select(Shop).where(Shop.slug == settings.STORE_SLUG))
    if shop is None:
        shop = db.scalar(
            select(Shop).where(Shop.is_active.is_(True)).order_by(Shop.id.asc()).limit(1)
        )
    if shop is None:
        shop = db.scalar(select(Shop).order_by(Shop.id.asc()).limit(1))
    if shop is None:
        raise RuntimeError(
            "Default store is missing. Run backend/scripts/reset_database.py or restart the API."
        )
    return shop


def bootstrap_default_store_and_manager(db: Session | None = None) -> tuple[Shop, User | None]:
    """Idempotently ensure the single store and default manager exist.

    - If no shop exists, creates STORE_NAME (slug: 'sai-smartretail').
    - If DEFAULT_MANAGER_EMAIL does not exist, creates it with role='manager'.
    - If the manager already exists, leaves it untouched (never overwrites password).
    """
    owns_session = db is None
    session = SessionLocal() if owns_session else db
    created_manager: User | None = None

    try:
        shop = session.scalar(select(Shop).order_by(Shop.id.asc()).limit(1))
        if shop is None:
            shop = Shop(
                name=settings.STORE_NAME,
                slug=settings.STORE_SLUG,
                phone="9876543210",
                email=settings.DEFAULT_MANAGER_EMAIL.strip().lower(),
                address_line1="Main Road (update in Shop Settings)",
                city="Kakinada",
                state="Andhra Pradesh",
                pincode="533001",
                description=(
                    f"Shop fresh groceries and daily essentials from {settings.STORE_NAME}."
                ),
                opening_hours="7:00 AM - 10:00 PM",
                is_active=True,
            )
            session.add(shop)
            session.flush()
            print(
                f"[bootstrap] Created default store '{shop.name}' (slug='{shop.slug}', id={shop.id})."
            )

        manager_email = settings.DEFAULT_MANAGER_EMAIL.strip().lower()
        existing_manager = session.scalar(
            select(User).where(func.lower(User.email) == manager_email)
        )
        if existing_manager is None:
            manager = User(
                full_name=settings.DEFAULT_MANAGER_NAME,
                email=manager_email,
                phone=shop.phone,
                password_hash=hash_password(settings.DEFAULT_MANAGER_PASSWORD),
                role=UserRole.MANAGER,
                shop_id=shop.id,
                must_change_password=False,
                is_active=True,
            )
            session.add(manager)
            session.flush()
            if shop.owner_id is None:
                shop.owner_id = manager.id
            created_manager = manager
            print(
                f"[bootstrap] Created default manager account: email='{manager.email}' "
                f"(WARNING: change the default password before any public deployment)."
            )
        elif shop.owner_id is None and existing_manager.role == UserRole.MANAGER:
            shop.owner_id = existing_manager.id

        ensure_default_categories(session, shop.id)

        if owns_session:
            session.commit()
        else:
            session.flush()

        return shop, created_manager
    except Exception:
        if owns_session:
            session.rollback()
        raise
    finally:
        if owns_session:
            session.close()
