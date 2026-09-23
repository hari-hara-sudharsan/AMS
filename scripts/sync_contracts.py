"""sync_contracts.py — regenerate AEP shared-contract artifacts, or verify they are fresh.

Replaces the old ``check_pricing_parity.py``, which compared two hand-maintained
pricing tables *after* they had already drifted. Here a single rate card in
``packages/ae-contracts/ae_contracts/pricing.py`` is the source of truth and every
consumer artifact is rendered from it, so drift is impossible by construction and a
stale committed artifact is a build failure.

Usage (from the repo root):

    python scripts/sync_contracts.py            # write artifacts
    python scripts/sync_contracts.py --check    # exit 1 if any artifact is stale
    python scripts/sync_contracts.py --diff      # show what would change

Stdlib only, so it runs in CI without installing the workspace.
"""
from __future__ import annotations

import argparse
import difflib
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_CONTRACTS_PKG = _REPO_ROOT / "packages" / "ae-contracts"

# ae-contracts has no dependencies and is not installed into service venvs
# (ADR-0010 section 6), so import it by path rather than requiring a pip install.
sys.path.insert(0, str(_CONTRACTS_PKG))

from ae_contracts.codegen import ARTIFACTS, RENDERERS  # noqa: E402


def _normalize(text: str) -> str:
    """Compare on content, ignoring trailing-newline and CRLF differences.

    Windows checkouts may materialize generated files with CRLF depending on
    .gitattributes; that must not read as drift.
    """
    return text.replace("\r\n", "\n").rstrip("\n")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Regenerate or verify AEP shared-contract artifacts."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify committed artifacts match the rate card; exit 1 on drift.",
    )
    parser.add_argument(
        "--diff",
        action="store_true",
        help="Print a unified diff of pending changes (implies --check).",
    )
    args = parser.parse_args()
    check_only = args.check or args.diff

    stale: list[str] = []
    wrote: list[str] = []

    for key, rel_path in ARTIFACTS.items():
        target = _REPO_ROOT / rel_path
        rendered = RENDERERS[key]()
        existing = target.read_text(encoding="utf-8") if target.exists() else None

        if existing is not None and _normalize(existing) == _normalize(rendered):
            print(f"  ok     {rel_path}")
            continue

        if check_only:
            stale.append(rel_path)
            state = "MISSING" if existing is None else "STALE"
            print(f"  {state:<6} {rel_path}")
            if args.diff:
                diff = difflib.unified_diff(
                    (existing or "").splitlines(keepends=True),
                    rendered.splitlines(keepends=True),
                    fromfile=f"{rel_path} (committed)",
                    tofile=f"{rel_path} (regenerated)",
                )
                sys.stdout.writelines(diff)
                print()
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(rendered, encoding="utf-8", newline="\n")
            wrote.append(rel_path)
            print(f"  wrote  {rel_path}")

    if check_only and stale:
        print(
            f"\n{len(stale)} artifact(s) out of date with the rate card.\n"
            "Run `python scripts/sync_contracts.py` and commit the result.",
            file=sys.stderr,
        )
        return 1

    if check_only:
        print("\nAll contract artifacts are up to date.")
    else:
        print(f"\n{len(wrote)} written, {len(ARTIFACTS) - len(wrote)} already current.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
