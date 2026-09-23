"""Add metrics read-model tables.

Revision ID: 0007
Revises: 0006 (feature_model_overrides)
Create Date: 2026-06-24
"""
from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "llm_call_facts",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("source_request_id", sa.Text(), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("project_key", sa.Text(), nullable=False),
        sa.Column("feature", sa.Text(), nullable=True),
        sa.Column("team", sa.Text(), nullable=True),
        sa.Column("agent_name", sa.Text(), nullable=True),
        sa.Column("environment", sa.Text(), nullable=True),
        sa.Column("session_id", sa.Text(), nullable=True),
        sa.Column("task_id", sa.Text(), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("model_group", sa.Text(), nullable=True),
        sa.Column("provider", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("start_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("spend_usd", sa.Numeric(18, 8), nullable=False, server_default=sa.text("0")),
        sa.Column("input_tokens", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("output_tokens", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("total_tokens", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("cache_hit", sa.Boolean(), nullable=True),
        sa.Column("cache_key", sa.Text(), nullable=True),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("request_tags", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source", "source_request_id", name="uq_llm_call_facts_source_request"),
    )
    op.create_index("ix_llm_call_facts_project_time", "llm_call_facts", ["project_key", sa.text("start_time DESC")])
    op.create_index("ix_llm_call_facts_project_feature_time", "llm_call_facts", ["project_key", "feature", sa.text("start_time DESC")])
    op.create_index("ix_llm_call_facts_project_team_time", "llm_call_facts", ["project_key", "team", sa.text("start_time DESC")])
    op.create_index("ix_llm_call_facts_project_agent_time", "llm_call_facts", ["project_key", "agent_name", sa.text("start_time DESC")])
    op.create_index("ix_llm_call_facts_project_model_time", "llm_call_facts", ["project_key", "model", sa.text("start_time DESC")])

    op.create_table(
        "llm_call_rollups_daily",
        sa.Column("bucket_date", sa.Date(), nullable=False),
        sa.Column("project_key", sa.Text(), nullable=False),
        sa.Column("feature", sa.Text(), nullable=False, server_default=""),
        sa.Column("team", sa.Text(), nullable=False, server_default=""),
        sa.Column("agent_name", sa.Text(), nullable=False, server_default=""),
        sa.Column("environment", sa.Text(), nullable=False, server_default=""),
        sa.Column("model", sa.Text(), nullable=False, server_default=""),
        sa.Column("provider", sa.Text(), nullable=False, server_default=""),
        sa.Column("call_count", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("error_count", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("total_spend_usd", sa.Numeric(18, 8), nullable=False, server_default=sa.text("0")),
        sa.Column("input_tokens", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("output_tokens", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("total_tokens", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("cache_hit_count", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("p50_duration_ms", sa.Integer(), nullable=True),
        sa.Column("p95_duration_ms", sa.Integer(), nullable=True),
        sa.Column("p99_duration_ms", sa.Integer(), nullable=True),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("bucket_date", "project_key", "feature", "team", "agent_name", "environment", "model", "provider"),
    )
    op.create_index("ix_llm_call_rollups_daily_project_date", "llm_call_rollups_daily", ["project_key", "bucket_date"])

    op.create_table(
        "overview_metric_snapshots",
        sa.Column("project_key", sa.Text(), nullable=False),
        sa.Column("window", sa.Text(), nullable=False),
        sa.Column("window_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_to", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("source_watermark", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_stale", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.PrimaryKeyConstraint("project_key", "window"),
    )

    op.create_table(
        "metrics_sync_state",
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("last_seen_start_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen_request_id", sa.Text(), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("rows_processed", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("source"),
    )


def downgrade() -> None:
    op.drop_table("metrics_sync_state")
    op.drop_table("overview_metric_snapshots")
    op.drop_index("ix_llm_call_rollups_daily_project_date", table_name="llm_call_rollups_daily")
    op.drop_table("llm_call_rollups_daily")
    op.drop_index("ix_llm_call_facts_project_model_time", table_name="llm_call_facts")
    op.drop_index("ix_llm_call_facts_project_agent_time", table_name="llm_call_facts")
    op.drop_index("ix_llm_call_facts_project_team_time", table_name="llm_call_facts")
    op.drop_index("ix_llm_call_facts_project_feature_time", table_name="llm_call_facts")
    op.drop_index("ix_llm_call_facts_project_time", table_name="llm_call_facts")
    op.drop_table("llm_call_facts")