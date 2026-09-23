"""R6-live — did per-agent tags land in the proxy spend logs under the NEW project?

After run_demo.py (Option A) each ADK agent now carries its own feature/usecase/
agent tags. This connects to litellm_aep and groups the fresh LiteLLM_SpendLogs
rows by (ae.feature, ae.agent_name) for the renamed project, proving three
distinct agents are cost-attributed separately (the whole point of Option A).

Run:
  cd examples/vehicle-diagnostics-agent
  uv run --active python probe_r6_live.py
"""
from __future__ import annotations

import asyncio
import json
import os
import ssl
from collections import Counter
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import asyncpg

ROOT = Path(__file__).parent.parent.parent
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass

PROJECT_TAG = "ae.project:vehicle-diagnostics-peragent"
EXPECTED = {
    ("ae.feature:vehicle-triage", "ae.agent_name:service-advisor"),
    ("ae.feature:fault-diagnosis", "ae.agent_name:diagnostic-agent"),
    ("ae.feature:safety-assessment", "ae.agent_name:urgency-assessor"),
}


def _normalize(url: str) -> tuple[str, object]:
    parts = urlsplit(url)
    q = parse_qs(parts.query)
    use_ssl: object = False
    if "ssl" in q or "sslmode" in q:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        use_ssl = ctx
    port = parts.port or 5432
    clean = f"{parts.scheme}://{parts.username}:{parts.password}@{parts.hostname}:{port}{parts.path}"
    return clean, use_ssl


def _as_tag_list(request_tags: object) -> list[str]:
    if request_tags is None:
        return []
    if isinstance(request_tags, str):
        try:
            request_tags = json.loads(request_tags)
        except json.JSONDecodeError:
            return [request_tags]
    if isinstance(request_tags, list):
        return [str(t) for t in request_tags]
    if isinstance(request_tags, dict):
        return [f"{k}:{v}" for k, v in request_tags.items()]
    return [str(request_tags)]


def _pick(tags: list[str], prefix: str) -> str | None:
    for t in tags:
        if t.startswith(prefix):
            return t
    return None


async def main() -> int:
    url, use_ssl = _normalize(os.environ["DATABASE_URL"])
    db_name = urlsplit(os.environ["DATABASE_URL"]).path.lstrip("/")
    print("=" * 68)
    print(f"R6-live — per-agent spend-log attribution  (db={db_name})")
    print(f"project: {PROJECT_TAG}")
    print("=" * 68)

    conn = await asyncpg.connect(url, ssl=use_ssl, timeout=30)
    try:
        matches: list[list[str]] = []
        for attempt in range(6):
            rows = await conn.fetch(
                '''
                SELECT request_tags
                FROM "LiteLLM_SpendLogs"
                WHERE "startTime" > now() - interval '30 minutes'
                ORDER BY "startTime" DESC
                LIMIT 120
                '''
            )
            matches = [
                _as_tag_list(r["request_tags"])
                for r in rows
                if PROJECT_TAG in _as_tag_list(r["request_tags"])
            ]
            if matches:
                break
            print(f"  no rows yet (attempt {attempt + 1}/6) — async flush; retry 5s…")
            await asyncio.sleep(5)

        ok = True

        def check(name: str, cond: bool) -> None:
            nonlocal ok
            print(f"  [{'PASS' if cond else 'FAIL'}] {name}")
            ok = ok and bool(cond)

        check(f"found spend-log rows for {PROJECT_TAG}", len(matches) > 0)
        if not matches:
            print("-" * 68)
            print("RESULT: FAIL (no rows — proxy flush lag or wrong DB?)")
            return 1

        pairs = Counter(
            (_pick(t, "ae.feature:"), _pick(t, "ae.agent_name:")) for t in matches
        )
        print(f"  matched rows: {len(matches)}")
        print("  per-agent breakdown (feature, agent_name) -> call count:")
        for (feat, agent), n in sorted(pairs.items(), key=lambda kv: str(kv[0])):
            print(f"    {feat:32} {agent:34} x{n}")

        seen = set(pairs)
        for expected in EXPECTED:
            check(f"present: {expected[0]} / {expected[1]}", expected in seen)

        check(
            "three distinct agent identities cost-attributed separately",
            len({p for p in seen if p[0] and p[1]}) >= 3,
        )

        print("-" * 68)
        print("RESULT:", "PASS" if ok else "FAIL")
        print("=" * 68)
        return 0 if ok else 1
    finally:
        await conn.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
