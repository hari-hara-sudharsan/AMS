import domains.ingestion.router as m


async def test_cache_stats_includes_mirror(monkeypatch):
    import mirror_retention

    async def fake_stats(session):
        return {
            "rows": 1234,
            "retention_days": 120,
            "eviction_enabled": True,
            "est_traces_per_month": 5000.0,
            "pct_to_clickhouse_trigger": 5.0,
            "clickhouse_trigger_per_month": 100000,
        }

    monkeypatch.setattr(mirror_retention, "mirror_stats", fake_stats)

    import database

    class _S:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def execute(self, *a, **k):
            raise AssertionError("mirror_stats is stubbed; no real query")

    def fake_maker():
        def _mk():
            return _S()

        return _mk

    monkeypatch.setattr(database, "get_session_maker", fake_maker)

    out = await m.get_cache_stats()
    assert "mirror" in out
    assert out["mirror"]["rows"] == 1234
    assert out["mirror"]["eviction_enabled"] is True


async def test_cache_stats_mirror_soft_fails(monkeypatch):
    import database

    monkeypatch.setattr(
        database,
        "get_session_maker",
        lambda: (_ for _ in ()).throw(RuntimeError("db boom")),
    )

    out = await m.get_cache_stats()
    # endpoint still returns; scores_cache block still present; mirror error captured
    assert "scores_cache" in out
    assert "mirror" not in out
    assert "errors" in out
    assert any("mirror:" in e for e in out["errors"])
