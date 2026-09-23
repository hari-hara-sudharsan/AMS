"""Backfill action_items.est_savings_usd_yr to the savings-band MID (point estimate).

Revision ID: 0017
Revises: 0016 (economics_hotpath_indexes)
Create Date: 2026-07-02

Semantic change (locked decision)
---------------------------------
``action_items.est_savings_usd_yr`` previously meant the *conservative band low*
(``payload.savings_band.low``). It now means the **engine point estimate =
``payload.savings_band.mid``**. The Action-Item Engine's rule writers have been
updated so newly-created / regenerated items store ``savings_band.mid`` in this
column at write time; this migration brings EXISTING rows into line with the new
semantics in one shot so the dashboard/reporting figures are consistent across
old and new items.

Data model
----------
- ``est_savings_usd_yr`` is ``Numeric(14, 2)`` (migration 0001).
- ``payload`` is JSONB (migration 0001), so ``->`` / ``->>`` are used directly.
  The band lives at ``payload->'savings_band'->>'mid'`` (and ``'low'``).

Backfill
--------
We update only rows whose payload actually carries a numeric ``mid``. The regex
guard ``~ '^[0-9.]+$'`` rejects non-numeric / null / signed / scientific values
so the ``::numeric`` cast can never raise mid-migration. The text->``numeric``
cast is used (not ``::float``) to land losslessly in the ``Numeric(14, 2)``
column. Rows without a band (or without a numeric ``mid``) are left UNTOUCHED —
they keep whatever value they already had.

Downgrade (best-effort, lossy-safe)
-----------------------------------
We cannot recover the pre-migration value (it was overwritten), so downgrade
restores the *conservative band low* from ``payload->'savings_band'->>'low'``
where a numeric ``low`` exists — the same conservative semantics the column
carried before this migration. This is intentionally best-effort: rows without a
numeric ``low`` are left at their current (mid) value rather than nulled, which
is lossy-safe (a slightly-high estimate is preferable to destroying data).
"""
from __future__ import annotations

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Backfill existing rows to the band MID point estimate. Numeric-guarded so
    # the ::numeric cast is always safe; rows without a numeric mid stay as-is.
    op.execute(
        "UPDATE action_items "
        "SET est_savings_usd_yr = (payload->'savings_band'->>'mid')::numeric "
        "WHERE payload->'savings_band'->>'mid' IS NOT NULL "
        "AND (payload->'savings_band'->>'mid') ~ '^[0-9.]+$'"
    )


def downgrade() -> None:
    # Best-effort, lossy-safe: restore the conservative band LOW where present.
    # The original pre-migration value was overwritten and is unrecoverable.
    op.execute(
        "UPDATE action_items "
        "SET est_savings_usd_yr = (payload->'savings_band'->>'low')::numeric "
        "WHERE payload->'savings_band'->>'low' IS NOT NULL "
        "AND (payload->'savings_band'->>'low') ~ '^[0-9.]+$'"
    )
