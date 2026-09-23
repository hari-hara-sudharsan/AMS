"""
reeval_action_items.py — Re-run the LLM-as-judge eval for existing action items
so they pick up the tool-call-only / fabrication-check fix in eval_runner.py
and eval_rubrics.py.

Why this exists
----------------
`_eval_trace_scores` is written once when eval runs and never re-scored
automatically. Items evaluated before the judge fix (walk-forward to a real
completed response instead of scoring against a tool-call-only trace, plus the
fabrication check in the rubrics) keep their old scores/verdicts until
something re-triggers eval. This script calls the same endpoint the
dashboard's "Run eval" button uses (POST /action-items/{id}/trigger-eval) for
every item of a re-judgeable kind, so existing items get re-scored under the
fixed logic without waiting for a natural re-trigger (prompt/candidate change,
scheduler sweep, etc).

This only re-runs the judge — it does not change item status beyond whatever
trigger-eval itself does (promote pending_eval -> open/dismissed, and now also
re-judge already-open/dismissed items so a stale verdict can be corrected).
It does not call /apply.

Usage
-----
  python scripts/reeval_action_items.py --base-url http://localhost:8002 --dry-run
  python scripts/reeval_action_items.py --base-url https://<aie-host> --yes
  python scripts/reeval_action_items.py --base-url ... --project-id demo-agent --yes
"""
from __future__ import annotations

import argparse
import asyncio
import sys

import httpx

_REJUDGEABLE_KINDS = {"prompt_compress", "model_downgrade"}


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True, help="action-item-engine base URL, e.g. http://localhost:8002")
    parser.add_argument("--project-id", default=None, help="Limit to one project (UUID or key); omit for all projects")
    parser.add_argument("--status", default="open,pending_eval,dismissed", help="Comma-separated statuses to re-eval")
    parser.add_argument("--yes", action="store_true", help="Actually call trigger-eval (default is dry-run preview)")
    parser.add_argument("--dry-run", action="store_true", help="Preview only, no calls (default if --yes omitted)")
    parser.add_argument(
        "--delay-seconds", type=float, default=3.0,
        help="Pause between trigger-eval calls, to avoid exhausting the DB pool / flaky connection under back-to-back calls (default 3s)",
    )
    args = parser.parse_args()

    dry_run = not args.yes

    async with httpx.AsyncClient(base_url=args.base_url, timeout=120.0) as client:
        params = {"status": args.status}
        if args.project_id:
            params["project_id"] = args.project_id
        resp = await client.get("/action-items", params=params)
        resp.raise_for_status()
        items = resp.json().get("items", [])

        targets = [it for it in items if it.get("kind") in _REJUDGEABLE_KINDS]
        print(f"Found {len(items)} items ({args.status}); {len(targets)} are re-judgeable kinds {_REJUDGEABLE_KINDS}.")

        if dry_run:
            print("Dry run — no changes made. Pass --yes to actually re-trigger eval.")
            for it in targets:
                print(f"  would re-eval: id={it['id']} kind={it['kind']} status={it['status']}")
            return 0

        ok, failed = 0, 0
        for i, it in enumerate(targets):
            if i > 0 and args.delay_seconds > 0:
                await asyncio.sleep(args.delay_seconds)
            item_id = it["id"]
            try:
                r = await client.post(f"/action-items/{item_id}/trigger-eval")
                r.raise_for_status()
                result = r.json()
                print(
                    f"  re-evaled id={item_id} kind={it['kind']}: "
                    f"traces_sampled={result.get('traces_sampled')} "
                    f"scores_submitted={result.get('scores_submitted')} "
                    f"mean_score={result.get('mean_score')} "
                    f"gate_passed={result.get('gate_passed')}"
                )
                ok += 1
            except Exception as exc:
                print(f"  FAILED id={item_id} kind={it['kind']}: {exc}")
                failed += 1

        print(f"Done. {ok} succeeded, {failed} failed.")
        return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
