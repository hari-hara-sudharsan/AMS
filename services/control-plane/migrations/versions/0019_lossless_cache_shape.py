"""Lossless compression modes + cache-shape settings + provider cache evidence.

Three related additions for the lossless-compression / cache-shaped-prompts levers:

1. feature_compression_settings.mode — which engine the applied compression uses:
   'aggressive' (LLMLingua-2, lossy, eval-gated) or 'lossless' (headroom+custom
   structural pipeline). Default 'aggressive' preserves the meaning of every
   pre-existing row.

2. feature_cache_shape_settings — per-feature applied cache-shape reorder. The
   gateway substitutes the stored reordered system prompt when the live prompt's
   SKELETON hash (volatile spans masked) matches skeleton_hash; a mismatch means
   the tenant changed the prompt structurally -> gateway skips + AIE reopens.

3. llm_call_facts.provider_cached_tokens / prompt_prefix_hash — typed evidence
   columns for provider prefix caching (usage.prompt_tokens_details.cached_tokens
   on OpenAI, cache_read_input_tokens on Anthropic) and prefix-stability analysis.
   Also aggregated into llm_call_rollups_daily.provider_cached_tokens.

Revision ID: 0019
Revises: 0018
Create Date: 2026-07-09
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Compression mode (IF NOT EXISTS guard, matching 0014's convention)
    op.execute(
        "ALTER TABLE feature_compression_settings "
        "ADD COLUMN IF NOT EXISTS mode TEXT NOT NULL DEFAULT 'aggressive'"
    )

    # 2. Cache-shape settings
    op.create_table(
        "feature_cache_shape_settings",
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("feature", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("TRUE")),
        sa.Column("skeleton_hash", sa.Text(), nullable=False),
        sa.Column("reordered_prompt", sa.Text(), nullable=False),
        sa.Column("volatile_spans", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("project_id", "feature"),
    )

    # 3. Provider prefix-cache evidence on the read model
    op.execute(
        "ALTER TABLE llm_call_facts "
        "ADD COLUMN IF NOT EXISTS provider_cached_tokens INTEGER NOT NULL DEFAULT 0"
    )
    op.execute(
        "ALTER TABLE llm_call_facts ADD COLUMN IF NOT EXISTS prompt_prefix_hash TEXT"
    )
    op.execute(
        "ALTER TABLE llm_call_rollups_daily "
        "ADD COLUMN IF NOT EXISTS provider_cached_tokens BIGINT NOT NULL DEFAULT 0"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE llm_call_rollups_daily DROP COLUMN IF EXISTS provider_cached_tokens")
    op.execute("ALTER TABLE llm_call_facts DROP COLUMN IF EXISTS prompt_prefix_hash")
    op.execute("ALTER TABLE llm_call_facts DROP COLUMN IF EXISTS provider_cached_tokens")
    op.drop_table("feature_cache_shape_settings")
    op.execute("ALTER TABLE feature_compression_settings DROP COLUMN IF EXISTS mode")
