"""Trim langfuse_scores mirror to what serving reads + add hot-query covering index.

Revision ID: 0012
Revises: 0011 (rls_tenancy)
Create Date: 2026-07-02

Store only what serving needs
-----------------------------
An audit of every serving path — ``read_model_metrics.py``
(``outcome_scores_from_mirror`` / ``guardrail_breaches_from_mirror``) plus the
P2 sync — showed four columns on ``langfuse_scores`` are WRITTEN by the sync but
NEVER READ by any route. They earn no keep:

  * ``tenant_id``     — never even populated (always NULL). RLS (0011) scopes by
                        ``project_key``, not ``tenant_id``.
  * ``observation_id``— never read by any serving path.
  * ``string_value``  — CATEGORICAL scores only; no route serves categorical
                        today (all served scores are NUMERIC: outcome,
                        guardrail_breach).
  * ``data_type``     — only ever gated ``string_value``; dead once it's gone.

Dropping them keeps the mirror lean and PII-surface minimal. This migration
coordinates with a sync-code change that STOPS writing those four columns; ship
them together.

Covering index for the hot query
--------------------------------
The hot mirror reads (outcome + guardrail) filter by ``name`` and a
``timestamp`` range and are UNSCOPED by project. The existing
``ix_langfuse_scores_name_project`` on ``(name, project_key)`` does not serve
that pattern, so we replace it with ``ix_langfuse_scores_name_time`` on
``(name, timestamp)``.

Retained (used by serving / integrity): ``id``, ``source``,
``source_score_id``, ``trace_id``, ``name``, ``value``, ``project_key``,
``project_id``, ``timestamp``, ``ingested_at``, the
UNIQUE(source, source_score_id) constraint and FK(project_id -> projects). The
``ix_langfuse_scores_project_time`` and ``ix_langfuse_scores_trace`` indexes from
0010 are left untouched.
"""
from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Covering index for the hot, project-unscoped outcome/guardrail queries
    #    that filter by (name, timestamp range).
    op.create_index("ix_langfuse_scores_name_time", "langfuse_scores", ["name", "timestamp"])

    # 2. Drop the (name, project_key) index superseded by the new (name,
    #    timestamp) index for the actual query pattern.
    op.drop_index("ix_langfuse_scores_name_project", table_name="langfuse_scores")

    # 3. Drop the four written-but-never-read columns. None of these are indexed
    #    in 0010 (only project_key/timestamp/trace_id/name are), so the columns
    #    can be dropped directly.
    op.drop_column("langfuse_scores", "tenant_id")
    op.drop_column("langfuse_scores", "observation_id")
    op.drop_column("langfuse_scores", "string_value")
    op.drop_column("langfuse_scores", "data_type")


def downgrade() -> None:
    # Reverse: re-add the four columns (all nullable, matching 0010 types),
    # re-create the (name, project_key) index, and drop the (name, timestamp)
    # covering index.
    op.add_column("langfuse_scores", sa.Column("data_type", sa.Text(), nullable=True))
    op.add_column("langfuse_scores", sa.Column("string_value", sa.Text(), nullable=True))
    op.add_column("langfuse_scores", sa.Column("observation_id", sa.Text(), nullable=True))
    op.add_column("langfuse_scores", sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=True))

    op.create_index("ix_langfuse_scores_name_project", "langfuse_scores", ["name", "project_key"])
    op.drop_index("ix_langfuse_scores_name_time", table_name="langfuse_scores")
