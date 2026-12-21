"""Idempotent migration stub for scanner_sessions table (matches live DB revision).

Revision ID: 0011_scanner_sessions
Revises: 0010_multi_barcodes
Create Date: 2026-12-19
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0011_scanner_sessions"
down_revision: Union[str, None] = "0010_multi_barcodes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            CREATE TABLE IF NOT EXISTS scanner_sessions (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                shop_id INTEGER NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
                token_hash VARCHAR(128) NOT NULL UNIQUE,
                mode VARCHAR(32) NOT NULL DEFAULT 'pos',
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                expires_at TIMESTAMPTZ NOT NULL,
                last_phone_seen_at TIMESTAMPTZ,
                revoked_at TIMESTAMPTZ
            )
            """
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE IF EXISTS scanner_sessions"))
