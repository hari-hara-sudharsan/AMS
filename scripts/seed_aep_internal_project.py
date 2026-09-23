"""
seed_aep_internal_project.py — Register aep-internal as a project.

Why this exists
----------------
aep-internal traffic (eval judge, discovery agent, prompt-compressor LLM
fallback) never calls ae.init(), so it never self-registers via
POST /projects/upsert. Without a projects row, GET /projects (the
dashboard's project picker) omits it even after the ingestion denylist
is fixed to stop dropping its spend rows. Run this once per environment
to register it, the same way ae.init() would. Safe to re-run — upsert is
idempotent on the unique `key` constraint.

Usage
-----
  python scripts/seed_aep_internal_project.py --base-url http://localhost:8003 --master-key <LITELLM_MASTER_KEY>
"""
from __future__ import annotations

import argparse
import asyncio
import sys

import httpx


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True, help="control-plane base URL, e.g. http://localhost:8003")
    parser.add_argument("--master-key", required=True, help="X-AEP-Master-Key (== LITELLM_MASTER_KEY)")
    args = parser.parse_args()

    async with httpx.AsyncClient(base_url=args.base_url, timeout=30.0) as client:
        resp = await client.post(
            "/projects/upsert",
            json={"key": "aep-internal", "name": "AEP Internal"},
            headers={"X-AEP-Master-Key": args.master_key},
        )
        resp.raise_for_status()
        project = resp.json()
        print(f"Registered project: key={project['key']} id={project['id']} name={project['name']}")
        return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
