"""Tests for the background prompt_compress eval path (run_eval_and_promote).

Covers the replay-and-compare wiring: the background evaluator now swaps the
compressed system prompt into a REAL captured message list and replays it
against the original model — the same real-output-vs-real-output comparison
trigger_eval already did — instead of the abstract prompt-text-vs-prompt-text
fallback (deliberately removed; a real trace with a system message is
required, or the item stays pending_eval for retry).
"""
from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import domains.eval_gate.runner as eval_runner
from domains.eval_gate.runner import run_eval_and_promote

ITEM_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")
PROJECT_ID = uuid.UUID("33333333-3333-3333-3333-333333333333")

COMPRESSED_TEXT = "banking policy KYC AML sanctions concise"
ORIGINAL_TEXT = "You are a banking assistant. Follow KYC/AML/sanctions policy in full detail."


def _item_row(payload: dict) -> dict:
    return {
        "id": ITEM_ID,
        "project_id": PROJECT_ID,
        "kind": "prompt_compress",
        "scope": {"feature": "banking-faq"},
        "payload": payload,
        "quality_risk": "eval_required",
        "status": "pending_eval",
    }


def _make_pool():
    conn = MagicMock()
    conn.fetchrow = AsyncMock(side_effect=[
        None,  # placeholder; overwritten per-test via side_effect reassignment
    ])
    conn.execute = AsyncMock(return_value="UPDATE 1")
    acquire_cm = MagicMock()
    acquire_cm.__aenter__ = AsyncMock(return_value=conn)
    acquire_cm.__aexit__ = AsyncMock(return_value=None)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=acquire_cm)
    return pool, conn


def _resp(payload: dict) -> MagicMock:
    r = MagicMock()
    r.raise_for_status = MagicMock(return_value=None)
    r.json = MagicMock(return_value=payload)
    return r


def _chat_resp(content: str) -> MagicMock:
    return _resp({"choices": [{"message": {"content": content}}]})


def _make_gateway_client(*responses: MagicMock):
    gw = MagicMock()
    gw.post = AsyncMock(side_effect=list(responses))
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=gw)
    cm.__aexit__ = AsyncMock(return_value=None)
    return cm, gw


async def test_missing_preview_stays_pending_eval_no_langfuse_call():
    """No compressed_system_preview at all — must not query Langfuse, must not dismiss."""
    pool, conn = _make_pool()
    conn.fetchrow.side_effect = [_item_row(payload={})]
    langfuse = MagicMock()
    langfuse.observations.get_many = AsyncMock()

    result = await run_eval_and_promote(ITEM_ID, pool, langfuse)

    assert result.scores_submitted == 0
    assert result.gate_passed is False
    langfuse.observations.get_many.assert_not_awaited()
    conn.execute.assert_not_called()


async def test_no_scoped_trace_with_system_message_stays_pending_eval():
    """Preview exists but no scoped trace has a system message to swap —
    must NOT fall back to an abstract text-vs-text comparison; stays pending_eval."""
    pool, conn = _make_pool()
    payload = {
        "compressed_system_preview": {"original_text": ORIGINAL_TEXT, "compressed_text": COMPRESSED_TEXT},
        "model_name": "tier-mid",
    }
    conn.fetchrow.side_effect = [_item_row(payload), {"key": "retail-banking"}]

    obs = MagicMock()
    obs.input = [{"role": "user", "content": "What is my balance?"}]  # no system message
    obs.output = "Your balance is $100."
    obs.trace_id = "trace-no-system"
    obs_result = MagicMock()
    obs_result.data = [obs]
    langfuse = MagicMock()
    langfuse.observations.get_many = AsyncMock(return_value=obs_result)

    result = await run_eval_and_promote(ITEM_ID, pool, langfuse)

    assert result.scores_submitted == 0
    assert result.gate_passed is False
    conn.execute.assert_not_called()  # never reaches _set_status


async def test_replays_real_trace_against_original_model_and_passes():
    """A scoped trace WITH a system message: swap compressed prompt in, replay
    against the original model, then judge real output vs real output."""
    pool, conn = _make_pool()
    payload = {
        "compressed_system_preview": {"original_text": ORIGINAL_TEXT, "compressed_text": COMPRESSED_TEXT},
        "model_name": "tier-mid",
    }
    conn.fetchrow.side_effect = [_item_row(payload), {"key": "retail-banking"}]

    obs = MagicMock()
    obs.input = [
        {"role": "system", "content": ORIGINAL_TEXT},
        {"role": "user", "content": "What is my balance?"},
    ]
    obs.output = "Your balance is $100, in line with KYC-verified records."
    obs.trace_id = "trace-with-system"
    obs_result = MagicMock()
    obs_result.data = [obs]
    langfuse = MagicMock()
    langfuse.observations.get_many = AsyncMock(return_value=obs_result)

    replay_resp = _chat_resp("Your balance is $100, per policy.")
    judge_resp = _chat_resp('{"score": 0.85, "reasoning": "Preserves intent and policy constraints."}')
    client_cm, gw = _make_gateway_client(replay_resp, judge_resp)

    with patch.object(eval_runner.httpx, "AsyncClient", return_value=client_cm):
        result = await run_eval_and_promote(ITEM_ID, pool, langfuse)

    assert result.gate_passed is True
    assert result.mean_score == 0.85
    assert result.scores_submitted == 1

    assert gw.post.await_count == 2
    replay_call, judge_call = gw.post.await_args_list

    # Replay call: swaps the system message for the compressed prompt, keeps the
    # user turn, and runs against the ORIGINAL model (payload.model_name).
    replay_body = replay_call.kwargs["json"]
    assert replay_body["model"] == "tier-mid"
    sys_msg = next(m for m in replay_body["messages"] if m["role"] == "system")
    assert sys_msg["content"] == COMPRESSED_TEXT
    user_msg = next(m for m in replay_body["messages"] if m["role"] == "user")
    assert user_msg["content"] == "What is my balance?"
    assert replay_body["metadata"]["tags"] == eval_runner._EVAL_INTERNAL_TAGS
    assert "no-log" not in replay_body

    # Judge call: the replayed output must land in {new_output}, not be dropped.
    judge_body = judge_call.kwargs["json"]
    judge_user_content = judge_body["messages"][1]["content"]
    assert "Your balance is $100, per policy." in judge_user_content
    assert obs.output in judge_user_content
    assert "no-log" not in judge_body

    # Persisted trace-score entry carries the real trace_id and the replayed output.
    persisted_call = conn.execute.await_args_list[-1]
    trace_scores_json = persisted_call.args[-1]
    import json as _json
    trace_scores = _json.loads(trace_scores_json)
    assert trace_scores[0]["trace_id"] == "trace-with-system"
    assert trace_scores[0]["candidate_output"] == "Your balance is $100, per policy."
