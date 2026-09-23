"""Tests for ae.adk.instrument_model — single-seam ADK instrumentation.

R1 (this file): prove the injection brain fires at the ADK acompletion seam:
  - six-tag metadata lands in extra_body["metadata"] (proxy body shape)
  - trace_id == task_id
  - iterations bump, cost accrues
  - passthrough when no active task
  - idempotent; rejects non-LiteLlm models
  - system-prompt capture is invoked with the seam's messages
"""

import types

import pytest
from unittest.mock import MagicMock

import ae.adk
import ae._baggage as _baggage
from ae._config import AEPConfig, GuardrailConfig, _AEP_CONFIG
from ae._context import TaskContext, _CURRENT_TASK


class _RecordingClient:
    """Mimics ADK's LiteLLMClient: a plain object exposing async acompletion.

    Records the kwargs it was called with and returns a fake litellm
    ModelResponse carrying _hidden_params (so _account can read cost).
    """

    def __init__(self, cost: float | None = 0.0012) -> None:
        self.received: dict | None = None
        self._cost = cost

    async def acompletion(self, *args, **kwargs):
        self.received = kwargs
        resp = MagicMock()
        resp._hidden_params = {"response_cost": self._cost} if self._cost is not None else {}
        return resp


def _make_model(cost: float | None = 0.0012):
    """Minimal stand-in for ADK LiteLlm: exposes .llm_client.acompletion."""
    return types.SimpleNamespace(llm_client=_RecordingClient(cost=cost))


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
    token = _AEP_CONFIG.set(_config())
    try:
        yield
    finally:
        _AEP_CONFIG.reset(token)


@pytest.fixture
def active_task():
    ctx = TaskContext(
        task_id="t-adk",
        feature="vehicle-diagnostics",
        usecase="fault-triage",
        agent_name="service-advisor",
    )
    token = _CURRENT_TASK.set(ctx)
    try:
        yield ctx
    finally:
        _CURRENT_TASK.reset(token)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    """Keep tests hermetic: capture prompt-capture calls instead of POSTing."""
    calls: list[tuple] = []
    monkeypatch.setattr(
        _baggage,
        "capture_system_prompt",
        lambda *a, **k: calls.append((a, k)),
    )
    return calls


async def test_injects_metadata_at_acompletion_seam(with_config, active_task):
    model = ae.adk.instrument_model(_make_model())

    await model.llm_client.acompletion(
        model="openai/tier-auto",
        messages=[
            {"role": "system", "content": "You are a service advisor."},
            {"role": "user", "content": "brakes grinding"},
        ],
        tools=None,
    )

    meta = model.llm_client.received["extra_body"]["metadata"]
    tag_keys = {t.split(":")[0] for t in meta["tags"]}
    assert {
        "ae.project", "ae.environment", "ae.team",
        "ae.feature", "ae.usecase", "ae.agent_name",
    } <= tag_keys
    assert meta["trace_id"] == "t-adk"
    assert "ae.feature:vehicle-diagnostics" in meta["tags"]
    assert "ae.task_id:t-adk" in meta["tags"]


async def test_captures_system_prompt_from_seam(with_config, active_task, _no_network):
    model = ae.adk.instrument_model(_make_model())

    await model.llm_client.acompletion(
        model="openai/tier-auto",
        messages=[{"role": "system", "content": "You are a service advisor."}],
        tools=None,
    )

    assert _no_network, "capture_system_prompt should have been invoked at the seam"
    (_args, _kwargs) = _no_network[0]
    assert "You are a service advisor." in _args


async def test_bumps_iterations(with_config, active_task):
    model = ae.adk.instrument_model(_make_model())
    assert active_task.iterations == 0

    await model.llm_client.acompletion(model="openai/tier-auto", messages=[], tools=None)

    assert active_task.iterations == 1


async def test_accrues_cost_from_hidden_params(with_config, active_task):
    model = ae.adk.instrument_model(_make_model(cost=0.0012))

    await model.llm_client.acompletion(model="openai/tier-auto", messages=[], tools=None)

    assert active_task.cost_usd == pytest.approx(0.0012)


async def test_passthrough_without_task(with_config):
    model = ae.adk.instrument_model(_make_model())

    await model.llm_client.acompletion(model="openai/tier-auto", messages=[], tools=None)

    assert "extra_body" not in model.llm_client.received


