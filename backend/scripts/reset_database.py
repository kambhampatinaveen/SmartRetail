"""Wipe ALL application data and re-bootstrap the single Sai SmartRetail store.

Safety guards:
- Requires explicit `--yes` flag.
- Prints the database hostname (never credentials).
- Refuses to run if ENVIRONMENT (or APP_ENV) is set to `production`.

Preserves schema and `alembic_version`.

Usage:
    cd backend
    .venv\\Scripts\\python.exe scripts/reset_database.py --yes
    .venv\\Scripts\\python.exe scripts/reset_database.py --yes --with-sample-data
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import text  # noqa: E402

from app.core.bootstrap import bootstrap_default_store_and_manager, get_default_shop  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402


def _database_host(database_url: str) -> str:
    parsed = urlparse(database_url)
    return parsed.hostname or "(unknown-host)"


def _is_production() -> bool:
    for env_val in (
        settings.ENVIRONMENT,
        os.getenv("ENVIRONMENT", ""),
        os.getenv("APP_ENV", ""),
    ):
        if str(env_val).strip().lower() == "production":
            return True
    return False


def reset_database(*, yes: bool = False, with_sample_data: bool = False) -> int:
    if _is_production():
        print(
            "ABORTED: reset_database.py refuses to run when ENVIRONMENT/APP_ENV is 'production'.",
            file=sys.stderr,
        )
        return 1

    host = _database_host(settings.DATABASE_URL)
    print(f"Target database host: {host}")

    if not yes:
        print(
            "ABORTED: This command permanently deletes ALL rows in ALL tables "
            "(keeping schema and alembic_version). Re-run with --yes to confirm.",
            file=sys.stderr,
        )
        return 2

    with engine.begin() as conn:
        rows = conn.execute(
            text(
                """
                SELECT tablename
                FROM pg_tables
                WHERE schemaname = 'public'
                  AND tablename <> 'alembic_version'
                ORDER BY tablename
                """
            )
        ).scalars().all()

        if rows:
            quoted_tables = ", ".join(f'"{name}"' for name in rows)
            conn.execute(text(f"TRUNCATE TABLE {quoted_tables} RESTART IDENTITY CASCADE"))
            print(f"Truncated {len(rows)} tables.")
        else:
            print("No application tables found to truncate.")

    bootstrap_default_store_and_manager()

    if with_sample_data:
        from scripts.seed_products import seed_sample_products
        from scripts.seed_sample_catalog import seed_sample_catalog

        with SessionLocal() as db:
            shop = get_default_shop(db)
            cats, sups, prods = seed_sample_products(db, shop)
            c_ins, c_upd = seed_sample_catalog(db, shop.id)
        print(
            f"Sample data added for '{shop.name}': "
            f"{cats} categories, {sups} suppliers, {prods} products, "
            f"{c_ins} catalog entries ({c_upd} updated)."
        )
    else:
        print("Store initialized empty (use --with-sample-data to add sample products).")

    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Wipe all rows and re-bootstrap Sai SmartRetail + default manager."
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Confirm permanent deletion of all rows in all application tables.",
    )
    parser.add_argument(
        "--with-sample-data",
        action="store_true",
        help="Also seed sample categories, suppliers, and ~20 products.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    return reset_database(yes=args.yes, with_sample_data=args.with_sample_data)


if __name__ == "__main__":
    raise SystemExit(main())
