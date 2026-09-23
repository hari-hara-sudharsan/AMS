"""Add prompt_hash to feature_compression_settings and usage_hash to feature_model_overrides.

These columns enable re-trigger detection: when a system prompt or usage pattern changes
after an optimization has been applied, the scheduler detects the hash mismatch and creates
a new action item to reflect the updated conditions.

Revision ID: 0014
Revises: 0013
Create Date: 2026-07-02
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # IF NOT EXISTS guards: safe to run even if someone already added these columns manually.
    op.execute("ALTER TABLE feature_compression_settings ADD COLUMN IF NOT EXISTS prompt_hash TEXT")
    op.execute("ALTER TABLE feature_model_overrides ADD COLUMN IF NOT EXISTS usage_hash TEXT")


def downgrade() -> None:
    op.drop_column("feature_compression_settings", "prompt_hash")
    op.drop_column("feature_model_overrides", "usage_hash")
