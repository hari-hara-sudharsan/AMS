"""Unit tests for the Phase 6 scores read-model (langfuse_scores mirror paths).

These verify the cutover flag + mirror query helpers in read_model_metrics.py
using a lightweight fake async session (no live Postgres). The critical
guarantees:

* the flag DEFAULTS ON (``read_model``): the langfuse_scores mirror is the SSoT;
  set ``ECONOMICS_SCORES_SOURCE=langfuse`` to force the legacy live-REST path,
* the mirror helpers return ``None`` only when the read model is unavailable so
  the endpoints fall back to Langfuse transparently,
* a zero-row window is a legitimate answer (``{}`` / ``set()``), not ``None``.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import read_model_metrics as rmm


@pytest.fixture(autouse=True)
def _reset_scores_fresh_cache():
    """Module-level global caches leak across tests; reset them before/after each.
    Both the freshness-guard TTL boolean and the ingest-checkpoint cutoff cache
    feed the empty-window authoritative decision, so both must be cleared."""
    rmm._scores_fresh_cache = None
    rmm.ingest_checkpoint._cache = None
    yield
    rmm._scores_fresh_cache = None
    rmm.ingest_checkpoint._cache = None


# --- Fakes -----------------------------------------------------------------


class _FakeResult:
    def __init__(self, rows, first=None):
        self._rows = rows
        self._first = first

    def mappings(self):
        return self

    def all(self):
        return list(self._rows)

    def first(self):
        return self._first


_FRESH = "__fresh__"


class _FakeSession:
    """Async-context session that records execute() params and returns fake rows.

    Distinguishes the scores-data query from the mirror-freshness probe
    (``metrics_sync_state``) so the freshness guard can be exercised. Defaults to
    a FRESH mirror so an empty data window legitimately yields ``{}``/``set()``.
    """

    def __init__(self, rows, last_success_at=_FRESH):
        self._rows = rows
        self._last = datetime.now(timezone.utc) if last_success_at == _FRESH else last_success_at
        self.calls: list[dict] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, statement, params=None):
        s = str(statement)
        self.calls.append({"statement": s, "params": params})
        if "metrics_sync_state" in s:
            first = (self._last,) if self._last is not None else None
            return _FakeResult([], first=first)
        return _FakeResult(self._rows)


def _maker(rows, holder=None, last_success_at=_FRESH):
    def factory():
        session = _FakeSession(rows, last_success_at=last_success_at)
        if holder is not None:
            holder.append(session)
        return session
    return factory


FROM_DT = datetime(2026, 6, 1, tzinfo=timezone.utc)
TO_DT = datetime(2026, 6, 8, tzinfo=timezone.utc)


# --- scores_read_model_enabled flag ---------------------------------------


def test_scores_read_model_enabled_default_read_model(monkeypatch):
    # Default flipped to read_model: the langfuse_scores mirror is the SSoT.
    monkeypatch.delenv("ECONOMICS_SCORES_SOURCE", raising=False)
    assert rmm.scores_read_model_enabled() is True


def test_scores_read_model_enabled_read_model_true(monkeypatch):
    monkeypatch.setenv("ECONOMICS_SCORES_SOURCE", "read_model")
    assert rmm.scores_read_model_enabled() is True


def test_scores_read_model_enabled_mirror_true(monkeypatch):
    monkeypatch.setenv("ECONOMICS_SCORES_SOURCE", "mirror")
    assert rmm.scores_read_model_enabled() is True


def test_scores_read_model_enabled_langfuse_false(monkeypatch):
    monkeypatch.setenv("ECONOMICS_SCORES_SOURCE", "langfuse")
    assert rmm.scores_read_model_enabled() is False


def test_scores_read_model_enabled_other_false(monkeypatch):
    monkeypatch.setenv("ECONOMICS_SCORES_SOURCE", "bogus")
    assert rmm.scores_read_model_enabled() is False


def test_scores_read_model_enabled_case_insensitive(monkeypatch):
    monkeypatch.setenv("ECONOMICS_SCORES_SOURCE", "  READ_MODEL ")
    assert rmm.scores_read_model_enabled() is True


# --- outcome_scores_from_mirror -------------------------------------------


@pytest.mark.asyncio
async def test_outcome_scores_from_mirror_maps_rows(monkeypatch):
    rows = [
        {"trace_id": "t1", "value": 0.9},
        {"trace_id": "t2", "value": 0.75},
    ]
    holder: list = []
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker(rows, holder))
    result = await rmm.outcome_scores_from_mirror(FROM_DT, TO_DT, outcome_threshold=0.7)
    assert result == {"t1": 0.9, "t2": 0.75}
    assert all(isinstance(v, float) for v in result.values())


@pytest.mark.asyncio
async def test_outcome_scores_from_mirror_threshold_in_params(monkeypatch):
    holder: list = []
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker([], holder))
    await rmm.outcome_scores_from_mirror(FROM_DT, TO_DT, outcome_threshold=0.85)
    data_call = next(c for c in holder[0].calls if "langfuse_scores" in c["statement"])
    params = data_call["params"]
    assert params["thr"] == 0.85
    assert params["from_dt"] == FROM_DT
    assert params["to_dt"] == TO_DT


@pytest.mark.asyncio
async def test_outcome_scores_from_mirror_zero_rows_is_empty_dict(monkeypatch):
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker([]))
    result = await rmm.outcome_scores_from_mirror(FROM_DT, TO_DT)
    assert result == {}
    assert result is not None


@pytest.mark.asyncio
async def test_outcome_scores_from_mirror_no_maker_returns_none(monkeypatch):
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: None)
    monkeypatch.setattr(rmm.database, "create_engine", lambda *a, **k: (None, None))
    result = await rmm.outcome_scores_from_mirror(FROM_DT, TO_DT)
    assert result is None


# --- guardrail_breaches_from_mirror ---------------------------------------


@pytest.mark.asyncio
async def test_guardrail_breaches_from_mirror_maps_rows(monkeypatch):
    rows = [{"trace_id": "t1"}, {"trace_id": "t2"}, {"trace_id": "t3"}]
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker(rows))
    result = await rmm.guardrail_breaches_from_mirror(FROM_DT, TO_DT)
    assert result == {"t1", "t2", "t3"}
    assert isinstance(result, set)


@pytest.mark.asyncio
async def test_guardrail_breaches_from_mirror_zero_rows_is_empty_set(monkeypatch):
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker([]))
    result = await rmm.guardrail_breaches_from_mirror(FROM_DT, TO_DT)
    assert result == set()
    assert result is not None


@pytest.mark.asyncio
async def test_guardrail_breaches_from_mirror_no_maker_returns_none(monkeypatch):
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: None)
    monkeypatch.setattr(rmm.database, "create_engine", lambda *a, **k: (None, None))
    result = await rmm.guardrail_breaches_from_mirror(FROM_DT, TO_DT)
    assert result is None


@pytest.mark.asyncio
async def test_guardrail_breaches_from_mirror_window_params(monkeypatch):
    holder: list = []
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker([], holder))
    await rmm.guardrail_breaches_from_mirror(FROM_DT, TO_DT)
    data_call = next(c for c in holder[0].calls if "langfuse_scores" in c["statement"])
    params = data_call["params"]
    assert params["from_dt"] == FROM_DT
    assert params["to_dt"] == TO_DT


# --- mirror freshness guard (empty window vs stale/unpopulated mirror) -----

_STALE = datetime(2020, 1, 1, tzinfo=timezone.utc)


@pytest.mark.asyncio
async def test_outcome_scores_fresh_empty_window_is_empty_dict(monkeypatch):
    # Fresh mirror + zero rows => trust the empty window ({}), no live-REST fallback.
    monkeypatch.setattr(rmm.database, "get_session_maker",
                        lambda: _maker([], last_success_at=datetime.now(timezone.utc)))
    result = await rmm.outcome_scores_from_mirror(FROM_DT, TO_DT)
    assert result == {}


@pytest.mark.asyncio
async def test_outcome_scores_stale_mirror_returns_none(monkeypatch):
    # Stale sync + zero rows => None so the endpoint falls back to live Langfuse REST.
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker([], last_success_at=_STALE))
    result = await rmm.outcome_scores_from_mirror(FROM_DT, TO_DT)
    assert result is None


@pytest.mark.asyncio
async def test_outcome_scores_unpopulated_mirror_returns_none(monkeypatch):
    # No sync-state row at all (mirror never populated) => None => fallback.
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker([], last_success_at=None))
    result = await rmm.outcome_scores_from_mirror(FROM_DT, TO_DT)
    assert result is None


@pytest.mark.asyncio
async def test_outcome_scores_nonempty_skips_freshness_probe(monkeypatch):
    # A non-empty window is self-evidently fresh: only the data query runs.
    holder: list = []
    rows = [{"trace_id": "t1", "value": 0.9}]
    monkeypatch.setattr(rmm.database, "get_session_maker",
                        lambda: _maker(rows, holder, last_success_at=_STALE))
    result = await rmm.outcome_scores_from_mirror(FROM_DT, TO_DT)
    assert result == {"t1": 0.9}
    assert not any("metrics_sync_state" in c["statement"] for c in holder[0].calls)


@pytest.mark.asyncio
async def test_guardrail_breaches_stale_mirror_returns_none(monkeypatch):
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker([], last_success_at=_STALE))
    result = await rmm.guardrail_breaches_from_mirror(FROM_DT, TO_DT)
    assert result is None


@pytest.mark.asyncio
async def test_guardrail_breaches_unpopulated_mirror_returns_none(monkeypatch):
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker([], last_success_at=None))
    result = await rmm.guardrail_breaches_from_mirror(FROM_DT, TO_DT)
    assert result is None


# --- scores_cache wiring (serve from in-process cache, no PG hit) ----------


@pytest.mark.asyncio
async def test_outcome_scores_served_from_cache_skips_scores_query(monkeypatch):
    # Cache enabled + returns a dict => served in-memory. A session is opened ONLY
    # to read the (checkpoint-aware) ingest cutoff; the langfuse_scores scan is skipped.
    holder: list = []
    monkeypatch.setattr(rmm.scores_cache, "enabled", lambda: True)
    monkeypatch.setattr(rmm.scores_cache, "outcome_scores",
                        lambda from_dt, to_dt, threshold=0.7: {"c1": 0.95})
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker([], holder))
    result = await rmm.outcome_scores_from_mirror(FROM_DT, TO_DT, outcome_threshold=0.7)
    assert result == {"c1": 0.95}
    assert len(holder) == 1  # checkpoint read only
    assert not any("langfuse_scores" in c["statement"] for c in holder[0].calls)


@pytest.mark.asyncio
async def test_outcome_scores_empty_cache_dict_is_authoritative(monkeypatch):
    # An empty dict is a real answer (not a miss) => still skips PG.
    holder: list = []
    monkeypatch.setattr(rmm.scores_cache, "enabled", lambda: True)
    monkeypatch.setattr(rmm.scores_cache, "outcome_scores",
                        lambda from_dt, to_dt, threshold=0.7: {})
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker([], holder))
    result = await rmm.outcome_scores_from_mirror(FROM_DT, TO_DT)
    assert result == {}
    assert len(holder) == 1  # checkpoint read only; empty SWS dict is authoritative
    assert not any("langfuse_scores" in c["statement"] for c in holder[0].calls)


@pytest.mark.asyncio
async def test_outcome_scores_cache_miss_falls_back_to_pg(monkeypatch):
    # Cache returns None (miss/stale) => fall through to the existing PG path.
    holder: list = []
    rows = [{"trace_id": "t1", "value": 0.9}]
    monkeypatch.setattr(rmm.scores_cache, "enabled", lambda: True)
    monkeypatch.setattr(rmm.scores_cache, "outcome_scores",
                        lambda from_dt, to_dt, threshold=0.7: None)
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker(rows, holder))
    result = await rmm.outcome_scores_from_mirror(FROM_DT, TO_DT)
    assert result == {"t1": 0.9}
    assert len(holder) == 1  # PG path ran


@pytest.mark.asyncio
async def test_outcome_scores_cache_disabled_uses_pg(monkeypatch):
    # Default: cache disabled => PG path, cache serve fn never consulted.
    holder: list = []
    rows = [{"trace_id": "t1", "value": 0.9}]
    monkeypatch.setattr(rmm.scores_cache, "enabled", lambda: False)
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker(rows, holder))
    result = await rmm.outcome_scores_from_mirror(FROM_DT, TO_DT)
    assert result == {"t1": 0.9}
    assert len(holder) == 1


@pytest.mark.asyncio
async def test_guardrail_breaches_served_from_cache_skips_session(monkeypatch):
    holder: list = []
    monkeypatch.setattr(rmm.scores_cache, "enabled", lambda: True)
    monkeypatch.setattr(rmm.scores_cache, "guardrail_breaches",
                        lambda from_dt, to_dt: {"c1", "c2"})
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker([], holder))
    result = await rmm.guardrail_breaches_from_mirror(FROM_DT, TO_DT)
    assert result == {"c1", "c2"}
    assert len(holder) == 1  # checkpoint read only
    assert not any("langfuse_scores" in c["statement"] for c in holder[0].calls)


@pytest.mark.asyncio
async def test_guardrail_breaches_empty_cache_set_is_authoritative(monkeypatch):
    holder: list = []
    monkeypatch.setattr(rmm.scores_cache, "enabled", lambda: True)
    monkeypatch.setattr(rmm.scores_cache, "guardrail_breaches",
                        lambda from_dt, to_dt: set())
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker([], holder))
    result = await rmm.guardrail_breaches_from_mirror(FROM_DT, TO_DT)
    assert result == set()
    assert len(holder) == 1  # checkpoint read only; empty SWS set is authoritative
    assert not any("langfuse_scores" in c["statement"] for c in holder[0].calls)


@pytest.mark.asyncio
async def test_guardrail_breaches_cache_miss_falls_back_to_pg(monkeypatch):
    holder: list = []
    rows = [{"trace_id": "t1"}, {"trace_id": "t2"}]
    monkeypatch.setattr(rmm.scores_cache, "enabled", lambda: True)
    monkeypatch.setattr(rmm.scores_cache, "guardrail_breaches", lambda from_dt, to_dt: None)
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker(rows, holder))
    result = await rmm.guardrail_breaches_from_mirror(FROM_DT, TO_DT)
    assert result == {"t1", "t2"}
    assert len(holder) == 1


# --- freshness-guard TTL cache (P1b) ---------------------------------------


@pytest.mark.asyncio
async def test_scores_mirror_fresh_ttl_caches_select(monkeypatch):
    # Two calls within the TTL run the metrics_sync_state SELECT only ONCE.
    monkeypatch.setenv("ECONOMICS_SCORES_FRESH_CACHE_TTL_SECONDS", "30")
    rmm._scores_fresh_cache = None
    session = _FakeSession([], last_success_at=datetime.now(timezone.utc))
    first = await rmm._scores_mirror_fresh(session)
    second = await rmm._scores_mirror_fresh(session)
    assert first is True and second is True
    probes = [c for c in session.calls if "metrics_sync_state" in c["statement"]]
    assert len(probes) == 1


@pytest.mark.asyncio
async def test_scores_mirror_fresh_ttl_zero_reprobes(monkeypatch):
    # TTL=0 disables caching => each call re-runs the SELECT.
    monkeypatch.setenv("ECONOMICS_SCORES_FRESH_CACHE_TTL_SECONDS", "0")
    rmm._scores_fresh_cache = None
    session = _FakeSession([], last_success_at=datetime.now(timezone.utc))
    await rmm._scores_mirror_fresh(session)
    await rmm._scores_mirror_fresh(session)
    probes = [c for c in session.calls if "metrics_sync_state" in c["statement"]]
    assert len(probes) == 2


# --- two-level authoritative-window guard (L1 horizon / L2 retention) -------

# A window WIDER than the SWS horizon (default 90d): the in-process cache only
# holds `horizon_days` of history, so treating it as authoritative would silently
# under-return. These windows must skip L1 and use the PG mirror (or, when the
# mirror is evicted beyond retention, fall back to live Langfuse -> None).
FROM_WIDE = datetime(2026, 1, 1, tzinfo=timezone.utc)
TO_WIDE_120 = FROM_WIDE + timedelta(days=120)   # > 90d horizon, <= default retention
TO_WIDE_200 = FROM_WIDE + timedelta(days=200)   # > 90d horizon, > 120d retention


class _Spy:
    """Records whether the cache serve fn was consulted (and with what args)."""

    def __init__(self, ret):
        self.calls: list = []
        self._ret = ret

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self._ret


@pytest.mark.asyncio
async def test_outcome_scores_narrow_window_consults_sws(monkeypatch):
    # window (7d) <= horizon (90d) + SWS enabled => cache consulted, its dict returned.
    spy = _Spy({"c1": 0.95})
    holder: list = []
    monkeypatch.setattr(rmm.scores_cache, "enabled", lambda: True)
    monkeypatch.setattr(rmm.scores_cache, "horizon_days", lambda: 90)
    monkeypatch.setattr(rmm.scores_cache, "outcome_scores", spy)
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker([], holder))
    result = await rmm.outcome_scores_from_mirror(FROM_DT, TO_DT, outcome_threshold=0.7)
    assert result == {"c1": 0.95}
    assert len(spy.calls) == 1      # SWS was consulted
    assert len(holder) == 1         # only the checkpoint read; scores scan skipped
    assert not any("langfuse_scores" in c["statement"] for c in holder[0].calls)


@pytest.mark.asyncio
async def test_outcome_scores_wide_window_skips_sws_uses_pg(monkeypatch):
    # window (120d) > horizon (90d): SWS must be SKIPPED (would under-return) and
    # the PG mirror answers with the full window.
    spy = _Spy({"stale": 0.99})     # would be wrong if consulted
    holder: list = []
    rows = [{"trace_id": "t1", "value": 0.9}, {"trace_id": "t2", "value": 0.8}]
    monkeypatch.setattr(rmm.scores_cache, "enabled", lambda: True)
    monkeypatch.setattr(rmm.scores_cache, "horizon_days", lambda: 90)
    monkeypatch.setattr(rmm.scores_cache, "outcome_scores", spy)
    monkeypatch.setattr(rmm.mirror_retention, "eviction_enabled", lambda: False)
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker(rows, holder))
    result = await rmm.outcome_scores_from_mirror(FROM_WIDE, TO_WIDE_120)
    assert spy.calls == []          # SWS NOT consulted
    assert result == {"t1": 0.9, "t2": 0.8}   # PG path result, not the truncated SWS
    assert len(holder) == 1


@pytest.mark.asyncio
async def test_outcome_scores_eviction_window_beyond_retention_returns_none(monkeypatch):
    # eviction ON + window (200d) > retention (120d): mirror can't answer =>
    # None so the endpoint falls back to live Langfuse REST. PG never touched.
    spy = _Spy({"stale": 0.99})
    holder: list = []
    monkeypatch.setattr(rmm.scores_cache, "enabled", lambda: True)
    monkeypatch.setattr(rmm.scores_cache, "horizon_days", lambda: 90)
    monkeypatch.setattr(rmm.scores_cache, "outcome_scores", spy)
    monkeypatch.setattr(rmm.mirror_retention, "eviction_enabled", lambda: True)
    monkeypatch.setattr(rmm.mirror_retention, "retention_days", lambda: 120)
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker([], holder))
    result = await rmm.outcome_scores_from_mirror(FROM_WIDE, TO_WIDE_200)
    assert result is None
    assert spy.calls == []          # SWS skipped (wide window)
    assert holder == []             # PG path never ran


@pytest.mark.asyncio
async def test_outcome_scores_eviction_disabled_wide_window_reaches_pg(monkeypatch):
    # eviction OFF: the retention guard must NOT force None even for a 200d window
    # (mirror holds full history) => PG path runs. Protects the non-breaking default.
    holder: list = []
    rows = [{"trace_id": "t1", "value": 0.9}]
    monkeypatch.setattr(rmm.scores_cache, "enabled", lambda: True)
    monkeypatch.setattr(rmm.scores_cache, "horizon_days", lambda: 90)
    monkeypatch.setattr(rmm.mirror_retention, "eviction_enabled", lambda: False)
    monkeypatch.setattr(rmm.mirror_retention, "retention_days", lambda: 120)
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker(rows, holder))
    result = await rmm.outcome_scores_from_mirror(FROM_WIDE, TO_WIDE_200)
    assert result == {"t1": 0.9}
    assert len(holder) == 1


@pytest.mark.asyncio
async def test_guardrail_breaches_wide_window_skips_sws_uses_pg(monkeypatch):
    # Analogous L1 guard for guardrail breaches: 120d window skips SWS -> PG mirror.
    spy = _Spy({"stale"})
    holder: list = []
    rows = [{"trace_id": "t1"}, {"trace_id": "t2"}]
    monkeypatch.setattr(rmm.scores_cache, "enabled", lambda: True)
    monkeypatch.setattr(rmm.scores_cache, "horizon_days", lambda: 90)
    monkeypatch.setattr(rmm.scores_cache, "guardrail_breaches", spy)
    monkeypatch.setattr(rmm.mirror_retention, "eviction_enabled", lambda: False)
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker(rows, holder))
    result = await rmm.guardrail_breaches_from_mirror(FROM_WIDE, TO_WIDE_120)
    assert spy.calls == []          # SWS NOT consulted
    assert result == {"t1", "t2"}
    assert len(holder) == 1


@pytest.mark.asyncio
async def test_guardrail_breaches_eviction_window_beyond_retention_returns_none(monkeypatch):
    # Analogous L2 guard: eviction ON + 200d > retention 120d => None (fallback).
    spy = _Spy({"stale"})
    holder: list = []
    monkeypatch.setattr(rmm.scores_cache, "enabled", lambda: True)
    monkeypatch.setattr(rmm.scores_cache, "horizon_days", lambda: 90)
    monkeypatch.setattr(rmm.scores_cache, "guardrail_breaches", spy)
    monkeypatch.setattr(rmm.mirror_retention, "eviction_enabled", lambda: True)
    monkeypatch.setattr(rmm.mirror_retention, "retention_days", lambda: 120)
    monkeypatch.setattr(rmm.database, "get_session_maker", lambda: _maker([], holder))
    result = await rmm.guardrail_breaches_from_mirror(FROM_WIDE, TO_WIDE_200)
    assert result is None
    assert spy.calls == []
    assert holder == []
