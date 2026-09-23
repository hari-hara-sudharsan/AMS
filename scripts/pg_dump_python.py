"""Data dump/restore for the AEP Postgres DB without pg_dump (asyncpg only).

Dumps every table in the ``public`` schema to CSV (Postgres COPY format) plus
a manifest.json (table -> columns, row count). Schema itself is NOT dumped --
it is rebuilt via control-plane Alembic migrations; this captures the DATA.

Usage:
    uv run scripts/pg_dump_python.py dump   [--out backups/<ts>]
    uv run scripts/pg_dump_python.py restore --in backups/<ts> [--truncate]

DATABASE_URL is read from the environment, falling back to the root .env.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import asyncpg  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        env_file = ROOT / ".env"
        if env_file.exists():
            for line in env_file.read_text(encoding="utf-8").splitlines():
                m = re.match(r"^DATABASE_URL=(.+)$", line.strip())
                if m:
                    url = m.group(1).strip().strip('"').strip("'")
                    break
    if not url:
        raise SystemExit("DATABASE_URL not set and not found in root .env")
    url = url.replace("postgresql+asyncpg://", "postgresql://")
    # asyncpg forwards unknown query params (ssl/sslmode) as startup
    # parameters, which PgBouncer/Postgres reject -- strip them and pass
    # ssl explicitly via the connect() kwarg instead.
    url = re.sub(r"[?&](ssl|sslmode)=[^&]*", "", url)
    return url.rstrip("?&")


async def _connect() -> asyncpg.Connection:
    url = _database_url()
    try:
        return await asyncpg.connect(url)
    except Exception:
        # Managed PostgreSQL usually requires SSL; retry explicitly if the URL lacks sslmode.
        import ssl

        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return await asyncpg.connect(url, ssl=ctx)


async def _list_tables(conn: asyncpg.Connection) -> list[str]:
    rows = await conn.fetch(
        """
        SELECT tablename FROM pg_tables
        WHERE schemaname = 'public'
        ORDER BY tablename
        """
    )
    return [r["tablename"] for r in rows]


async def dump(out_dir: Path) -> None:
    conn = await _connect()
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, dict] = {}
    try:
        tables = await _list_tables(conn)
        print(f"dumping {len(tables)} tables -> {out_dir}")
        for table in tables:
            cols = [
                r["column_name"]
                for r in await conn.fetch(
                    """
                    SELECT column_name FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = $1
                      AND is_generated = 'NEVER'
                    ORDER BY ordinal_position
                    """,
                    table,
                )
            ]
            count = await conn.fetchval(f'SELECT count(*) FROM "{table}"')
            csv_path = out_dir / f"{table}.csv"
            await conn.copy_from_table(
                table,
                columns=cols,
                output=str(csv_path),
                format="csv",
                header=True,
            )
            manifest[table] = {"columns": cols, "rows": int(count)}
            print(f"  {table}: {count} rows")
        (out_dir / "manifest.json").write_text(
            json.dumps(
                {
                    "dumped_at": datetime.now(timezone.utc).isoformat(),
                    "tables": manifest,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        total = sum(t["rows"] for t in manifest.values())
        print(f"done: {total} total rows, manifest.json written")
    finally:
        await conn.close()


async def restore(in_dir: Path, truncate: bool) -> None:
    manifest = json.loads((in_dir / "manifest.json").read_text(encoding="utf-8"))
    conn = await _connect()
    try:
        tables = manifest["tables"]
        # Defer FK checks so insert order doesn't matter.
        async with conn.transaction():
            await conn.execute("SET CONSTRAINTS ALL DEFERRED")
            for table, meta in tables.items():
                csv_path = in_dir / f"{table}.csv"
                if not csv_path.exists():
                    print(f"  {table}: csv missing, skipped")
                    continue
                if truncate:
                    await conn.execute(f'TRUNCATE "{table}" CASCADE')
                try:
                    await conn.copy_to_table(
                        table,
                        columns=meta["columns"],
                        source=str(csv_path),
                        format="csv",
                        header=True,
                    )
                    print(f"  {table}: restored {meta['rows']} rows")
                except Exception as exc:
                    print(f"  {table}: FAILED ({exc})")
                    raise
        print("restore complete")
    finally:
        await conn.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dump")
    d.add_argument("--out", default=None)
    r = sub.add_parser("restore")
    r.add_argument("--in", dest="in_dir", required=True)
    r.add_argument("--truncate", action="store_true")
    args = ap.parse_args()

    if args.cmd == "dump":
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        out = Path(args.out) if args.out else ROOT / "backups" / ts
        asyncio.run(dump(out))
    else:
        asyncio.run(restore(Path(args.in_dir), args.truncate))


if __name__ == "__main__":
    main()
