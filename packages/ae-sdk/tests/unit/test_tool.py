"""Tests for ae._tool — agent retry-loop detection (@ae.tool + retry counting).

A retry = a re-execution (LLM or tool call) that starts while ctx.pending_failure
is set. Tool failures and failed LLM calls set the flag; the next attempt
consumes it and increments ctx.retries.
"""

import types

import pytest
from unittest.mock import AsyncMock, MagicMock

import ae
from ae._config import AEPConfig, _AEP_CONFIG
from ae._context import TaskContext, _CURRENT_TASK


def _make_client(create):
    completions = types.SimpleNamespace(create=create)
    chat = types.SimpleNamespace(completions=completions)
    return types.SimpleNamespace(chat=chat)


def _config():
    return AEPConfig(
        project="proj-1",
        env="test",
        api_key="sk-aep-test",
        default_tags={"team": "eng"},
        guardrail=None,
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
    ctx = TaskContext(task_id="t-tool", feature="search", usecase="query", agent_name="agent-a")
    token = _CURRENT_TASK.set(ctx)
    try:
        yield ctx
    finally:
        _CURRENT_TASK.reset(token)


# --- decorator forms ---

def test_bare_and_called_decorator_forms():
    @ae.tool
    def t1():
        return 1

    @ae.tool()
    def t2():
        return 2

    assert t1() == 1
    assert t2() == 2
    assert getattr(t1, "__ae_tool__", False)
    assert getattr(t2, "__ae_tool__", False)


def test_decorator_is_idempotent():
    @ae.tool
    def t():
        return 1

    assert ae.tool(t) is t


# --- failure counting ---

async def test_async_tool_failure_sets_pending_and_counts(active_task):
    @ae.tool
    async def flaky():
        raise ValueError("boom")

    with pytest.raises(ValueError):
        await flaky()

    assert active_task.tool_failures == 1
    assert active_task.pending_failure is True
    assert active_task.retries == 0  # no re-attempt yet


def test_sync_tool_failure_sets_pending_and_counts(active_task):
    @ae.tool
    def flaky():
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        flaky()

    assert active_task.tool_failures == 1
    assert active_task.pending_failure is True


def test_tool_noop_outside_task_boundary():
    @ae.tool
    def flaky():
        raise RuntimeError("boom")

    # No active task: exception propagates, nothing crashes.
    with pytest.raises(RuntimeError):
        flaky()


# --- retry counting: failure → re-attempt transitions ---

async def test_tool_retry_after_tool_failure(active_task):
    """fail → re-invoke tool = 1 retry; success clears the loop."""
    calls = {"n": 0}

    @ae.tool
    async def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise ValueError("transient")
        return "ok"

    for _ in range(3):
        try:
            result = await flaky()
            break
        except ValueError:
            continue

    assert result == "ok"
    assert active_task.tool_failures == 2
    assert active_task.retries == 2  # two failure→re-attempt transitions
    assert active_task.pending_failure is False


async def test_llm_call_after_tool_failure_counts_as_retry(with_config, active_task):
    """Tool fails → agent reads error, self-corrects via LLM call = retry."""
    @ae.tool
    async def flaky():
        raise ValueError("bad input")

    with pytest.raises(ValueError):
        await flaky()

    create = AsyncMock(return_value=MagicMock())
    client = ae.instrument(_make_client(create))
    await client.chat.completions.create(model="m", messages=[{"role": "user", "content": "fix"}])

    assert active_task.retries == 1
    assert active_task.pending_failure is False
    # ae.retries stamp on that very call already includes the retry
    meta = create.await_args.kwargs["extra_body"]["metadata"]
    assert "ae.retries:1" in meta["tags"]
    assert meta["ae.retries"] == 1


async def test_failed_llm_call_then_retry(with_config, active_task):
    """LLM call raises → next LLM call counts as retry."""
    create = AsyncMock(side_effect=[ConnectionError("net"), MagicMock()])
    client = ae.instrument(_make_client(create))

    with pytest.raises(ConnectionError):
        await client.chat.completions.create(model="m", messages=[{"role": "user", "content": "x"}])

    assert active_task.failed_llm_calls == 1
    assert active_task.pending_failure is True

    await client.chat.completions.create(model="m", messages=[{"role": "user", "content": "x"}])
    assert active_task.retries == 1
    assert active_task.iterations == 2


async def test_no_failures_means_zero_retries(with_config, active_task):
    """Multi-step reasoning without failures: iterations grow, retries stay 0."""
    create = AsyncMock(return_value=MagicMock())
    client = ae.instrument(_make_client(create))

    for _ in range(4):
        await client.chat.completions.create(model="m", messages=[{"role": "user", "content": "step"}])

    assert active_task.iterations == 4
    assert active_task.retries == 0
    meta = create.await_args.kwargs["extra_body"]["metadata"]
    assert "ae.retries:0" in meta["tags"]


async def test_trailing_failure_is_not_a_retry(active_task):
    """A failure with no subsequent re-attempt is not a retry (stop condition)."""
    @ae.tool
    async def flaky():
        raise ValueError("fatal")

    with pytest.raises(ValueError):
        await flaky()

    assert active_task.tool_failures == 1
    assert active_task.retries == 0


async def test_successful_tool_call_does_not_touch_counters(active_task):
    @ae.tool
    async def ok():
        return "fine"

    assert await ok() == "fine"
    assert active_task.tool_failures == 0
    assert active_task.retries == 0
    assert active_task.pending_failure is False


# --- Soft failures: MCP isError + failure_when (SEP-1303) --------------------


async def test_mcp_iserror_dict_counts_as_failure(active_task):
    """MCP tool-execution errors return isError:true instead of raising."""
    @ae.tool
    async def mcp_tool():
        return {"content": [{"type": "text", "text": "rate limit exceeded"}], "isError": True}

    result = await mcp_tool()
    assert result["isError"] is True          # result passes through unchanged
    assert active_task.tool_failures == 1
    assert active_task.pending_failure is True


async def test_mcp_iserror_object_counts_as_failure(active_task):
    class CallToolResult:
        isError = True
        content = []

    @ae.tool
    async def mcp_tool():
        return CallToolResult()

    await mcp_tool()
    assert active_task.tool_failures == 1


async def test_mcp_iserror_false_is_success(active_task):
    @ae.tool
    async def mcp_tool():
        return {"content": [], "isError": False}

    await mcp_tool()
    assert active_task.tool_failures == 0
    assert active_task.pending_failure is False


async def test_failure_when_predicate(active_task):
    @ae.tool(failure_when=lambda r: isinstance(r, dict) and "error" in r)
    async def soft_tool(fail: bool):
        return {"error": "no flights found"} if fail else {"flights": [1]}

    await soft_tool(True)
    assert active_task.tool_failures == 1
    assert active_task.pending_failure is True

    await soft_tool(False)                    # re-attempt consumes the flag
    assert active_task.retries == 1
    assert active_task.pending_failure is False


async def test_broken_predicate_never_breaks_tool(active_task):
    @ae.tool(failure_when=lambda r: r.nonexistent_attr)  # raises inside predicate
    async def t():
        return {"ok": True}

    assert await t() == {"ok": True}          # tool result unaffected
    assert active_task.tool_failures == 0


# --- t.report_failure(): manual signal for judge/quality redos ---------------


async def test_report_failure_marks_next_llm_call_as_retry(with_config, active_task):
    create = AsyncMock(return_value=MagicMock())
    client = ae.instrument(_make_client(create))

    await client.chat.completions.create(model="m", messages=[{"role": "user", "content": "draft"}])
    active_task.report_failure()              # e.g. LLM-as-judge rejected the draft
    await client.chat.completions.create(model="m", messages=[{"role": "user", "content": "redo"}])

    assert active_task.retries == 1
    meta = create.await_args.kwargs["extra_body"]["metadata"]
    assert "ae.retries:1" in meta["tags"]


# --- Repeated-tool-call loop signal ------------------------------------------


async def test_consecutive_same_tool_counts_repeats(active_task):
    @ae.tool
    async def search():
        return "r"

    @ae.tool
    async def other():
        return "o"

    await search()
    await search()
    await search()   # 3 consecutive → 2 repeat transitions
    await other()    # different tool → run breaks
    await search()   # not consecutive with previous search

    assert active_task.tool_calls == 5
    assert active_task.tool_repeats == 2


async def test_distinct_tools_have_zero_repeats(active_task):
    @ae.tool
    async def a():
        return 1

    @ae.tool
    async def b():
        return 2

    await a()
    await b()
    await a()
    assert active_task.tool_repeats == 0


async def test_tool_repeats_stamped_only_when_positive(with_config, active_task):
    create = AsyncMock(return_value=MagicMock())
    client = ae.instrument(_make_client(create))

    @ae.tool
    async def t():
        return 1

    # No repeats yet → tag absent
    await client.chat.completions.create(model="m", messages=[{"role": "user", "content": "x"}])
    tags = create.await_args.kwargs["extra_body"]["metadata"]["tags"]
    assert not any(x.startswith("ae.tool_repeats:") for x in tags)

    await t()
    await t()   # 1 repeat
    await client.chat.completions.create(model="m", messages=[{"role": "user", "content": "x"}])
    tags = create.await_args.kwargs["extra_body"]["metadata"]["tags"]
    assert "ae.tool_repeats:1" in tags
