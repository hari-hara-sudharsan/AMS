"""Tests for ae._task: decorator and async context manager (SDK-02, SDK-03, SDK-05, SDK-06)."""

import asyncio
import pytest
from ae._context import TaskContext, _CURRENT_TASK
from ae._exceptions import AEPGuardrailBreach


def test_task_context_default_fields():
    """TaskContext initialises with empty defaults."""
    ctx = TaskContext()
    assert ctx.task_id == ""
    assert ctx.iterations == 0
    assert ctx.cost_usd == 0.0
    assert ctx.extra_tags == {}


async def test_decorator_creates_task_id():
    """@ae.task creates a TaskContext with a non-empty uuid7 task_id (SDK-02)."""
    import ae

    @ae.task(feature="search", usecase="query", agent="agent-a")
    async def my_fn():
        ctx = _CURRENT_TASK.get()
        assert ctx is not None
        assert len(ctx.task_id) > 0
        assert ctx.feature == "search"
        assert ctx.usecase == "query"
        assert ctx.agent_name == "agent-a"

    await my_fn()


async def test_decorator_context_cleaned_up():
    """After the decorated function returns, _CURRENT_TASK is reset (SDK-02)."""
    import ae

    @ae.task(feature="f", usecase="u", agent="a")
    async def my_fn():
        pass

    assert _CURRENT_TASK.get() is None
    await my_fn()
    assert _CURRENT_TASK.get() is None


async def test_async_context_manager_returns_task_context():
    """async with ae.task() as t — t is a TaskContext with non-empty task_id (SDK-03)."""
    import ae

    async with ae.task(feature="chat", usecase="completion", agent="agent-b") as t:
        assert isinstance(t, TaskContext)
        assert len(t.task_id) > 0
        assert t.feature == "chat"


async def test_async_context_manager_propagates_across_await():
    """task_id and tags stay in context across awaits (SDK-03)."""
    import ae

    async def check_inside():
        ctx = _CURRENT_TASK.get()
        assert ctx is not None
        return ctx.task_id

    async with ae.task(feature="pipeline", usecase="step", agent="a") as t:
        task_id_inside = await check_inside()
        assert task_id_inside == t.task_id


async def test_async_context_manager_resets_after_exit():
    """After async with exits, _CURRENT_TASK is reset to prior value (SDK-03)."""
    import ae

    assert _CURRENT_TASK.get() is None
    async with ae.task(feature="f", usecase="u", agent="a"):
        pass
    assert _CURRENT_TASK.get() is None


async def test_late_tag_update():
    """t.tag(key=value) updates extra_tags on the active TaskContext (SDK-06)."""
    import ae

    async with ae.task(feature="f", usecase="u", agent="a") as t:
        t.tag(user_segment="premium")
        assert t.extra_tags.get("user_segment") == "premium"
        t.tag(ab_test="variant-a")
        assert t.extra_tags.get("ab_test") == "variant-a"


async def test_two_tasks_have_different_task_ids():
    """Two separate task invocations get distinct task_ids."""
    import ae

    ids = []
    async with ae.task(feature="f", usecase="u", agent="a") as t1:
        ids.append(t1.task_id)
    async with ae.task(feature="f", usecase="u", agent="a") as t2:
        ids.append(t2.task_id)
    assert ids[0] != ids[1]


async def test_concurrent_tasks_isolate_context():
    """Two concurrent async tasks do not share TaskContext state."""
    import ae

    results = {}

    async def task_a():
        async with ae.task(feature="feature-a", usecase="u", agent="a") as t:
            await asyncio.sleep(0)  # yield to allow task_b to run
            results["a"] = t.feature

    async def task_b():
        async with ae.task(feature="feature-b", usecase="u", agent="b") as t:
            await asyncio.sleep(0)
            results["b"] = t.feature

    await asyncio.gather(asyncio.create_task(task_a()), asyncio.create_task(task_b()))
    assert results["a"] == "feature-a"
    assert results["b"] == "feature-b"


async def test_session_id_defaults_to_empty():
    """ae.task() without session_id leaves TaskContext.session_id empty (falls back to task_id in baggage)."""
    import ae

    async with ae.task(feature="f", usecase="u", agent="a") as t:
        assert t.session_id == ""


async def test_shared_session_id_across_tasks():
    """Multiple tasks passing the same session_id share it while keeping distinct task_ids."""
    import ae

    run_id = "network-run-001"
    async with ae.task(feature="f1", usecase="u", agent="a1", session_id=run_id) as t1:
        pass
    async with ae.task(feature="f2", usecase="u", agent="a2", session_id=run_id) as t2:
        pass
    assert t1.session_id == run_id
    assert t2.session_id == run_id
    assert t1.task_id != t2.task_id


async def test_decorator_propagates_session_id():
    """@ae.task(session_id=...) stamps session_id on the TaskContext (SDK-02)."""
    import ae

    @ae.task(feature="f", usecase="u", agent="a", session_id="run-42")
    async def my_fn():
        ctx = _CURRENT_TASK.get()
        assert ctx is not None
        assert ctx.session_id == "run-42"

    await my_fn()