async def test_caller_metadata_wins(with_config, active_task):
    model = ae.adk.instrument_model(_make_model())

    await model.llm_client.acompletion(
        model="openai/tier-auto",
        messages=[],
        tools=None,
        extra_body={"metadata": {"trace_id": "caller-trace"}},
    )

    meta = model.llm_client.received["extra_body"]["metadata"]
    assert meta["trace_id"] == "caller-trace"  # caller value preserved
    assert any(t.startswith("ae.project:") for t in meta["tags"])  # injected keys still added


async def test_idempotent(with_config, active_task):
    model = _make_model()
    ae.adk.instrument_model(model)
    wrapped_once = model.llm_client.acompletion

    ae.adk.instrument_model(model)

    assert model.llm_client.acompletion is wrapped_once


def test_rejects_non_litellm_model():
    with pytest.raises(TypeError, match="llm_client.acompletion"):
        ae.adk.instrument_model(types.SimpleNamespace())


async def test_iterations_rolled_back_on_build_metadata_failure(with_config):
    """A missing mandatory tag must not leave iterations incremented."""
    ctx = TaskContext(task_id="t-fail", feature="", usecase="query", agent_name="agent-a")
    token = _CURRENT_TASK.set(ctx)
    try:
        model = ae.adk.instrument_model(_make_model())
        with pytest.raises(Exception):
            await model.llm_client.acompletion(model="openai/tier-auto", messages=[], tools=None)
        assert ctx.iterations == 0
    finally:
        _CURRENT_TASK.reset(token)


# ---------------------------------------------------------------------------
# ae.adk.agent_task — per-sub-agent task identity via ADK callbacks.
#
# Each ADK agent gets its OWN before_model_callback that stamps a distinct
# TaskContext (own feature/usecase/agent + fresh task_id) onto _CURRENT_TASK
# right before the shared acompletion seam fires — no ae.task() in the runner.
# ADK invokes these callbacks by keyword (callback_context=, llm_request=) and
# inline in the same context as generate_content_async, so the set() is visible
# to the instrument_model wrapper. These tests exercise that contract with a
# stand-in callback_context.
# ---------------------------------------------------------------------------


def _cbctx(invocation_id: str = "inv-1"):
    """Stand-in for ADK's CallbackContext: only .invocation_id is read."""
    return types.SimpleNamespace(invocation_id=invocation_id)


@pytest.fixture
def clean_task():
    """Pin _CURRENT_TASK to None and restore after — agent_task.set() has no reset."""
    token = _CURRENT_TASK.set(None)
    try:
        yield
    finally:
        _CURRENT_TASK.reset(token)


@pytest.fixture(autouse=True)
def _no_register(monkeypatch):
    """Neutralize the fire-and-forget control-plane upsert during unit tests."""
    monkeypatch.setattr(ae.adk, "register_agent", lambda *a, **k: None)


def test_agent_task_returns_adk_callbacks():
    cbs = ae.adk.agent_task(feature="f", usecase="u", agent="a")
    assert set(cbs) == {"before_model_callback", "after_agent_callback"}
    assert callable(cbs["before_model_callback"])
    assert callable(cbs["after_agent_callback"])


def test_before_model_callback_stamps_agent_identity(clean_task):
    cbs = ae.adk.agent_task(
        feature="fault-diagnosis", usecase="dtc-lookup", agent="diagnostic-agent"
    )

    ret = cbs["before_model_callback"](callback_context=_cbctx("inv-1"), llm_request=object())

    assert ret is None  # None => ADK proceeds with the real LLM call
    ctx = _CURRENT_TASK.get()
    assert ctx is not None
    assert (ctx.feature, ctx.usecase, ctx.agent_name) == (
        "fault-diagnosis", "dtc-lookup", "diagnostic-agent",
    )
    assert ctx.task_id  # a fresh uuid7 was minted


def test_task_id_stable_across_calls_same_invocation(clean_task):
    before = ae.adk.agent_task(feature="f", usecase="u", agent="a")["before_model_callback"]

    before(callback_context=_cbctx("inv-1"), llm_request=None)
    first = _CURRENT_TASK.get().task_id
    before(callback_context=_cbctx("inv-1"), llm_request=None)
    second = _CURRENT_TASK.get().task_id

    assert first == second  # same agent, same invocation => one task_id (iterations accrue)


