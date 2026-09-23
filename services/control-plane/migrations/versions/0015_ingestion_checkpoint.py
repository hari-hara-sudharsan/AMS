"""Ingestion consistency checkpoint: a durable lower-bound cutoff so syncs never re-ingest data older than this after a manual DB clear. Deliberately excluded from scripts/clear_db.py's truncate list; clear_db.py stamps it to now() atomically with the TRUNCATE.

Revision ID: 0015
Revises: 0014 (add_hash_columns)
Create Date: 2026-07-02
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ingestion_checkpoint",
        sa.Column("scope", sa.Text(), nullable=False),
        sa.Column("cutoff_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("scope"),
    )


def downgrade() -> None:
    op.drop_table("ingestion_checkpoint")
