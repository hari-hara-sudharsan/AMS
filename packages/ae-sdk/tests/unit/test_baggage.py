"""Tests for ae._baggage: six-tag metadata assembly (SDK-05, MT-01)."""

import pytest
from ae._context import TaskContext
from ae._baggage import build_metadata


def test_build_metadata_six_tags():
    """build_metadata() returns dict with all six required tag keys (SDK-05)."""
    ctx = TaskContext(task_id="t-001", feature="search", usecase="query", agent_name="agent-a")
    global_tags = {"project": "proj-1", "environment": "test", "team": "eng"}
    meta = build_metadata(ctx, global_tags)
    tags = meta["tags"]
    tag_keys = {t.split(":")[0] for t in tags}
    assert "ae.project" in tag_keys
    assert "ae.environment" in tag_keys
    assert "ae.team" in tag_keys
    assert "ae.feature" in tag_keys
    assert "ae.usecase" in tag_keys
    assert "ae.agent_name" in tag_keys


def test_metadata_tag_values():
    """build_metadata() tag values match the input (SDK-05)."""
    ctx = TaskContext(task_id="t-001", feature="billing", usecase="invoice", agent_name="invoice-bot")
    meta = build_metadata(ctx, {"project": "acme", "environment": "prod", "team": "finance"})
    tags_dict = {t.split(":", 1)[0]: t.split(":", 1)[1] for t in meta["tags"]}
    assert tags_dict["ae.project"] == "acme"
    assert tags_dict["ae.environment"] == "prod"
    assert tags_dict["ae.team"] == "finance"
    assert tags_dict["ae.feature"] == "billing"
    assert tags_dict["ae.usecase"] == "invoice"
    assert tags_dict["ae.agent_name"] == "invoice-bot"


def test_metadata_includes_tags_dict_for_policy_hooks():
    """build_metadata() emits dict tags for OPA/policy hooks while preserving Langfuse tag list."""
    ctx = TaskContext(
        task_id="t-001",
        feature="billing",
        usecase="invoice",
        agent_name="invoice-bot",
        extra_tags={"priority": "high"},
    )
    meta = build_metadata(ctx, {"project": "acme", "environment": "prod", "team": "finance"})

    assert isinstance(meta["tags"], list)
    assert meta["tags_dict"]["ae.project"] == "acme"
    assert meta["tags_dict"]["ae.environment"] == "prod"
    assert meta["tags_dict"]["ae.team"] == "finance"
    assert meta["tags_dict"]["ae.feature"] == "billing"
    assert meta["tags_dict"]["ae.usecase"] == "invoice"
    assert meta["tags_dict"]["ae.agent_name"] == "invoice-bot"
    assert meta["tags_dict"]["priority"] == "high"


def test_metadata_includes_trace_id():
    """build_metadata() includes trace_id and session_id equal to task_id (SDK-05, D-09)."""
    ctx = TaskContext(task_id="uuid7-abc-123", feature="f", usecase="u", agent_name="a")
    meta = build_metadata(ctx, {"project": "p", "environment": "e", "team": "t"})
    assert meta["trace_id"] == "uuid7-abc-123"
    assert meta["ae_task_id"] == "uuid7-abc-123"
    assert meta["session_id"] == "uuid7-abc-123"


def test_metadata_generation_name():
    """build_metadata() sets generation_name to usecase (SDK-05)."""
    ctx = TaskContext(task_id="t-1", feature="f", usecase="my-usecase", agent_name="a")
    meta = build_metadata(ctx, {"project": "p", "environment": "e", "team": "t"})
    assert meta["generation_name"] == "my-usecase"


def test_project_isolation_in_tags():
    """Different project values produce distinct ae.project tag values (MT-01)."""
    ctx = TaskContext(task_id="t-1", feature="f", usecase="u", agent_name="a")
    meta_a = build_metadata(ctx, {"project": "tenant-a", "environment": "prod", "team": "t"})
    meta_b = build_metadata(ctx, {"project": "tenant-b", "environment": "prod", "team": "t"})
    tags_a = {t.split(":", 1)[0]: t.split(":", 1)[1] for t in meta_a["tags"]}
    tags_b = {t.split(":", 1)[0]: t.split(":", 1)[1] for t in meta_b["tags"]}
    assert tags_a["ae.project"] == "tenant-a"
    assert tags_b["ae.project"] == "tenant-b"
    assert tags_a["ae.project"] != tags_b["ae.project"]


def test_extra_tags_appended():
    """extra_tags from TaskContext are included in the tags list (SDK-06 t.tag())."""
    ctx = TaskContext(
        task_id="t-2", feature="f", usecase="u", agent_name="a",
        extra_tags={"user_segment": "premium", "ab_test": "variant-b"}
    )
    meta = build_metadata(ctx, {"project": "p", "environment": "e", "team": "t"})
    tag_keys = {t.split(":")[0] for t in meta["tags"]}
    assert "user_segment" in tag_keys
    assert "ab_test" in tag_keys


def test_session_id_falls_back_to_task_id():
    """Without an explicit session_id, metadata.session_id == task_id (one task == one session)."""
    ctx = TaskContext(task_id="t-abc", feature="f", usecase="u", agent_name="a")
    meta = build_metadata(ctx, {"project": "p", "environment": "e", "team": "t"})
    assert meta["session_id"] == "t-abc"
    assert "ae.session_id:t-abc" in meta["tags"]


def test_explicit_session_id_shared_across_tasks():
    """An explicit session_id overrides the task_id fallback and lands in both metadata and tags."""
    ctx = TaskContext(
        task_id="t-1", feature="f", usecase="u", agent_name="a", session_id="net-run-9"
    )
    meta = build_metadata(ctx, {"project": "p", "environment": "e", "team": "t"})
    assert meta["session_id"] == "net-run-9"
    assert "ae.session_id:net-run-9" in meta["tags"]
    # trace_id stays the per-task id — per-agent traces are preserved
    assert meta["trace_id"] == "t-1"
    assert meta["ae_task_id"] == "t-1"
