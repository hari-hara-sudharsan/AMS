"""Tests for ae._instrument: auto-instrumented OpenAI-compatible client (SDK-04)."""

import types

import pytest
from unittest.mock import AsyncMock, MagicMock

import ae
from ae._config import AEPConfig, GuardrailConfig, _AEP_CONFIG
from ae._context import TaskContext, _CURRENT_TASK


def _make_client(create):
    """Build a minimal client exposing chat.completions.create = `create`."""
    completions = types.SimpleNamespace(create=create)
    chat = types.SimpleNamespace(completions=completions)
    return types.SimpleNamespace(chat=chat)


def _config(guardrail=None):
    return AEPConfig(
        project="proj-1",
        env="test",
        api_key="sk-aep-test",
        default_tags={"team": "eng"},
        guardrail=guardrail,
    )


@pytest.fixture
def with_config():
    """Set an AEPConfig for the test and reset it afterwards."""
    token = _AEP_CONFIG.set(_config())
    try:
        yield
    finally:
        _AEP_CONFIG.reset(token)


@pytest.fixture
def active_task():
    """Set an active TaskContext and reset it afterwards."""
    ctx = TaskContext(task_id="t-001", feature="search", usecase="query", agent_name="agent-a")
    token = _CURRENT_TASK.set(ctx)
    try:
        yield ctx
    finally:
        _CURRENT_TASK.reset(token)


@pytest.fixture
def with_config_sync():
    """Set an AEPConfig for the test and reset it afterwards."""
    token = _AEP_CONFIG.set(_config())
    try:
        yield
    finally:
        _AEP_CONFIG.reset(token)


@pytest.fixture
def active_task_sync():
    """Set an active TaskContext and reset it afterwards."""
    ctx = TaskContext(task_id="t-sync", feature="search", usecase="query", agent_name="agent-a")
    token = _CURRENT_TASK.set(ctx)
    try:
        yield ctx
    finally:
        _CURRENT_TASK.reset(token)


async def test_injects_metadata_from_active_task(with_config, active_task):
    create = AsyncMock(return_value=MagicMock())
    client = ae.instrument(_make_client(create))

    await client.chat.completions.create(model="gpt-5.6-terra", messages=[{"role": "user", "content": "hi"}])

    kwargs = create.await_args.kwargs
    meta = kwargs["extra_body"]["metadata"]
    tag_keys = {t.split(":")[0] for t in meta["tags"]}
    assert {"ae.project", "ae.environment", "ae.team",
            "ae.feature", "ae.usecase", "ae.agent_name"} <= tag_keys
    assert meta["trace_id"] == "t-001"


async def test_passthrough_without_task(with_config):
    create = AsyncMock(return_value=MagicMock())
    client = ae.instrument(_make_client(create))

    await client.chat.completions.create(model="gpt-5.6-terra", messages=[{"role": "user", "content": "hi"}])

    kwargs = create.await_args.kwargs
    assert "extra_body" not in kwargs


async def test_caller_metadata_wins(with_config, active_task):
    create = AsyncMock(return_value=MagicMock())
    client = ae.instrument(_make_client(create))

    await client.chat.completions.create(
        model="gpt-5.6-terra",
        messages=[{"role": "user", "content": "hi"}],
        extra_body={"metadata": {"trace_id": "caller-trace"}},
    )

    meta = create.await_args.kwargs["extra_body"]["metadata"]
    assert meta["trace_id"] == "caller-trace"            # caller value preserved
    assert any(t.startswith("ae.project:") for t in meta["tags"])  # injected keys still added


def test_instrument_before_init_raises():
    token = _AEP_CONFIG.set(None)
    try:
        with pytest.raises(RuntimeError, match="ae.init"):
            ae.instrument(_make_client(AsyncMock()))
    finally:
        _AEP_CONFIG.reset(token)


async def test_iterations_rolled_back_on_build_metadata_failure(with_config):
    """Fix 2 regression: ctx.iterations must stay unchanged when build_metadata raises."""
    from ae import AEPMissingTagError

    # Empty feature triggers AEPMissingTagError inside build_metadata
    ctx = TaskContext(task_id="t-fail", feature="", usecase="query", agent_name="agent-a")
    token = _CURRENT_TASK.set(ctx)
    try:
        create = AsyncMock(return_value=MagicMock())
        client = ae.instrument(_make_client(create))

        prior_iterations = ctx.iterations  # capture before call (should be 0)
        with pytest.raises(AEPMissingTagError):
            await client.chat.completions.create(
                model="gpt-5.6-terra", messages=[{"role": "user", "content": "hi"}]
            )

        assert ctx.iterations == prior_iterations  # rolled back, not left inflated
        create.assert_not_awaited()               # LLM call never went out
    finally:
        _CURRENT_TASK.reset(token)


