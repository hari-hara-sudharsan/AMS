"""
clear_project.py — Delete ALL data for one project_key without touching others.

Usage
-----
  # Dry-run (shows what would be deleted):
  uv run scripts/clear_project.py trip-concierge --dry-run

  # Live run (asks for confirmation):
  uv run scripts/clear_project.py trip-concierge

  # Skip confirmation:
  uv run scripts/clear_project.py trip-concierge --yes

What it deletes
---------------
  discovered_agents         WHERE project_key = <key>
  llm_call_facts            WHERE project_key = <key>
  llm_call_rollups_daily    WHERE project_key = <key>
  overview_metric_snapshots WHERE project_key = <key>
  economics_metrics_cache   WHERE project_key = <key>   (if column exists)
  LiteLLM_SpendLogs         WHERE request_tags contains ae.project:<key>
  LiteLLM_DailyTagSpend     WHERE tag = 'ae.project:<key>'  (exact match)
  projects + CASCADE        WHERE key = <key>  ->  auto-deletes action_items,
                            action_item_history, agents, api_keys, feature_*,
                            budgets, routing_tables, policies via FK CASCADE.
                            (control-plane keys these tables off projects.id,
                            NOT project_key -- there is no project_key column
                            on action_items/action_item_history at all.)
                            No-op if the project was never registered in
                            control-plane; the economics-side rows above are
                            still deleted correctly in that case.

Does NOT touch
--------------
  ingestion_checkpoint      global watermark - not project-scoped
  metrics_sync_state        global sync state - not project-scoped
  alembic_version           schema state
  LiteLLM_DailyTeamSpend / LiteLLM_DailyUserSpend - keyed by LiteLLM's own
                            team_id/user_id, unrelated to ae.project; there is
                            no correct project-scoped filter for these tables
  Any row belonging to another project
"""
from __future__ import annotations

import argparse
import asyncio
import os
import re
import sys
from pathlib import Path

# Windows terminals default stdout/stderr to the legacy console codepage
# (cp1252 on this machine), which cannot encode the Unicode symbols below
# (warning sign, check mark) and crashes with UnicodeEncodeError mid-run --
# seen here specifically on the "delete confirmation" warning line, i.e.
# right before the destructive step. Force UTF-8 unconditionally.
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

# ── .env loader ──────────────────────────────────────────────────────────────
def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r'^([A-Z_][A-Z0-9_]*)\s*=\s*(.*)$', line)
        if m:
            os.environ.setdefault(m.group(1), m.group(2).strip().strip('"').strip("'"))

_REPO_ROOT = Path(__file__).resolve().parent.parent
_load_dotenv(_REPO_ROOT / ".env")

# ── Colours ───────────────────────────────────────────────────────────────────
_R = "\033[0m"; _RED = "\033[31m"; _YEL = "\033[33m"; _GRN = "\033[32m"
_CYN = "\033[36m"; _BLD = "\033[1m"
def _c(col: str, t: str) -> str: return f"{col}{t}{_R}"

# ── asyncpg DSN helper (same as clear_db.py) ─────────────────────────────────
def _asyncpg_dsn(raw: str) -> tuple[str, bool]:
    url = raw.strip()
    url = re.sub(r'^postgresql\+\w+://', 'postgresql://', url)
    url = re.sub(r'^postgres://', 'postgresql://', url)
    ssl_required = False
    def _strip_ssl(m: re.Match) -> str:
        nonlocal ssl_required
        if m.group(2).lower() in ('require', 'true', '1', 'verify-ca', 'verify-full'):
            ssl_required = True
        return ''
    url = re.sub(r'[&?](ssl|sslmode)=([^&]+)', _strip_ssl, url)
    url = re.sub(r'\?$', '', url); url = re.sub(r'&$', '', url)
    return url, ssl_required


async def _count(conn, sql: str, *args) -> int:
    row = await conn.fetchrow(sql, *args)
    return row[0] if row else 0


async def _column_exists(conn, table: str, column: str) -> bool:
    row = await conn.fetchrow(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_schema='public' AND table_name=$1 AND column_name=$2",
        table, column,
    )
    return row is not None


async def _table_exists(conn, table: str) -> bool:
    row = await conn.fetchrow(
        "SELECT 1 FROM information_schema.tables "
        "WHERE table_schema='public' AND table_name=$1", table,
    )
    return row is not None


