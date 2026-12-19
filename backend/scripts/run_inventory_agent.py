"""Manual runner for the Inventory Monitoring Agent with time override.

Usage:
    cd backend
    .venv\\Scripts\\python.exe -m scripts.run_inventory_agent --now "2026-12-22T10:00"
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents.inventory_agent import run_scheduled_check  # noqa: E402
from app.core.config import settings  # noqa: E402


def _parse_now(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo(settings.STORE_TIMEZONE))
    return dt.astimezone(timezone.utc)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the Inventory Monitoring Agent as if at a specific timestamp."
    )
    parser.add_argument(
        "--now",
        default=None,
        help='ISO timestamp (e.g. "2026-12-22T10:00"). Naive values use STORE_TIMEZONE.',
    )
    args = parser.parse_args(argv)
    ref_now = _parse_now(args.now)
    stats = run_scheduled_check(now=ref_now)
    print(f"[inventory_agent] Checked at {ref_now.isoformat()} -> {stats}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
