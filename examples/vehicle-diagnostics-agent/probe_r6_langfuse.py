"""R6-langfuse — did per-agent traces land in Langfuse under the NEW project?

Queries the Langfuse public API directly (no Postgres) for recent traces tagged
with the renamed project, and confirms the three ADK agents show up as SEPARATE
traces, each carrying its own single feature tag. This is the user-facing proof
that Option A "saves into Langfuse under a different name", one trace per agent.

Run (after run_demo.py):
  cd examples/vehicle-diagnostics-agent
  uv run --active python probe_r6_langfuse.py
"""
from __future__ import annotations

import asyncio
import base64
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).parent.parent.parent
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass

# Trust the OS cert store (corporate TLS interception), mirroring ae.init().
try:
    import truststore
    truststore.inject_into_ssl()
except Exception:
    pass

PROJECT_TAG = "ae.project:vehicle-diagnostics-peragent"
EXPECTED_FEATURES = {
    "ae.feature:vehicle-triage",
    "ae.feature:fault-diagnosis",
    "ae.feature:safety-assessment",
}


async def main() -> int:
    host = os.environ.get("LANGFUSE_HOST", "https://us.cloud.langfuse.com").rstrip("/")
    pk = os.environ["LANGFUSE_PUBLIC_KEY"]
    sk = os.environ["LANGFUSE_SECRET_KEY"]
    auth = "Basic " + base64.b64encode(f"{pk}:{sk}".encode()).decode()
    from_ts = (datetime.now(timezone.utc) - timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")

    print("=" * 68)
    print(f"R6-langfuse — traces by project tag  (host={host})")
    print(f"project: {PROJECT_TAG}")
    print("=" * 68)

    ok = True

    def check(name: str, cond: bool) -> None:
        nonlocal ok
        print(f"  [{'PASS' if cond else 'FAIL'}] {name}")
        ok = ok and bool(cond)

    async with httpx.AsyncClient(timeout=30, headers={"Authorization": auth}) as client:
        data: list[dict] = []
        for attempt in range(6):
            resp = await client.get(
                f"{host}/api/public/traces",
                params={"tags": PROJECT_TAG, "fromTimestamp": from_ts, "limit": 100},
            )
            resp.raise_for_status()
            data = resp.json().get("data", [])
            if data:
                break
            print(f"  no traces yet (attempt {attempt + 1}/6) — ingestion lag; retry 5s…")
            await asyncio.sleep(5)

        check(f"found traces tagged {PROJECT_TAG}", len(data) > 0)
        if not data:
            print("-" * 68)
            print("RESULT: FAIL (no traces — ingestion lag or wrong project?)")
            return 1

        # Group traces by the single feature tag each one carries (Option A:
        # one agent == one trace == one feature).
        feature_to_traces: dict[str, list[str]] = {}
        for tr in data:
            tags = tr.get("tags", []) or []
            feats = [t for t in tags if t.startswith("ae.feature:")]
            for f in feats:
                feature_to_traces.setdefault(f, []).append(tr.get("id", "?"))

        print(f"  traces matched: {len(data)}")
        print("  feature -> trace count:")
        for feat, ids in sorted(feature_to_traces.items()):
            print(f"    {feat:34} x{len(ids)}")

        for feat in sorted(EXPECTED_FEATURES):
            check(f"trace(s) present for {feat}", feat in feature_to_traces)

        # Each of the three features should have its OWN trace(s) — i.e. the
        # agents are NOT collapsed under a single shared trace.
        check(
            "three features appear as separate traces (per-agent split)",
            len(EXPECTED_FEATURES & set(feature_to_traces)) == 3,
        )

        # Spot-check: no single trace carries more than one feature (un-merged).
        merged = [
            tr.get("id", "?")
            for tr in data
            if len([t for t in (tr.get("tags") or []) if t.startswith("ae.feature:")]) > 1
        ]
        check(
            f"no trace carries multiple features (merged={len(merged)})",
            len(merged) == 0,
        )

    print("-" * 68)
    print("RESULT:", "PASS" if ok else "FAIL")
    print("=" * 68)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