async def test_iterations_increment(with_config, active_task):
    create = AsyncMock(return_value=MagicMock(_hidden_params={}))
    client = ae.instrument(_make_client(create))

    await client.chat.completions.create(model="gpt-5.6-terra", messages=[])
    await client.chat.completions.create(model="gpt-5.6-terra", messages=[])

    assert active_task.iterations == 2


async def test_guardrail_abort_before_call():
    cfg = _config(guardrail=GuardrailConfig(max_iterations=0, on_breach="abort"))
    cfg_token = _AEP_CONFIG.set(cfg)
    ctx = TaskContext(task_id="t-1", feature="f", usecase="u", agent_name="a")
    task_token = _CURRENT_TASK.set(ctx)
    create = AsyncMock(return_value=MagicMock())
    try:
        client = ae.instrument(_make_client(create))
        from ae import AEPGuardrailBreach
        with pytest.raises(AEPGuardrailBreach):
            await client.chat.completions.create(model="gpt-5.6-terra", messages=[])
        create.assert_not_awaited()   # breach raised BEFORE the LLM call
    finally:
        _CURRENT_TASK.reset(task_token)
        _AEP_CONFIG.reset(cfg_token)


async def test_guardrail_warn_proceeds():
    cfg = _config(guardrail=GuardrailConfig(max_iterations=0, on_breach="warn"))
    cfg_token = _AEP_CONFIG.set(cfg)
    ctx = TaskContext(task_id="t-1", feature="f", usecase="u", agent_name="a")
    task_token = _CURRENT_TASK.set(ctx)
    create = AsyncMock(return_value=MagicMock(_hidden_params={}))
    try:
        client = ae.instrument(_make_client(create))
        with pytest.warns(UserWarning, match="max_iterations"):
            await client.chat.completions.create(model="gpt-5.6-terra", messages=[])
        create.assert_awaited_once()   # warn does not block the call
    finally:
        _CURRENT_TASK.reset(task_token)
        _AEP_CONFIG.reset(cfg_token)


async def test_cost_accounting_best_effort(with_config, active_task):
    response = MagicMock(_hidden_params={"response_cost": 0.0123})
    create = AsyncMock(return_value=response)
    client = ae.instrument(_make_client(create))

    await client.chat.completions.create(model="gpt-5.6-terra", messages=[])

    assert active_task.cost_usd == pytest.approx(0.0123)


def test_sync_client(with_config_sync, active_task_sync):
    create = MagicMock(return_value=MagicMock(_hidden_params={}))
    client = ae.instrument(_make_client(create))

    client.chat.completions.create(model="gpt-5.6-terra", messages=[])

    meta = create.call_args.kwargs["extra_body"]["metadata"]
    assert any(t.startswith("ae.project:") for t in meta["tags"])


def test_provider_agnostic_model_string(with_config_sync, active_task_sync):
    create = MagicMock(return_value=MagicMock(_hidden_params={}))
    client = ae.instrument(_make_client(create))

    client.chat.completions.create(model="gemini-3.1-flash-lite", messages=[])

    # model passed through untouched, tags still injected
    assert create.call_args.kwargs["model"] == "gemini-3.1-flash-lite"
    tag_keys = {t.split(":")[0] for t in create.call_args.kwargs["extra_body"]["metadata"]["tags"]}
    assert "ae.feature" in tag_keys


async def test_instrument_idempotent_no_double_count(with_config, active_task):
    """Calling instrument() twice on the same client must be a no-op on the second call.

    A single .create() invocation inside an active task must increment
    ctx.iterations exactly once, not twice.
    """
    create = AsyncMock(return_value=MagicMock(_hidden_params={}))
    client = _make_client(create)

    ae.instrument(client)
    ae.instrument(client)  # second call — must be a no-op

    await client.chat.completions.create(model="gpt-5.6-terra", messages=[])

    assert active_task.iterations == 1
