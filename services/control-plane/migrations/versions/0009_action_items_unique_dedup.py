"""Enforce action_items dedup invariant with a UNIQUE partial index.

Revision ID: 0009
Revises: 0008
Create Date: 2026-06-30

Background
----------
``action_items_dedup_idx`` (from 0001) was a NON-unique partial index with
predicate ``status = 'open'``. The AIE dedup_check, however, treats an item as
a duplicate when one already exists with ``status IN ('open', 'applied')``. So
the index neither fully served that lookup nor prevented logical duplicates —
nothing at the DB level stopped two rows sharing ``(project_id, kind,
scope_hash)`` among open/applied. An additive data migration (INSERT ... ON
CONFLICT (id) DO NOTHING) duplicates by *id* only, so it silently created
logical duplicates that surfaced as repeated cards on the Optimize / Governance
pages.

This migration:
  1. Defensively collapses any existing logical duplicates (keep the most
     meaningful row per group, demote the rest to ``dismissed``) so the unique
     index can be built on any DB state. On an already-clean DB this is a no-op.
  2. Replaces the non-unique index with a UNIQUE partial index over
     ``status IN ('open', 'applied')`` — the exact invariant dedup_check
     assumes — which also serves the lookup query optimally.

Additive/idempotent: same index name, no table or column changes.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()

    # 1. Collapse logical duplicates so the UNIQUE index can be created. Keep one
    #    row per (project_id, kind, scope_hash) among open/applied — prefer an
    #    applied row, then the one with the most history (acted-upon), then the
    #    oldest — and demote the rest to 'dismissed'. No-op on a clean DB.
    conn.execute(
        sa.text(
            """
            WITH ranked AS (
                SELECT a.id,
                       row_number() OVER (
                           PARTITION BY a.project_id, a.kind, a.scope_hash
                           ORDER BY (a.status = 'applied') DESC,
                                    (SELECT count(*) FROM action_item_history h
                                     WHERE h.action_item_id = a.id) DESC,
                                    a.created_at ASC
                       ) AS rn
                FROM action_items a
                WHERE a.status IN ('open', 'applied')
                  AND a.scope_hash IS NOT NULL
            )
            UPDATE action_items
               SET status = 'dismissed', resolved_at = now()
             WHERE id IN (SELECT id FROM ranked WHERE rn > 1)
            """
        )
    )

    # 2. Swap the non-unique lookup index for a UNIQUE partial index that
    #    enforces the dedup invariant and matches dedup_check's predicate.
    op.drop_index("action_items_dedup_idx", table_name="action_items")
    op.create_index(
        "action_items_dedup_idx",
        "action_items",
        ["project_id", "kind", "scope_hash"],
        unique=True,
        postgresql_where=sa.text("status IN ('open', 'applied')"),
    )


def downgrade() -> None:
    # Restore the original non-unique, open-only index.
    op.drop_index("action_items_dedup_idx", table_name="action_items")
    op.create_index(
        "action_items_dedup_idx",
        "action_items",
        ["project_id", "kind", "scope_hash"],
        postgresql_where=sa.text("status = 'open'"),
    )
