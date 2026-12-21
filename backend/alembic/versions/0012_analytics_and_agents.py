"""Add analytics/agent tables, is_demo flags, storefront switches, and new alert types.

Revision ID: 0012_analytics_and_agents
Revises: 0011_scanner_sessions
Create Date: 2026-12-19
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012_analytics_and_agents"
down_revision: Union[str, None] = "0011_scanner_sessions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Extend alert_type enum with AI notification types
    with op.get_context().autocommit_block():
        for val in ("weekly_report", "festival_alert", "stock_plan_due"):
            op.execute(sa.text(f"ALTER TYPE alert_type ADD VALUE IF NOT EXISTS '{val}'"))

    # 2. Create new enum types safely
    for enum_sql in (
        "DO $$ BEGIN CREATE TYPE agent_run_trigger AS ENUM ('SCHEDULE', 'MANUAL', 'EVENT'); EXCEPTION WHEN duplicate_object THEN null; END $$;",
        "DO $$ BEGIN CREATE TYPE agent_run_status AS ENUM ('RUNNING', 'SUCCESS', 'FAILED', 'SKIPPED'); EXCEPTION WHEN duplicate_object THEN null; END $$;",
        "DO $$ BEGIN CREATE TYPE recommendation_type AS ENUM ('STOCK_UP', 'WATCH', 'REDUCE', 'FESTIVAL_STOCK', 'INFO'); EXCEPTION WHEN duplicate_object THEN null; END $$;",
        "DO $$ BEGIN CREATE TYPE recommendation_status AS ENUM ('NEW', 'ACCEPTED', 'DISMISSED'); EXCEPTION WHEN duplicate_object THEN null; END $$;",
        "DO $$ BEGIN CREATE TYPE confidence_level AS ENUM ('HIGH', 'MEDIUM', 'LOW'); EXCEPTION WHEN duplicate_object THEN null; END $$;",
        "DO $$ BEGIN CREATE TYPE festival_tag_source AS ENUM ('MANAGER', 'AGENT_LEARNED'); EXCEPTION WHEN duplicate_object THEN null; END $$;",
    ):
        op.execute(sa.text(enum_sql))

    # 3. Add is_demo flag to products, sales, sale_items, orders, order_items
    for tbl in ("products", "sales", "sale_items", "orders", "order_items"):
        op.execute(
            sa.text(
                f"ALTER TABLE {tbl} ADD COLUMN IF NOT EXISTS is_demo BOOLEAN NOT NULL DEFAULT false"
            )
        )
        op.execute(
            sa.text(
                f"CREATE INDEX IF NOT EXISTS ix_{tbl}_is_demo ON {tbl} (is_demo)"
            )
        )

    # 4. Add storefront visibility toggles to shops
    op.execute(
        sa.text(
            "ALTER TABLE shops ADD COLUMN IF NOT EXISTS show_popular_this_week BOOLEAN NOT NULL DEFAULT true"
        )
    )
    op.execute(
        sa.text(
            "ALTER TABLE shops ADD COLUMN IF NOT EXISTS show_festival_picks BOOLEAN NOT NULL DEFAULT true"
        )
    )

    # 5. Extend ai_reports table
    op.execute(
        sa.text(
            "ALTER TABLE ai_reports ADD COLUMN IF NOT EXISTS agent_key VARCHAR(64) NOT NULL DEFAULT 'legacy'"
        )
    )
    op.execute(
        sa.text("CREATE INDEX IF NOT EXISTS ix_ai_reports_agent_key ON ai_reports (agent_key)")
    )
    op.execute(sa.text("ALTER TABLE ai_reports ADD COLUMN IF NOT EXISTS facts_json JSONB"))
    op.execute(sa.text("ALTER TABLE ai_reports ADD COLUMN IF NOT EXISTS narrative TEXT"))
    op.execute(
        sa.text("ALTER TABLE ai_reports ADD COLUMN IF NOT EXISTS llm_provider_used VARCHAR(40)")
    )
    op.execute(
        sa.text("ALTER TABLE ai_reports ADD COLUMN IF NOT EXISTS confidence confidence_level")
    )
    op.execute(
        sa.text(
            "ALTER TABLE ai_reports ADD COLUMN IF NOT EXISTS includes_demo BOOLEAN NOT NULL DEFAULT false"
        )
    )

    # 6. agent_runs
    agent_run_trigger = postgresql.ENUM(
        "SCHEDULE", "MANUAL", "EVENT", name="agent_run_trigger", create_type=False
    )
    agent_run_status = postgresql.ENUM(
        "RUNNING", "SUCCESS", "FAILED", "SKIPPED", name="agent_run_status", create_type=False
    )
    op.create_table(
        "agent_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("shop_id", sa.Integer(), sa.ForeignKey("shops.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_key", sa.String(length=64), nullable=False),
        sa.Column("trigger", agent_run_trigger, nullable=False),
        sa.Column("status", agent_run_status, nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("params_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_agent_runs_shop_id", "agent_runs", ["shop_id"])
    op.create_index("ix_agent_runs_agent_key", "agent_runs", ["agent_key"])
    op.create_index("ix_agent_runs_status", "agent_runs", ["status"])
    op.create_index("ix_agent_runs_started_at", "agent_runs", ["started_at"])

    # 7. agent_settings
    op.create_table(
        "agent_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("shop_id", sa.Integer(), sa.ForeignKey("shops.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_key", sa.String(length=64), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("schedule_config", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("params_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("shop_id", "agent_key", name="uq_agent_settings_shop_agent_key"),
    )
    op.create_index("ix_agent_settings_shop_id", "agent_settings", ["shop_id"])
    op.create_index("ix_agent_settings_agent_key", "agent_settings", ["agent_key"])

    # 8. festivals
    op.create_table(
        "festivals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("shop_id", sa.Integer(), sa.ForeignKey("shops.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("region", sa.String(length=64), server_default="AP", nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("festival_date", sa.Date(), nullable=False),
        sa.Column("prep_window_days", sa.Integer(), server_default="14", nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("source", sa.String(length=40), server_default="SEED", nullable=False),
        sa.Column("is_approximate", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("shop_id", "name", "year", name="uq_festivals_shop_name_year"),
    )
    op.create_index("ix_festivals_shop_id", "festivals", ["shop_id"])
    op.create_index("ix_festivals_name", "festivals", ["name"])
    op.create_index("ix_festivals_start_date", "festivals", ["start_date"])
    op.create_index("ix_festivals_festival_date", "festivals", ["festival_date"])
    op.create_index("ix_festivals_year", "festivals", ["year"])

    # 9. product_festival_tags
    tag_source = postgresql.ENUM(
        "MANAGER", "AGENT_LEARNED", name="festival_tag_source", create_type=False
    )
    op.create_table(
        "product_festival_tags",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("shop_id", sa.Integer(), sa.ForeignKey("shops.id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=True),
        sa.Column("category_id", sa.Integer(), sa.ForeignKey("categories.id", ondelete="CASCADE"), nullable=True),
        sa.Column("festival_id", sa.Integer(), sa.ForeignKey("festivals.id", ondelete="CASCADE"), nullable=True),
        sa.Column("festival_name", sa.String(length=150), nullable=False),
        sa.Column("source", tag_source, server_default="MANAGER", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "product_id IS NOT NULL OR category_id IS NOT NULL",
            name="ck_product_festival_tags_tag_requires_product_or_category",
        ),
    )
    op.create_index("ix_product_festival_tags_shop_id", "product_festival_tags", ["shop_id"])
    op.create_index("ix_product_festival_tags_product_id", "product_festival_tags", ["product_id"])
    op.create_index("ix_product_festival_tags_category_id", "product_festival_tags", ["category_id"])
    op.create_index("ix_product_festival_tags_festival_id", "product_festival_tags", ["festival_id"])
    op.create_index("ix_product_festival_tags_festival_name", "product_festival_tags", ["festival_name"])

    # 10. ai_recommendations
    rec_type = postgresql.ENUM(
        "STOCK_UP", "WATCH", "REDUCE", "FESTIVAL_STOCK", "INFO", name="recommendation_type", create_type=False
    )
    rec_status = postgresql.ENUM(
        "NEW", "ACCEPTED", "DISMISSED", name="recommendation_status", create_type=False
    )
    conf_level = postgresql.ENUM(
        "HIGH", "MEDIUM", "LOW", name="confidence_level", create_type=False
    )
    op.create_table(
        "ai_recommendations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("shop_id", sa.Integer(), sa.ForeignKey("shops.id", ondelete="CASCADE"), nullable=False),
        sa.Column("report_id", sa.Integer(), sa.ForeignKey("ai_reports.id", ondelete="CASCADE"), nullable=True),
        sa.Column("agent_key", sa.String(length=64), server_default="weekly_sales", nullable=False),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id", ondelete="SET NULL"), nullable=True),
        sa.Column("category_id", sa.Integer(), sa.ForeignKey("categories.id", ondelete="SET NULL"), nullable=True),
        sa.Column("festival_id", sa.Integer(), sa.ForeignKey("festivals.id", ondelete="SET NULL"), nullable=True),
        sa.Column("type", rec_type, nullable=False),
        sa.Column("title", sa.String(length=200), nullable=True),
        sa.Column("suggested_quantity", sa.Integer(), nullable=True),
        sa.Column("current_stock", sa.Integer(), nullable=True),
        sa.Column("reason_text", sa.Text(), nullable=False),
        sa.Column("evidence_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("confidence", conf_level, server_default="LOW", nullable=False),
        sa.Column("status", rec_status, server_default="NEW", nullable=False),
        sa.Column("decided_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dismiss_reason", sa.Text(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("plan_done", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("plan_done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reminder_sent", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_ai_recommendations_shop_id", "ai_recommendations", ["shop_id"])
    op.create_index("ix_ai_recommendations_report_id", "ai_recommendations", ["report_id"])
    op.create_index("ix_ai_recommendations_agent_key", "ai_recommendations", ["agent_key"])
    op.create_index("ix_ai_recommendations_product_id", "ai_recommendations", ["product_id"])
    op.create_index("ix_ai_recommendations_category_id", "ai_recommendations", ["category_id"])
    op.create_index("ix_ai_recommendations_festival_id", "ai_recommendations", ["festival_id"])
    op.create_index("ix_ai_recommendations_type", "ai_recommendations", ["type"])
    op.create_index("ix_ai_recommendations_status", "ai_recommendations", ["status"])


def downgrade() -> None:
    op.drop_table("ai_recommendations")
    op.drop_table("product_festival_tags")
    op.drop_table("festivals")
    op.drop_table("agent_settings")
    op.drop_table("agent_runs")

    for col in ("includes_demo", "confidence", "llm_provider_used", "narrative", "facts_json", "agent_key"):
        op.execute(sa.text(f"ALTER TABLE ai_reports DROP COLUMN IF EXISTS {col}"))

    op.execute(sa.text("ALTER TABLE shops DROP COLUMN IF EXISTS show_festival_picks"))
    op.execute(sa.text("ALTER TABLE shops DROP COLUMN IF EXISTS show_popular_this_week"))

    for tbl in ("order_items", "orders", "sale_items", "sales", "products"):
        op.execute(sa.text(f"DROP INDEX IF EXISTS ix_{tbl}_is_demo"))
        op.execute(sa.text(f"ALTER TABLE {tbl} DROP COLUMN IF EXISTS is_demo"))

    for enum_name in (
        "festival_tag_source",
        "confidence_level",
        "recommendation_status",
        "recommendation_type",
        "agent_run_status",
        "agent_run_trigger",
    ):
        op.execute(sa.text(f"DROP TYPE IF EXISTS {enum_name}"))
