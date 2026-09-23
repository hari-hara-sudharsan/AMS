"""
clear_db.py — Truncate ALL AEP Postgres data tables without dropping them.

Uses asyncpg (already in the project venv) — no extra installs required.
Loads DATABASE_URL automatically from the repo-root .env file.

Usage
-----
  # From repo root — shows counts then asks for confirmation:
  python scripts/clear_db.py

  # Skip the confirmation prompt (CI / automation):
  python scripts/clear_db.py --yes

  # Show current row counts only, no changes:
  python scripts/clear_db.py --dry-run

What it does
------------
  TRUNCATE ... RESTART IDENTITY CASCADE on all 16 data tables.
  CASCADE handles FK chains automatically — order doesn't matter.
  alembic_version is intentionally left alone.

Tables cleared (21 total across 5 groups)
------------------------------------------
  LiteLLM spend tables  (root source — cleared first to block sync refill)
    LiteLLM_SpendLogs           raw per-call spend log (primary AEP sync source)
    LiteLLM_DailyTagSpend       daily tag-level aggregates
    LiteLLM_DailyTeamSpend      daily team-level aggregates
    LiteLLM_DailyUserSpend      daily user-level aggregates

  AEP read-model / analytics
    llm_call_facts              raw LLM call facts synced from LiteLLM
    llm_call_rollups_daily      pre-aggregated daily rollups
    overview_metric_snapshots   cached overview bundles per (project, window)
    metrics_sync_state          sync watermarks / last-seen pointers
    economics_metrics_cache     Postgres-backed response cache (AEP runtime table)

  Action items
    action_item_history         status-change audit trail (FK → action_items)
    action_items                open/applied/dismissed optimization actions

  Feature / agent config  (children of projects via FK CASCADE)
    feature_model_overrides
    feature_compression_settings
    feature_cache_settings
    agents
    routing_tables
    policies
    budgets
    api_keys

  Root config
    projects                    project keys / names  (FK → tenants CASCADE)
    tenants                     top-level tenant records

NOT cleared
-----------
  alembic_version               schema migration state — never modify
  ingestion_checkpoint          durable ingestion cutoff watermark

  !!! NEVER add ingestion_checkpoint to _TABLES — it is the durable ingestion
      cutoff; the clear stamps it to now() so cleared data cannot be re-pulled.
      Adding it here would re-break that. !!!
"""
from __future__ import annotations

import argparse
import asyncio
import os
import re
import sys
from pathlib import Path