async def run(project_key: str, yes: bool, dry_run: bool) -> int:
    raw_url = os.environ.get("DATABASE_URL", "").strip()
    if not raw_url:
        print(_c(_RED, "ERROR: DATABASE_URL not set and not found in .env"))
        return 1

    dsn, ssl_req = _asyncpg_dsn(raw_url)
    try:
        import asyncpg
    except ImportError:
        print(_c(_RED, "ERROR: asyncpg not found — activate the project venv first."))
        return 1

    kwargs: dict = {}
    if ssl_req:
        import ssl as _ssl
        kwargs["ssl"] = _ssl.create_default_context()

    print(_c(_CYN, f"\nConnecting to Postgres …"))
    try:
        conn = await asyncpg.connect(dsn, **kwargs)
    except Exception as exc:
        print(_c(_RED, f"ERROR: Could not connect: {exc}"))
        return 1

    try:
        # ── Resolve projects.id ──────────────────────────────────────────────
        # control-plane's action_items / action_item_history / api_keys / budgets /
        # policies / routing_tables / feature_* tables key off projects.id (UUID FK,
        # ondelete=CASCADE) -- NOT project_key (that text column only exists on the
        # economics read-model tables: llm_call_facts, llm_call_rollups_daily,
        # overview_metric_snapshots, discovered_agents). Resolve it once up front;
        # None means no control-plane project row exists for this key (economics-
        # only data, e.g. a no-SDK project that was never registered).
        project_row = await conn.fetchrow("SELECT id FROM projects WHERE key=$1", project_key)
        project_id = project_row["id"] if project_row else None

        # ── Count what exists ────────────────────────────────────────────────
        print(_c(_BLD, f"\nCounting rows for project_key='{project_key}' …\n"))

        counts: dict[str, int] = {}

        counts["discovered_agents"] = await _count(
            conn, 'SELECT COUNT(*) FROM discovered_agents WHERE project_key=$1', project_key)

        if project_id is not None:
            counts["action_items"] = await _count(
                conn, 'SELECT COUNT(*) FROM action_items WHERE project_id=$1', project_id)

            counts["action_item_history"] = await _count(
                conn, 'SELECT COUNT(*) FROM action_item_history WHERE project_id=$1', project_id)
        else:
            counts["action_items"] = 0
            counts["action_item_history"] = 0

        counts["llm_call_facts"] = await _count(
            conn, 'SELECT COUNT(*) FROM llm_call_facts WHERE project_key=$1', project_key)

        counts["llm_call_rollups_daily"] = await _count(
            conn, 'SELECT COUNT(*) FROM llm_call_rollups_daily WHERE project_key=$1', project_key)

        counts["overview_metric_snapshots"] = await _count(
            conn, 'SELECT COUNT(*) FROM overview_metric_snapshots WHERE project_key=$1', project_key)

        # economics_metrics_cache may or may not have project_key
        if await _column_exists(conn, "economics_metrics_cache", "project_key"):
            counts["economics_metrics_cache"] = await _count(
                conn, 'SELECT COUNT(*) FROM economics_metrics_cache WHERE project_key=$1', project_key)
        else:
            counts["economics_metrics_cache"] = 0

        # LiteLLM_SpendLogs: request_tags is a jsonb array of "k:v" strings
        if await _table_exists(conn, "LiteLLM_SpendLogs"):
            counts["LiteLLM_SpendLogs"] = await _count(
                conn,
                """SELECT COUNT(*) FROM "LiteLLM_SpendLogs"
                   WHERE request_tags IS NOT NULL
                     AND request_tags::text LIKE $1""",
                f"%ae.project:{project_key}%")
        else:
            counts["LiteLLM_SpendLogs"] = 0

        # LiteLLM_DailyTagSpend: one row per (tag "k:v" string, date) -- match the
        # project tag exactly (verified live schema: no entity_type/entity_id
        # column exists on this or the other Daily*Spend tables). DailyTeamSpend/
        # DailyUserSpend key off LiteLLM's own team_id/user_id, which have no
        # relationship to ae.project -- there is nothing correct to delete there,
        # so they are intentionally not touched by this script.
        if await _table_exists(conn, "LiteLLM_DailyTagSpend"):
            counts["LiteLLM_DailyTagSpend"] = await _count(
                conn,
                'SELECT COUNT(*) FROM "LiteLLM_DailyTagSpend" WHERE tag=$1',
                f"ae.project:{project_key}")
        else:
            counts["LiteLLM_DailyTagSpend"] = 0

        # projects row (and its FK-CASCADE children)
        counts["projects (+ CASCADE children)"] = await _count(
            conn, "SELECT COUNT(*) FROM projects WHERE key=$1", project_key)

        # Print summary
        total = 0
        for name, n in counts.items():
            if n > 0:
                print(f"  {name:<42} {_c(_RED, f'{n:>8,}')} rows")
                total += n
            else:
                print(f"  {name:<42} {'0':>8}")
        print(f"\n  {'TOTAL':<42} {_BLD}{total:>8,}{_R}")

        if total == 0:
            print(_c(_GRN, f"\nNo data found for project '{project_key}' — nothing to do.\n"))
            return 0

        if dry_run:
            print(_c(_CYN, "\n[dry-run] No changes made.\n"))
            return 0

        # ── Confirm ──────────────────────────────────────────────────────────
        if not yes:
            print()
            print(_c(_YEL, f"  ⚠  This will permanently delete all {total:,} rows for project '{project_key}'."))
            print(_c(_YEL,  "     Other projects are NOT affected. Schema is preserved."))
            print(_c(_YEL,  "     This action CANNOT be undone.\n"))
            answer = input("  Type 'yes' to confirm, anything else to abort: ").strip().lower()
            if answer != "yes":
                print(_c(_CYN, "\n  Aborted — no changes made.\n"))
                return 0

        # ── Delete ───────────────────────────────────────────────────────────
        print(_c(_CYN, "\n  Deleting …"))
        async with conn.transaction():
            # action_items / action_item_history are NOT deleted explicitly here:
            # both key off projects.id with ondelete=CASCADE (action_item_history
            # also cascades from action_items.id), so step 7's DELETE FROM projects
            # below removes them automatically. Doing it explicitly would need
            # project_id (resolved above), not project_key -- those tables have no
            # project_key column.

            # 3. discovered_agents
            n = await conn.execute('DELETE FROM discovered_agents WHERE project_key=$1', project_key)
            print(f"  discovered_agents           {n}")

            # 4. Analytics tables
            n = await conn.execute('DELETE FROM llm_call_facts WHERE project_key=$1', project_key)
            print(f"  llm_call_facts              {n}")

            n = await conn.execute('DELETE FROM llm_call_rollups_daily WHERE project_key=$1', project_key)
            print(f"  llm_call_rollups_daily      {n}")

            n = await conn.execute('DELETE FROM overview_metric_snapshots WHERE project_key=$1', project_key)
            print(f"  overview_metric_snapshots   {n}")

            if await _column_exists(conn, "economics_metrics_cache", "project_key"):
                n = await conn.execute(
                    'DELETE FROM economics_metrics_cache WHERE project_key=$1', project_key)
                print(f"  economics_metrics_cache     {n}")

            # 5. LiteLLM spend logs
            if await _table_exists(conn, "LiteLLM_SpendLogs"):
                n = await conn.execute(
                    """DELETE FROM "LiteLLM_SpendLogs"
                       WHERE request_tags IS NOT NULL
                         AND request_tags::text LIKE $1""",
                    f"%ae.project:{project_key}%")
                print(f"  LiteLLM_SpendLogs           {n}")

            # 6. LiteLLM_DailyTagSpend (exact tag match; see counting section above
            #    for why DailyTeamSpend/DailyUserSpend are not touched).
            if await _table_exists(conn, "LiteLLM_DailyTagSpend"):
                n = await conn.execute(
                    'DELETE FROM "LiteLLM_DailyTagSpend" WHERE tag=$1',
                    f"ae.project:{project_key}")
                print(f"  LiteLLM_DailyTagSpend       {n}")

            # 7. projects CASCADE (handles action_items, action_item_history,
            #    agents, api_keys, feature_*, budgets, routing_tables, policies
            #    automatically via FK ondelete=CASCADE). No-op (0 rows) if this
            #    project was never registered in control-plane -- economics-side
            #    data above is still cleared correctly regardless.
            n = await conn.execute('DELETE FROM projects WHERE key=$1', project_key)
            print(f"  projects (+ CASCADE)        {n}")
            if project_id is None:
                print(_c(_YEL, "    (no control-plane project row existed for this key)"))

        print(_c(_GRN, f"\n  ✓ Done — all data for project '{project_key}' removed.\n"))
        return 0

    finally:
        await conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Delete all data for one AEP project without touching others.",
    )
    parser.add_argument("project_key", help="The project key to delete (e.g. trip-concierge)")
    parser.add_argument("--yes", "-y", action="store_true", help="Skip confirmation prompt.")
    parser.add_argument("--dry-run", action="store_true", help="Show counts only, no changes.")
    args = parser.parse_args()

    rc = asyncio.run(run(args.project_key, args.yes, args.dry_run))
    sys.exit(rc)


if __name__ == "__main__":
    main()
