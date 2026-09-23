"""LiteLLM spend-log to AEP read-model sync worker."""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys

# asyncpg SSL handshake intermittently deadlocks on the Windows ProactorEventLoop
# (OSError WinError 121). Use the SelectorEventLoop like the Alembic env.py does.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from read_model import run_sync_once

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def _loop(interval: int, limit: int) -> None:
    while True:
        count = await run_sync_once(limit=limit)
        logger.info("metrics sync processed rows=%s", count)
        await asyncio.sleep(interval)


async def main() -> None:
    parser = argparse.ArgumentParser(description="Sync LiteLLM spend logs into AEP metrics read model")
    parser.add_argument("--once", action="store_true", help="Run one sync pass and exit")
    parser.add_argument("--loop", action="store_true", help="Run forever")
    parser.add_argument("--interval", type=int, default=60, help="Loop interval in seconds")
    parser.add_argument("--limit", type=int, default=1000, help="Rows per sync batch")
    args = parser.parse_args()

    if args.loop:
        await _loop(args.interval, args.limit)
    else:
        count = await run_sync_once(limit=args.limit)
        logger.info("metrics sync processed rows=%s", count)


if __name__ == "__main__":
    asyncio.run(main())