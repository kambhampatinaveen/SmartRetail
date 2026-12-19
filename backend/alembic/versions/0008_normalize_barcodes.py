"""Normalize existing product barcodes safely and report any duplicates.

Revision ID: 0008_normalize_barcodes
Revises: 0007_product_created_by
Create Date: 2026-12-19
"""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from app.core.barcode import normalize_barcode

revision: str = "0008_normalize_barcodes"
down_revision: Union[str, None] = "0007_product_created_by"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic.runtime.migration")


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT id, shop_id, name, barcode FROM products ORDER BY id ASC")
    ).all()

    by_shop_norm: dict[tuple[int, str], list[tuple[int, str, str]]] = defaultdict(list)
    for pid, shop_id, name, raw_bc in rows:
        norm = normalize_barcode(raw_bc)
        by_shop_norm[(shop_id, norm)].append((pid, name, raw_bc))

    duplicates = {k: v for k, v in by_shop_norm.items() if len(v) > 1}
    if duplicates:
        for (shop_id, norm), entries in duplicates.items():
            msg = (
                f"[0008_normalize_barcodes] Duplicate barcode '{norm}' in shop {shop_id}: "
                f"{entries} (leaving rows intact for manual review)."
            )
            logger.warning(msg)
            print(msg)

    for (shop_id, norm), entries in by_shop_norm.items():
        if len(entries) != 1 or not norm:
            continue
        pid, _name, raw_bc = entries[0]
        if raw_bc != norm:
            bind.execute(
                sa.text("UPDATE products SET barcode = :bc WHERE id = :id"),
                {"bc": norm, "id": pid},
            )


def downgrade() -> None:
    # Normalization is safe and non-destructive; no automatic reversal needed.
    pass
