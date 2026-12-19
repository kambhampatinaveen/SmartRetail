"""Safe cleanup script for abandoned unpaid online orders.

Cancels PENDING online orders past `payment_expires_at` and releases reserved stock.

Usage:
    cd backend
    .venv\\Scripts\\python.exe scripts/cleanup_expired_orders.py
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.api.routes.orders import cancel_expired_pending_orders  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402


def main() -> int:
    with SessionLocal() as db:
        cancelled = cancel_expired_pending_orders(db, actor_id=None)
    print(f"Expired orders cleanup complete: cancelled {len(cancelled)} order(s) {cancelled}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