# ── .env loader (no dotenv required) ────────────────────────────────────────
def _load_dotenv(path: Path) -> None:
    """Parse a simple KEY=value .env file and populate os.environ."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r'^([A-Z_][A-Z0-9_]*)\s*=\s*(.*)$', line)
        if m:
            key = m.group(1)
            val = m.group(2).strip().strip('"').strip("'")
            os.environ.setdefault(key, val)   # respect existing env vars

_REPO_ROOT = Path(__file__).resolve().parent.parent
_load_dotenv(_REPO_ROOT / ".env")

# ── Colour helpers ───────────────────────────────────────────────────────────
_RESET  = "\033[0m"
_RED    = "\033[31m"
_YELLOW = "\033[33m"
_GREEN  = "\033[32m"
_CYAN   = "\033[36m"
_BOLD   = "\033[1m"

def _c(colour: str, text: str) -> str:
    return f"{colour}{text}{_RESET}"


def _economics_base_url() -> str:
    return os.environ.get("ECONOMICS_SERVICE_URL", "http://localhost:8001").rstrip("/")


def _notify_economics(cutoff_iso: str | None) -> None:
    """Best-effort: tell a running economics instance to bust its in-process cutoff cache.

    economics caches the ingestion cutoff in-process (~30s TTL) so it can briefly
    serve pre-clear data. Stamping ingestion_checkpoint in Postgres alone does NOT
    invalidate that cache — so we POST the same cutoff to economics'
    /metrics/ingest-checkpoint endpoint, which re-stamps and busts its caches
    immediately. Failure here is non-fatal: the cutoff is already durable in
    Postgres; economics will pick it up when its cache TTL expires.
    """
    import json
    import urllib.error
    import urllib.request

    url = f"{_economics_base_url()}/metrics/ingest-checkpoint"
    payload: dict = {"reason": "clear_db"}
    if cutoff_iso:
        payload["cutoff_ts"] = cutoff_iso
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            resp.read()
        print(_c(_GREEN, f"  ✓ economics notified — in-process cutoff cache busted ({url})"))
    except Exception as exc:  # noqa: BLE001
        print(_c(_YELLOW,
            f"  ⚠  economics not reachable at {url} — in-process cutoff cache will "
            f"lag up to TTL ({exc})"))

# ── Table manifest ───────────────────────────────────────────────────────────
# Defined in intent-order (analytics → actions → config → root).
# TRUNCATE CASCADE handles FK deps automatically so physical order is cosmetic.
#
# POLICY: NEVER add "ingestion_checkpoint" to this list. It is the durable
# ingestion cutoff watermark — the clear STAMPS it to now() (see the atomic
# TRUNCATE + upsert below) so cleared data cannot be re-pulled by syncs.
# Truncating it would re-break that guarantee. See "NOT cleared" in the docstring.
_TABLES: list[tuple[str, str]] = [
    # (table_name, human description)

    # ── LiteLLM spend tables (root source — must clear FIRST to prevent
    #    AEP sync from immediately refilling everything on next run)
    ("LiteLLM_SpendLogs",           "LiteLLM raw spend log (primary AEP sync source)"),
    ("LiteLLM_DailyTagSpend",       "LiteLLM daily tag-level spend aggregates"),
    ("LiteLLM_DailyTeamSpend",      "LiteLLM daily team-level spend aggregates"),
    ("LiteLLM_DailyUserSpend",      "LiteLLM daily user-level spend aggregates"),

    # ── AEP read-model / analytics (derived from LiteLLM_SpendLogs)
    ("llm_call_facts",              "raw LLM call facts (synced from LiteLLM)"),
    ("langfuse_scores",             "Langfuse eval-scores mirror (SSoT)"),
    ("llm_call_rollups_daily",      "pre-aggregated daily rollups"),
    ("overview_metric_snapshots",   "cached overview bundles"),
    ("metrics_sync_state",          "sync watermarks"),
    ("economics_metrics_cache",     "Postgres-backed metrics response cache"),

    # ── Action items
    ("action_item_history",         "action-item status-change audit log"),
    ("action_items",                "optimization action items"),

    # ── Feature / agent config (children of projects)
    ("feature_model_overrides",       "per-feature model override rules"),
    ("feature_compression_settings",  "per-feature compression toggles"),
    ("feature_cache_settings",        "per-feature cache config"),
    ("agents",                        "agent registry"),
    ("routing_tables",                "routing table snapshots"),
    ("policies",                      "OPA rego policy versions"),
    ("budgets",                       "budget limits"),
    ("api_keys",                      "API key hashes"),

    # ── Root config
    ("projects",                    "project keys / names"),
    ("tenants",                     "top-level tenant records"),
]

_TABLE_NAMES: list[str] = [t[0] for t in _TABLES]

def _asyncpg_dsn(raw: str) -> tuple[str, bool]:
    """
    Convert any postgresql:// or postgres:// URL to a plain asyncpg DSN.
    Strips the SQLAlchemy driver prefix (+asyncpg / +psycopg2) if present.
    Also extracts the ssl/sslmode param (asyncpg needs it as a kwarg, not a
    URL query param — passing it in the URL causes 'parameter ssl cannot be
    changed now').

    Returns (clean_dsn, ssl_required).
    """
    url = raw.strip()
    url = re.sub(r'^postgresql\+\w+://', 'postgresql://', url)
    url = re.sub(r'^postgres://', 'postgresql://', url)

    # Pull out ssl / sslmode query params.
    ssl_required = False
    def _strip_ssl(m: re.Match) -> str:
        nonlocal ssl_required
        val = m.group(2).lower()
        if val in ('require', 'true', '1', 'verify-ca', 'verify-full'):
            ssl_required = True
        return ''
    url = re.sub(r'[&?](ssl|sslmode)=([^&]+)', _strip_ssl, url)
    # Clean up any trailing ? or & left over.
    url = re.sub(r'\?$', '', url)
    url = re.sub(r'&$', '', url)
    return url, ssl_required

# ── Core async logic ─────────────────────────────────────────────────────────
async def _row_counts(conn) -> dict[str, int]:
    counts: dict[str, int] = {}
    for name in _TABLE_NAMES:
        try:
            row = await conn.fetchrow(f'SELECT COUNT(*) AS n FROM "{name}"')  # noqa: S608
            counts[name] = row["n"]
        except Exception:
            counts[name] = -1   # table may not exist on a fresh DB
    return counts


def _print_counts(counts: dict[str, int], header: str) -> None:
    print(f"\n{_BOLD}{header}{_RESET}")
    print(f"  {'Table':<38} {'Rows':>10}   Description")
    print("  " + "-" * 72)
    for name, desc in _TABLES:
        c = counts.get(name, -1)
        if c < 0:
            row_str = f"{'(missing)':>10}"
        elif c > 0:
            row_str = _c(_RED, f"{c:>10,}")
        else:
            row_str = f"{c:>10,}"
        print(f"  {name:<38} {row_str}   {desc}")
    total = sum(v for v in counts.values() if v >= 0)
    print(f"\n  {'TOTAL':<38} {_BOLD}{total:>10,}{_RESET}")


async def run(yes: bool, dry_run: bool) -> int:
    raw_url = os.environ.get("DATABASE_URL", "").strip()
    if not raw_url:
        print(_c(_RED, "ERROR: DATABASE_URL is not set and was not found in .env"))
        return 1

    dsn, ssl_required = _asyncpg_dsn(raw_url)

    try:
        import asyncpg  # already in venv
    except ImportError:
        print(_c(_RED, "ERROR: asyncpg not found — activate the project venv first."))
        return 1

    connect_kwargs: dict = {}
    if ssl_required:
        import ssl as _ssl
        connect_kwargs["ssl"] = _ssl.create_default_context()

    print(_c(_CYAN, f"\nConnecting to Postgres …"))
    try:
        conn = await asyncpg.connect(dsn, **connect_kwargs)
    except Exception as exc:
        print(_c(_RED, f"ERROR: Could not connect: {exc}"))
        return 1

    try:
        # ── Before counts ────────────────────────────────────────────────────
        before = await _row_counts(conn)
        _print_counts(before, "BEFORE — current row counts")

        if dry_run:
            print(_c(_CYAN, "\n[dry-run]  No changes made."))
            print(_c(_CYAN,
                "[dry-run]  Would stamp ingestion_checkpoint(scope='global') to now()."))
            print(_c(_CYAN,
                f"[dry-run]  Would POST {_economics_base_url()}/metrics/ingest-checkpoint "
                "{'reason': 'clear_db', 'cutoff_ts': <now>} to bust economics' in-process "
                "cutoff cache.\n"))
            return 0

        total_before = sum(v for v in before.values() if v >= 0)
        if total_before == 0:
            print(_c(_GREEN, "\nAll tables already empty — nothing to do.\n"))
            return 0

        # ── Confirmation ─────────────────────────────────────────────────────
        if not yes:
            print()
            print(_c(_YELLOW, f"  ⚠  This will DELETE ALL {total_before:,} rows across"
                               f" {len(_TABLE_NAMES)} tables."))
            print(_c(_YELLOW,  "     Schema (tables, indexes, alembic_version) is preserved."))
            print(_c(_YELLOW,  "     This action CANNOT be undone.\n"))
            answer = input("  Type 'yes' to confirm, anything else to abort: ").strip().lower()
            if answer != "yes":
                print(_c(_CYAN, "\n  Aborted — no changes made.\n"))
                return 0

        # ── TRUNCATE + advance ingestion checkpoint (ATOMIC) ─────────────────
        # One statement, CASCADE handles all FK chains, RESTART IDENTITY
        # resets serial/sequence counters to their start values.
        table_list = ", ".join(f'"{n}"' for n in _TABLE_NAMES)
        sql = f"TRUNCATE {table_list} RESTART IDENTITY CASCADE"

        print(_c(_CYAN, f"\n  Truncating {len(_TABLE_NAMES)} tables …"))
        try:
            # asyncpg: both statements run inside a single DB transaction so a
            # crash between them can never leave tables cleared with no updated
            # checkpoint. We stamp ingestion_checkpoint scope='global' to now()
            # so syncs treat clear-time as the lower-bound floor and cleared
            # data cannot be re-pulled.
            #
            # Un-migrated-DB guard choice: if ingestion_checkpoint is missing
            # (migration 0014 not applied) we let the error propagate so the
            # WHOLE transaction — including the TRUNCATE — rolls back. This is
            # the SAFER option: it is unacceptable to clear tables while leaving
            # the cutoff un-stamped, because syncs would then re-pull the just
            # deleted data. Better to abort and force the operator to migrate.
            async with conn.transaction():
                await conn.execute(sql)
                try:
                    await conn.execute(
                        "INSERT INTO ingestion_checkpoint "
                        "(scope, cutoff_ts, updated_at, reason) "
                        "VALUES ('global', now(), now(), 'clear_db') "
                        "ON CONFLICT (scope) DO UPDATE SET "
                        "cutoff_ts = now(), updated_at = now(), reason = 'clear_db'"
                    )
                except Exception as ckpt_exc:
                    print(_c(_RED,
                        "\n  ERROR: could not stamp ingestion_checkpoint "
                        f"({ckpt_exc}).\n"
                        "  ingestion_checkpoint missing — run migration 0014; "
                        "cutoff NOT stamped.\n"
                        "  Rolling back the ENTIRE clear so data cannot be "
                        "re-pulled. Apply migrations, then retry."))
                    raise   # re-raise → rolls back the TRUNCATE too
        except Exception as exc:
            print(_c(_RED, f"\n  ERROR during TRUNCATE/checkpoint: {exc}"))
            return 1

        print(_c(_GREEN,
            f"\n  ingestion checkpoint advanced to now() "
            "(cleared data will not be re-pulled)"))

        # Best-effort: bust a running economics instance's in-process cutoff cache
        # so it stops serving pre-clear data immediately (rather than after TTL).
        # Read the durable cutoff back so economics stamps the exact same value.
        cutoff_iso: str | None = None
        try:
            row = await conn.fetchrow(
                "SELECT cutoff_ts FROM ingestion_checkpoint WHERE scope = 'global'"
            )
            if row is not None and row["cutoff_ts"] is not None:
                cutoff_iso = row["cutoff_ts"].isoformat()
        except Exception:  # noqa: BLE001
            cutoff_iso = None  # economics will stamp its own now() from a null cutoff
        _notify_economics(cutoff_iso)

        # ── After counts ─────────────────────────────────────────────────────
        after = await _row_counts(conn)
        _print_counts(after, "AFTER  — row counts (all should be 0)")

        remaining = sum(v for v in after.values() if v > 0)
        if remaining == 0:
            print(_c(_GREEN, f"\n  ✓ Done — all {len(_TABLE_NAMES)} tables cleared. Schema intact.\n"))
            return 0
        else:
            print(_c(_YELLOW, f"\n  ⚠  {remaining} rows remain (unexpected). Check output above.\n"))
            return 1

    finally:
        await conn.close()


# ── Entry point ───────────────────────────────────────────────────────────────
def main() -> None:
    parser = argparse.ArgumentParser(
        description="Truncate all AEP Postgres data tables (schema preserved).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python scripts/clear_db.py             # interactive confirmation\n"
            "  python scripts/clear_db.py --yes       # skip confirmation (CI)\n"
            "  python scripts/clear_db.py --dry-run   # counts only, no changes\n"
        ),
    )
    parser.add_argument("--yes", "-y", action="store_true",
                        help="Skip the confirmation prompt.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print row counts without making any changes.")
    args = parser.parse_args()

    rc = asyncio.run(run(yes=args.yes, dry_run=args.dry_run))
    sys.exit(rc)


if __name__ == "__main__":
    main()