def test_task_id_differs_across_invocations(clean_task):
    before = ae.adk.agent_task(feature="f", usecase="u", agent="a")["before_model_callback"]

    before(callback_context=_cbctx("inv-1"), llm_request=None)
    id1 = _CURRENT_TASK.get().task_id
    before(callback_context=_cbctx("inv-2"), llm_request=None)
    id2 = _CURRENT_TASK.get().task_id

    assert id1 != id2


def test_after_agent_callback_evicts_invocation(clean_task):
    cbs = ae.adk.agent_task(feature="f", usecase="u", agent="a")
    before, after = cbs["before_model_callback"], cbs["after_agent_callback"]

    before(callback_context=_cbctx("inv-1"), llm_request=None)
    id1 = _CURRENT_TASK.get().task_id
    after(callback_context=_cbctx("inv-1"))
    before(callback_context=_cbctx("inv-1"), llm_request=None)
    id2 = _CURRENT_TASK.get().task_id

    assert id1 != id2  # cache evicted => a new task is minted for the next invocation


@pytest.mark.parametrize(
    "kwargs",
    [
        {"feature": "", "usecase": "u", "agent": "a"},
        {"feature": "f", "usecase": "  ", "agent": "a"},
        {"feature": "f", "usecase": "u", "agent": ""},
    ],
)
def test_agent_task_requires_mandatory_tags(kwargs):
    from ae._exceptions import AEPMissingTagError

    with pytest.raises(AEPMissingTagError):
        ae.adk.agent_task(**kwargs)


async def test_before_callback_plus_instrument_model_injects_agent_tags(with_config, clean_task):
    """End-to-end: the callback's identity reaches the instrumented seam."""
    cbs = ae.adk.agent_task(
        feature="safety-assessment", usecase="urgency-ruling", agent="urgency-assessor"
    )
    model = ae.adk.instrument_model(_make_model())

    # Mirror ADK: fire before_model_callback, then run the seam in the same context.
    cbs["before_model_callback"](callback_context=_cbctx("inv-9"), llm_request=None)
    await model.llm_client.acompletion(model="openai/tier-auto", messages=[], tools=None)

    meta = model.llm_client.received["extra_body"]["metadata"]
    assert "ae.feature:safety-assessment" in meta["tags"]
    assert "ae.usecase:urgency-ruling" in meta["tags"]
    assert "ae.agent_name:urgency-assessor" in meta["tags"]
    # trace_id is this agent's own freshly minted task_id
    assert meta["trace_id"] == _CURRENT_TASK.get().task_id


def test_session_id_defaults_to_invocation_id(clean_task):
    """Without an explicit session_id, agents share the ADK invocation_id as session."""
    before_a = ae.adk.agent_task(feature="f1", usecase="u", agent="a1")["before_model_callback"]
    before_b = ae.adk.agent_task(feature="f2", usecase="u", agent="a2")["before_model_callback"]

    before_a(callback_context=_cbctx("inv-7"), llm_request=None)
    ctx_a = _CURRENT_TASK.get()
    before_b(callback_context=_cbctx("inv-7"), llm_request=None)
    ctx_b = _CURRENT_TASK.get()

    # Same network run: shared session, distinct per-agent tasks
    assert ctx_a.session_id == "inv-7"
    assert ctx_b.session_id == "inv-7"
    assert ctx_a.task_id != ctx_b.task_id


def test_session_id_differs_across_invocations(clean_task):
    before = ae.adk.agent_task(feature="f", usecase="u", agent="a")["before_model_callback"]

    before(callback_context=_cbctx("inv-1"), llm_request=None)
    s1 = _CURRENT_TASK.get().session_id
    before(callback_context=_cbctx("inv-2"), llm_request=None)
    s2 = _CURRENT_TASK.get().session_id

    assert s1 == "inv-1" and s2 == "inv-2"


def test_explicit_session_id_overrides_invocation_id(clean_task):
    before = ae.adk.agent_task(
        feature="f", usecase="u", agent="a", session_id="custom-run"
    )["before_model_callback"]

    before(callback_context=_cbctx("inv-1"), llm_request=None)

    assert _CURRENT_TASK.get().session_id == "custom-run"
