"""Add a plain (timestamp) index on langfuse_scores so the retention/eviction DELETE predicate (WHERE timestamp < cutoff) is sargable. Supports the bounded-rolling-window mirror (mirror acts as a cache, not an unbounded replica).

Revision ID: 0013
Revises: 0012 (langfuse_scores_lean)
Create Date: 2026-07-02

Why a bare (timestamp) index
----------------------------
The retention eviction runs::

    DELETE FROM langfuse_scores
    WHERE id IN (
        SELECT id FROM langfuse_scores
        WHERE timestamp < :cutoff
        ORDER BY timestamp
        LIMIT :n
    )

The only pre-existing timestamp index is the composite
``ix_langfuse_scores_project_time`` on ``(project_key, timestamp DESC)`` from
0010. Because its leading column is ``project_key``, it does not serve a
project-unscoped ``WHERE timestamp < X`` predicate — Postgres cannot seek on
``timestamp`` alone through that index. A plain btree on ``(timestamp)`` makes
the eviction predicate sargable and lets the ``ORDER BY timestamp LIMIT :n``
walk the index in order, keeping the mirror a bounded rolling window (a cache,
not an unbounded replica).
"""
from __future__ import annotations

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Plain btree on (timestamp) so the retention/eviction predicate
    # (WHERE timestamp < cutoff ... ORDER BY timestamp LIMIT n) is sargable.
    # IF NOT EXISTS keeps re-runs safe.
    op.execute("CREATE INDEX IF NOT EXISTS ix_langfuse_scores_timestamp ON langfuse_scores (timestamp)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_langfuse_scores_timestamp")
