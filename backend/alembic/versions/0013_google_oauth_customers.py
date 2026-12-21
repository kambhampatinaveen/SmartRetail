"""Add Google OAuth fields to users and create oauth_pending_flows table.

Additive only — does not delete or reset any existing data.

Revision ID: 0013_google_oauth_customers
Revises: 0012_analytics_and_agents
Create Date: 2026-12-21
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0013_google_oauth_customers"
down_revision: Union[str, None] = "0012_analytics_and_agents"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("users", "password_hash", existing_type=sa.String(length=255), nullable=True)
    op.add_column("users", sa.Column("google_sub", sa.String(length=255), nullable=True))
    op.add_column(
        "users",
        sa.Column("auth_provider", sa.String(length=20), server_default="password", nullable=False),
    )
    op.add_column(
        "users",
        sa.Column("email_verified", sa.Boolean(), server_default="false", nullable=False),
    )
    op.create_index("ix_users_google_sub", "users", ["google_sub"], unique=True)

    op.create_table(
        "oauth_pending_flows",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("full_name", sa.String(length=150), nullable=True),
        sa.Column("google_sub", sa.String(length=255), nullable=True),
        sa.Column("next_path", sa.String(length=255), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_oauth_pending_flows_kind", "oauth_pending_flows", ["kind"])
    op.create_index("ix_oauth_pending_flows_token_hash", "oauth_pending_flows", ["token_hash"], unique=True)
    op.create_index("ix_oauth_pending_flows_user_id", "oauth_pending_flows", ["user_id"])
    op.create_index("ix_oauth_pending_flows_expires_at", "oauth_pending_flows", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_oauth_pending_flows_expires_at", table_name="oauth_pending_flows")
    op.drop_index("ix_oauth_pending_flows_user_id", table_name="oauth_pending_flows")
    op.drop_index("ix_oauth_pending_flows_token_hash", table_name="oauth_pending_flows")
    op.drop_index("ix_oauth_pending_flows_kind", table_name="oauth_pending_flows")
    op.drop_table("oauth_pending_flows")

    op.drop_index("ix_users_google_sub", table_name="users")
    op.drop_column("users", "email_verified")
    op.drop_column("users", "auth_provider")
    op.drop_column("users", "google_sub")
    op.alter_column("users", "password_hash", existing_type=sa.String(length=255), nullable=False)
