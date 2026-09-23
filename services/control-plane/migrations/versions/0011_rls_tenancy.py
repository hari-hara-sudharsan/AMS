"""Row-level security (RLS) tenancy scaffolding — defense-in-depth, INERT by default.

Revision ID: 0011
Revises: 0010 (langfuse_ssot)
Create Date: 2026-07-01

Why this exists
---------------
Multi-tenancy in AEP is enforced primarily at the application layer: every read
model query already filters by ``project_key``. This migration adds Postgres
row-level security (RLS) as a SECOND, independent layer (defense-in-depth) on the
two tenant-scoped analytics tables — ``llm_call_facts`` and ``langfuse_scores`` —
so that a future misconfigured query cannot silently leak cross-tenant rows.

INERT by default — this migration changes NOTHING you can observe today
-----------------------------------------------------------------------
Getting RLS wrong is catastrophic: ``FORCE ROW LEVEL SECURITY`` with no scoping
GUC set makes every dashboard read return ZERO rows. This migration is written to
be strictly non-breaking:

  1. We ``ENABLE`` (NOT ``FORCE``) RLS. Postgres exempts the table OWNER and any
     BYPASSRLS/superuser role from policy checks when RLS is merely ENABLED. The
     app currently connects as the owning/migration role, so its reads are
     unaffected — policies are simply not evaluated for it.
  2. The policy itself is permissive AND self-defeating when unconfigured: the
     scoping GUC ``app.project_key`` is read with ``current_setting(..., true)``
     (``missing_ok=true`` — returns NULL instead of erroring when the GUC was
     never SET). When that GUC is NULL or empty, the ``USING`` clause evaluates
     to TRUE for every row, i.e. it returns ALL rows. Only when a caller
     deliberately sets ``app.project_key`` (via the helper below) does the policy
     restrict to matching rows.

Net effect: enabling this migration does not change any current read result. It
lays the wiring so that FULL enforcement later becomes a small, deliberate,
reviewable change rather than a schema migration.

Setting the GUC per transaction
--------------------------------
Use ``economics.database.apply_project_scope(session, project_key)`` which runs
``SELECT set_config('app.project_key', :pk, true)`` — the ``true`` third arg makes
it transaction-local (``SET LOCAL`` semantics), which is mandatory under PgBouncer
transaction pooling so the setting cannot leak to another pooled client. It is
parameterized (injection-safe); a literal ``SET LOCAL app.project_key = ...``
cannot bind parameters.

FULL ENFORCEMENT — deliberate, gated follow-on (NOT enabled here)
-----------------------------------------------------------------
Turning this from "wiring" into "enforcement" is a separate, reviewed change with
its own migration + rollout. That gated step must, in order:

  1. Make ``project_key`` NOT NULL on both tables (RLS on a NULLable scoping
     column is a leak vector).
  2. Run the application under a role that is NEITHER the table owner NOR
     BYPASSRLS (owner/superuser bypass ENABLE-only RLS entirely).
  3. Guarantee EVERY read transaction calls ``apply_project_scope(...)`` before
     any SELECT, so the GUC is always set to the caller's tenant.
  4. Replace the permissive OR-unset policy with a strict one — drop the
     ``current_setting(...) IS NULL OR ... = ''`` escape hatch so an unset GUC no
     longer returns all rows.
  5. Add a RESTRICTIVE deny-by-default policy so any table lacking a matching
     permissive policy denies rather than allows.
  6. ``ALTER TABLE ... FORCE ROW LEVEL SECURITY`` so even the owner is subject to
     policies.

None of steps 1–6 happen in this migration. This file is purely the inert,
non-breaking scaffold.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

# Tenant-scoped analytics tables that receive RLS wiring. Both carry a
# ``project_key`` text column that the policy scopes against.
_RLS_TABLES = ("llm_call_facts", "langfuse_scores")


def upgrade() -> None:
    # For each table: ENABLE (not FORCE) RLS, then attach a permissive policy that
    # returns ALL rows while the app.project_key GUC is unset/empty, and only
    # restricts to matching project_key once a caller sets it. This is INERT for
    # current app connections (owner bypasses ENABLE-only RLS) and non-breaking
    # even if the app later runs under a non-owner role (unset GUC = all rows).
    for table in _RLS_TABLES:
        op.execute(sa.text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))
        op.execute(sa.text(
            f"CREATE POLICY p_{table}_project ON {table}\n"
            f"  USING (\n"
            f"    current_setting('app.project_key', true) IS NULL\n"
            f"    OR current_setting('app.project_key', true) = ''\n"
            f"    OR project_key = current_setting('app.project_key', true)\n"
            f"  )"
        ))


def downgrade() -> None:
    # Reverse in safe order: drop the policy first, then disable RLS on the table.
    for table in _RLS_TABLES:
        op.execute(sa.text(f"DROP POLICY IF EXISTS p_{table}_project ON {table}"))
        op.execute(sa.text(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY"))
