from __future__ import annotations

import uuid
from unittest.mock import AsyncMock

import pytest

from db import backfill_action_item_evidence
from models.domain import ActionItemCandidate, compute_scope_hash


class _Acquire:
    def __init__(self, connection):
        self.connection = connection

    async def __aenter__(self):
        return self.connection

    async def __aexit__(self, exc_type, exc, traceback):
        return False


class _Pool:
    def __init__(self, connection):
        self.connection = connection

    def acquire(self):
        return _Acquire(self.connection)


def _candidate(kind: str, evidence: dict) -> ActionItemCandidate:
    scope = {"feature": "multi-agent"}
    return ActionItemCandidate(
        id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        kind=kind,
        scope=scope,
        scope_hash=compute_scope_hash(scope),
        est_savings_usd_yr=120.0,
        quality_risk="none",
        payload={"detection_evidence": evidence},
    )


@pytest.mark.parametrize(
    ("kind", "evidence", "argument_index"),
    [
        (
            "multi_agent_orchestration_optimization",
            {
                "samples": [{
                    "parent": {"input": "parent context"},
                    "child": {"input": "parent context task"},
                    "suggested_context_source": "llm",
                }],
            },
            7,
        ),
        (
            "swarm_duplicate_work_detection",
            {
                "samples": [{
                    "siblings": [{"output": "same extracted findings"}],
                }],
            },
            8,
        ),
    ],
)
async def test_backfill_upgrades_stale_multi_agent_evidence(kind, evidence, argument_index):
    connection = type("Connection", (), {"execute": AsyncMock(return_value="UPDATE 1")})()
    updated = await backfill_action_item_evidence(_Pool(connection), _candidate(kind, evidence))

    assert updated is True
    args = connection.execute.await_args.args
    assert args[argument_index] is True
    assert "swarm_duplicate_work_detection" in args[0]
    assert "@.parent.input" in args[0]


async def test_backfill_does_not_upgrade_empty_swarm_candidate():
    connection = type("Connection", (), {"execute": AsyncMock(return_value="UPDATE 0")})()
    candidate = _candidate(
        "swarm_duplicate_work_detection",
        {"samples": [{"siblings": [{"output": ""}]}]},
    )

    await backfill_action_item_evidence(_Pool(connection), candidate)

    assert connection.execute.await_args.args[8] is False
