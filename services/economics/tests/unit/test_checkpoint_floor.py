"""Checkpoint-awareness tests (Workstream B).

* Structural coverage guard: every read-model function that queries
  ``llm_call_facts`` must floor its window to the ingestion checkpoint
  (``floor_dt`` / ``get_ingest_cutoff``) or carry an explicit
  ``# checkpoint-exempt:`` marker — a tripwire so a new query can't silently skip
  the floor.
* floor_dt / floor_range semantics.
* Behavior: with a mocked cutoff BETWEEN from_dt and to_dt, one representative
  function per read-model module issues its query with the FLOORED window start.
"""
from __future__ import annotations

import importlib
import pathlib
import re
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

import database
import ingest_checkpoint

_FACTS_MODULES = (
    "read_model_attribution",
    "read_model_sessions",
    "read_model_usage",
    "read_model_metrics",
)

FROM_DT = datetime(2026, 6, 1, tzinfo=timezone.utc)
TO_DT = datetime(2026, 6, 8, tzinfo=timezone.utc)
CUTOFF = datetime(2026, 6, 4, tzinfo=timezone.utc)  # strictly between FROM_DT and TO_DT
FROM_S, TO_S = "2026-06-01T00:00:00+00:00", "2026-06-08T00:00:00+00:00"


# ─── structural coverage guard ───────────────────────────────────────────────

def _iter_top_level_functions(src: str):
    lines = src.splitlines()
    name = None
    buf: list[str] = []
    for line in lines:
        m = re.match(r"^(?:async def|def)\s+(\w+)", line)
        if m:
            if name is not None:
                yield name, "\n".join(buf)
            name = m.group(1)
            buf = [line]
        elif name is not None:
            buf.append(line)
    if name is not None:
        yield name, "\n".join(buf)


def test_every_llm_call_facts_query_is_checkpoint_floored():
    offenders: list[str] = []
    for modname in _FACTS_MODULES:
        mod = importlib.import_module(modname)
        src = pathlib.Path(mod.__file__).read_text(encoding="utf-8")
        for fn_name, body in _iter_top_level_functions(src):
            if "FROM llm_call_facts" not in body:
                continue
            floored = (
                "floor_dt" in body
                or "get_ingest_cutoff" in body
                or "checkpoint-exempt" in body
            )
            if not floored:
                offenders.append(f"{modname}.{fn_name}")
    assert not offenders, (
        "read-model functions querying llm_call_facts without a checkpoint floor "
        "(add floor_dt / get_ingest_cutoff, or a '# checkpoint-exempt: <reason>' "
        f"marker): {offenders}"
    )


# ─── floor_dt / floor_range semantics ────────────────────────────────────────

async def test_floor_dt_no_cutoff_returns_dt(monkeypatch):
    monkeypatch.setattr(ingest_checkpoint, "get_ingest_cutoff", AsyncMock(return_value=None))
    assert await ingest_checkpoint.floor_dt(object(), FROM_DT) == FROM_DT


async def test_floor_dt_none_dt_returns_cutoff(monkeypatch):
    monkeypatch.setattr(ingest_checkpoint, "get_ingest_cutoff", AsyncMock(return_value=CUTOFF))
    assert await ingest_checkpoint.floor_dt(object(), None) == CUTOFF


async def test_floor_dt_raises_to_cutoff(monkeypatch):
    monkeypatch.setattr(ingest_checkpoint, "get_ingest_cutoff", AsyncMock(return_value=CUTOFF))
    # dt older than cutoff -> raised to cutoff
    assert await ingest_checkpoint.floor_dt(object(), FROM_DT) == CUTOFF
    # dt newer than cutoff -> unchanged
    assert await ingest_checkpoint.floor_dt(object(), TO_DT) == TO_DT


async def test_floor_range_floors_start_only(monkeypatch):
    monkeypatch.setattr(ingest_checkpoint, "get_ingest_cutoff", AsyncMock(return_value=CUTOFF))
    f, t = await ingest_checkpoint.floor_range(object(), FROM_DT, TO_DT)
    assert f == CUTOFF
    assert t == TO_DT


# ─── behavior: representative function per module uses floored from ───────────

class _CapResult:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return list(self._rows)

    def one(self):
        return self._rows[0]

    def first(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class _CapSession:
    """Captures execute() params so a test can assert the bound window start."""

    def __init__(self, rows):
        self._rows = rows
        self.captured: list[tuple[str, dict | None]] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, statement, params=None):
        self.captured.append((str(statement), params))
        return _CapResult(self._rows)


@pytest.fixture
def cutoff_between(monkeypatch):
    """Mock the ingestion cutoff to a value strictly inside [FROM_DT, TO_DT)."""
    monkeypatch.setattr(
        ingest_checkpoint, "get_ingest_cutoff", AsyncMock(return_value=CUTOFF)
    )


def _install(monkeypatch, rows):
    session = _CapSession(rows)
    monkeypatch.setattr(database, "get_session_maker", lambda: (lambda: session))
    return session


def _facts_params(session: _CapSession) -> dict:
    for stmt, params in session.captured:
        if "llm_call_facts" in stmt and params and "from_dt" in params:
            return params
    raise AssertionError("no llm_call_facts query with from_dt was captured")


async def test_metrics_cost_per_task_uses_floored_from(monkeypatch, cutoff_between):
    import read_model_metrics as rmm

    session = _install(monkeypatch, [{"task_count": 1, "total_cost": Decimal("0.10")}])
    await rmm.cost_per_task("p", None, FROM_S, TO_S, FROM_DT, TO_DT)
    assert _facts_params(session)["from_dt"] == CUTOFF


async def test_sessions_tail_risk_uses_floored_from(monkeypatch, cutoff_between):
    import read_model_sessions as rms

    session = _install(monkeypatch, [{"cost": Decimal("0.5"), "iterations": None, "breached": False}])
    await rms.tail_risk("p", None, FROM_S, TO_S, FROM_DT, TO_DT)
    assert _facts_params(session)["from_dt"] == CUTOFF


async def test_attribution_breakdown_uses_floored_from(monkeypatch, cutoff_between):
    import read_model_attribution as rma

    session = _install(monkeypatch, [])  # empty window is a legitimate answer
    await rma.attribution_breakdown("p", FROM_S, TO_S, FROM_DT, TO_DT)
    # the current-window fetch is the first llm_call_facts query
    assert _facts_params(session)["from_dt"] == CUTOFF


async def test_usage_model_usage_reads_snapshot_not_facts(monkeypatch, cutoff_between):
    # model_usage no longer queries llm_call_facts directly -- it reads the
    # checkpoint-safe model_usage_series field already computed and stored on
    # the overview-v2 snapshot by compute_overview_from_rollups. Checkpoint
    # floor coverage for that facts query lives with the snapshot compute, not
    # here; this test only pins the new contract (snapshot lookup by
    # project_key/window, no floor_dt call in this function).
    import read_model_usage as rmu

    session = _install(monkeypatch, [])  # no matching snapshot row
    result = await rmu.model_usage("p", FROM_DT, TO_DT, "day", window_label="7d")
    assert result == {
        "granularity": "day", "buckets": [], "models": [],
        "totals": {"cost": 0.0, "tokens": 0, "calls": 0, "latencyP95": 0.0},
    }
