"""Eval-gate endpoints.

Endpoints (mounted under /action-items):
  GET  /eval-check
  POST /{item_id}/trigger-eval

NOTE: this router MUST be mounted before domains/lifecycle, whose
`/{item_id}` would otherwise swallow the literal `/eval-check`.
"""
from __future__ import annotations

import json
import logging
import os
import uuid

from datetime import datetime, timedelta, timezone
from typing import Optional

import asyncpg
import httpx
from db import get_action_item_by_id
from deps import get_langfuse, get_pool
from fastapi import APIRouter, Depends, HTTPException
from langfuse.api import AsyncLangfuseAPI
from pydantic import BaseModel

from domains._shared import (
    _GATEWAY_SSL_VERIFY,
    _get_langfuse_sdk_client,
    _parse_jsonb,
    _prompt_fingerprint,
    _public_model_name,
    _resolve_project_id,
    _system_text,
)
from domains.eval_gate.gate import _DEFAULT_EVAL_THRESHOLD, _EVAL_RESULTS, _get_eval_threshold

from domains._shared import ACTION_ITEMS_PREFIX

logger = logging.getLogger(__name__)

router = APIRouter(prefix=ACTION_ITEMS_PREFIX, tags=["action-items"])

@router.get("/eval-check")
async def eval_check(
    action_item_id: str,
    pool: asyncpg.Pool = Depends(get_pool),
    langfuse: AsyncLangfuseAPI = Depends(get_langfuse),
) -> dict:
    """GET /action-items/eval-check?action_item_id={id} â€” fetch eval score for an action item.

    Returns the gate score and the configured threshold. eval_score is null when no
    eval has run yet. Resolution order (most â†’ least durable):
      1. Postgres payload._eval_score â€” persisted by trigger-eval, survives restarts.
      2. In-process cache â€” immediate, but lost on restart.
      3. Langfuse â€” async, can lag and only returns the latest single sample.

    MUST be registered before /{item_id} â€” FastAPI matches routes in order and the uuid.UUID
    typed path param would reject 'eval-check' with 422 if /{item_id} is matched first.
    """
    threshold = _get_eval_threshold()
    score_name = f"aep-eval-{action_item_id}"
    # Best-effort Langfuse host so the dashboard can deep-link each evaluated trace.
    langfuse_host = os.environ.get("LANGFUSE_HOST", "")
    # 1. Durable: Postgres payload._eval_score (survives AIE restart/redeploy so a
    #    passed gate never flaps back to locked). Informational endpoint: surface the
    #    freshness timestamp so the dashboard can distinguish never-evaluated vs
    #    stale vs fresh; do NOT fail-closed here (that is the apply gate's job).
    try:
        async with pool.acquire() as conn:
            db_row = await conn.fetchrow(
                "SELECT (payload->>'_eval_score')::float AS s, payload->>'_eval_score_at' AS at, "
                "payload->'_eval_trace_scores' AS trace_scores "
                "FROM action_items WHERE id = $1",
                uuid.UUID(action_item_id),
            )
        if db_row is not None and db_row["s"] is not None:
            raw_ts = db_row["trace_scores"]
            per_trace = json.loads(raw_ts) if isinstance(raw_ts, str) else (raw_ts or [])
            return {
                "eval_score": float(db_row["s"]),
                "eval_score_at": db_row["at"],
                "threshold": threshold,
                "per_trace_scores": per_trace,
                "langfuse_host": langfuse_host,
            }
    except Exception as exc:
        logger.warning("eval_check: db read failed for %s: %s", action_item_id, exc)
    # 2. In-process cache.
    entry = _EVAL_RESULTS.get(str(action_item_id))
    if entry is not None:
        if isinstance(entry, tuple):
            cached_score, cached_at = entry
        else:
            cached_score, cached_at = entry, None
        return {
            "eval_score": cached_score,
            "eval_score_at": cached_at.isoformat() if cached_at else None,
            "threshold": threshold,
            "per_trace_scores": [],
            "langfuse_host": langfuse_host,
        }
    try:
        result = await langfuse.scores.get_many(
            name=score_name,
            data_type="NUMERIC",
            limit=1,
            page=1,
        )
        score_value: Optional[float] = None
        if result.data:
            raw = result.data[0].value
            if raw is not None:
                score_value = float(raw)
    except Exception as exc:
        logger.warning("eval_check: langfuse error for %s: %s", action_item_id, exc)
        score_value = None
    return {"eval_score": score_value, "eval_score_at": None, "threshold": threshold, "per_trace_scores": [], "langfuse_host": langfuse_host}

class TriggerEvalResult(BaseModel):
    traces_sampled: int
    scores_submitted: int
    mean_score: float
    gate_passed: bool
    threshold: float = _DEFAULT_EVAL_THRESHOLD
    langfuse_scores_persisted: int = 0
    langfuse_submission_error: Optional[str] = None
    per_trace_scores: list[dict] = []
    langfuse_host: str = ""

@router.post("/{item_id}/trigger-eval", response_model=TriggerEvalResult)
async def trigger_eval(
    item_id: uuid.UUID,
    project_id: Optional[str] = None,
    pool: asyncpg.Pool = Depends(get_pool),
    langfuse: AsyncLangfuseAPI = Depends(get_langfuse),
) -> TriggerEvalResult:
    """POST /action-items/{id}/trigger-eval â€” run LLM-as-judge eval and submit scores to Langfuse.

    Fetches recent scoped traces for the item's project+feature, calls an LLM judge
    via the gateway for each sampled generation, then submits numeric scores to Langfuse
    named 'aep-eval-{item_id}'. Returns aggregate results.
    """
    from domains.eval_gate.rubrics import SYSTEM_PROMPT, get_rubric
    from domains.eval_gate.runner import (
        _parse_judge_response,
        _preview,
        _EVAL_INTERNAL_TAGS,
        _has_usable_text,
        _resolve_final_text_output,
        _to_json_str,
    )

    resolved = await _resolve_project_id(pool, project_id)
    row = await get_action_item_by_id(pool, item_id, resolved)
    if row is None:
        raise HTTPException(status_code=404, detail="Action item not found")

    if row.get("quality_risk", "none") == "none":
        raise HTTPException(status_code=400, detail="This action item has quality_risk=none; no eval required")

    scope_data = _parse_jsonb(row.get("scope", {}))
    feature = scope_data.get("feature", "")
    kind = row["kind"]
    project_id_val = row.get("project_id")

    # Resolve project key for Langfuse tag lookup (traces are tagged with the
    # project key, not the UUID).
    project_tag = str(project_id_val)
    try:
        async with pool.acquire() as conn:
            key_row = await conn.fetchrow("SELECT key FROM projects WHERE id = $1", project_id_val)
        if key_row and key_row["key"]:
            project_tag = key_row["key"]
    except Exception as exc:
        logger.warning("trigger_eval: could not resolve project key: %s", exc)

    now_ts = datetime.now(timezone.utc)
    from_ts = now_ts - timedelta(hours=168)  # 7 days

    # Step 1: Scope traces to this project+feature
    try:
        trace_result = await langfuse.trace.list(
            tags=[f"ae.project:{project_tag}", f"ae.feature:{feature}"],
            from_timestamp=from_ts,
            to_timestamp=now_ts,
            limit=50,
            page=1,
            fields="core",
        )
        scoped_trace_ids = {
            getattr(t, "id", None) for t in (trace_result.data or [])
            if getattr(t, "id", None) is not None
        }
    except Exception as exc:
        logger.warning("trigger_eval: trace.list error: %s", exc)
        scoped_trace_ids = set()

    # Step 2: Fetch scoped observations with io fields using server-side tag filter
    # (same approach as prompt_compress._fetch_system_prompt â€” no time range params,
    # which interfere with io field population in this Langfuse version).
    scoped_obs: list = []
    try:
        import json as _json
        tag_filter = _json.dumps([
            {"type": "arrayOptions", "column": "tags", "operator": "any of", "value": [f"ae.project:{project_tag}"]},
            {"type": "arrayOptions", "column": "tags", "operator": "any of", "value": [f"ae.feature:{feature}"]},
        ])
        obs_result = await langfuse.observations.get_many(
            type="GENERATION",
            fields="core,io",
            filter=tag_filter,
            limit=6,
        )
        scoped_obs = (obs_result.data or [])[:6]
    except Exception as exc:
        logger.warning("trigger_eval: observations.get_many error: %s", exc)

    payload_data = _parse_jsonb(row.get("payload", {}))

    # Step 2b: Build the list of judge samples. Prefer real production
    # generations; when none are available (low-traffic / demo / freshly
    # detected), fall back to evaluating the optimization PAYLOAD directly so the
    # eval gate still works instead of erroring. For prompt_compress we already
    # captured the original + compressed prompt at detection time, which is
    # exactly what the rubric needs.
    samples: list[dict] = []
    # For prompt_compress, only judge traces whose system prompt matches the one
    # we compressed — a feature can bundle several usecases with different system
    # prompts, and a mismatched task yields a spurious low score.
    pc_original_text = None
    if kind == "prompt_compress":
        _pv = payload_data.get("compressed_system_preview")
        if isinstance(_pv, dict):
            pc_original_text = _pv.get("original_text")
    for obs in scoped_obs:
        raw_input = getattr(obs, "input", None) or ""
        raw_output = getattr(obs, "output", None) or ""
        # Parse full messages list before stringify/truncate so prompt_compress
        # can swap the system message and replay against the original model.
        parsed_msgs_for_replay: list = []
        if isinstance(raw_input, list):
            parsed_msgs_for_replay = raw_input
        elif isinstance(raw_input, dict):
            parsed_msgs_for_replay = raw_input.get("messages") or []
        elif isinstance(raw_input, str):
            try:
                _tmp = json.loads(raw_input)
                if isinstance(_tmp, list):
                    parsed_msgs_for_replay = _tmp
                elif isinstance(_tmp, dict):
                    parsed_msgs_for_replay = _tmp.get("messages") or []
            except Exception:
                pass
        if kind == "prompt_compress" and pc_original_text and (
            _prompt_fingerprint(_system_text(parsed_msgs_for_replay)) != _prompt_fingerprint(pc_original_text)
        ):
            continue  # different system prompt — not comparable
        trace_id = getattr(obs, "trace_id", None)
        raw_output = await _resolve_final_text_output(langfuse, trace_id, raw_output)
        if not _has_usable_text(raw_output):
            continue  # trace never produced a completed answer — not a valid baseline
        if isinstance(raw_input, (dict, list)):
            raw_input = json.dumps(raw_input)
        samples.append({
            "trace_id": trace_id,
            "sample_input": str(raw_input)[:2000],
            "original_output": _to_json_str(raw_output)[:2000],
            "compressed_prompt": str(
                (payload_data.get("compressed_system_preview") or {}).get("compressed_text")
                if isinstance(payload_data.get("compressed_system_preview"), dict)
                else raw_input
            )[:2000],
            "raw_messages": parsed_msgs_for_replay,
        })

    used_preview_fallback = False
    if not samples:
        preview = payload_data.get("compressed_system_preview")
        if not isinstance(preview, dict):
            preview = payload_data.get("compressed_user_preview")
        if isinstance(preview, dict) and preview.get("compressed_text") and preview.get("original_text"):
            # prompt_compress preview-based eval: judge the compressed prompt
            # against the captured original prompt.
            used_preview_fallback = True
            samples.append({
                "trace_id": None,
                "sample_input": "",
                "original_output": str(preview.get("original_text"))[:2000],
                "compressed_prompt": str(preview.get("compressed_text"))[:2000],
                "raw_messages": [],
                "is_abstract_fallback": True,
            })

    if not samples:
        # No production traces and no judgeable payload preview. Return a clear,
        # non-error response so the UI shows guidance instead of a red error.
        return TriggerEvalResult(
            traces_sampled=0,
            scores_submitted=0,
            mean_score=0.0,
            gate_passed=False,
            threshold=_get_eval_threshold(),
        )

    # Step 3: Call LLM judge via gateway for each sample
    gateway_url = os.environ.get("LITELLM_URL", "http://gateway:4000")
    # Default judge model must exist on the gateway. The AEP gateway serves
    # Azure-backed tier aliases; default to tier-mid (gpt-5.6-terra) and ignore any
    # stale GEMINI_MODEL env (the Gemini key is retired). Override with
    # AEP_EVAL_JUDGE_MODEL if needed.
    judge_model = (
        os.environ.get("AEP_EVAL_JUDGE_MODEL")
        or "tier-mid"
    )
    gateway_key = os.environ.get("LITELLM_MASTER_KEY", "")
    rubric_template = get_rubric(kind)

    scores: list[float] = []
    trace_scores: list[dict] = []
    score_name = f"aep-eval-{item_id}"
    langfuse_persisted = 0
    langfuse_error: str | None = None

    import json as _json

    candidate_model_name = payload_data.get("candidate_model", "")
    # If the recommended candidate model isn't served by the gateway (e.g. a
    # retired preview model), fall back to the routing_update target tier alias so
    # the judge compares a REAL candidate output. An empty/dead candidate produces
    # noisy scores that flap around the threshold, which makes the eval gate
    # appear/disappear between runs. tier aliases always resolve on the gateway.
    routing_to = (payload_data.get("routing_update") or {}).get("to", "")
    if not candidate_model_name or "gemini" in candidate_model_name.lower():
        candidate_model_name = routing_to or "tier-mid"
    # Strip any provider prefix (e.g. "azure/gpt-5.6-luna") so OPA's model
    # allowlist accepts the public alias instead of 403-ing the replay call.
    candidate_model_name = _public_model_name(candidate_model_name) or candidate_model_name

    async with httpx.AsyncClient(
        base_url=gateway_url,
        timeout=30.0,
        verify=_GATEWAY_SSL_VERIFY,
        headers={"Authorization": f"Bearer {gateway_key}"} if gateway_key else {},
    ) as gw:
        for sample in samples:
            candidate_output = ""
            new_output = ""

            if kind == "model_downgrade" and candidate_model_name and sample["sample_input"]:
                # Replay the original messages against the candidate model so the
                # judge can compare two real outputs.
                try:
                    raw_si = sample["sample_input"]
                    try:
                        parsed_messages = _json.loads(raw_si)
                        if isinstance(parsed_messages, dict) and "messages" in parsed_messages:
                            parsed_messages = parsed_messages["messages"]
                        if not isinstance(parsed_messages, list):
                            parsed_messages = [{"role": "user", "content": raw_si[:3000]}]
                    except Exception:
                        parsed_messages = [{"role": "user", "content": raw_si[:3000]}]

                    cand_resp = await gw.post(
                        "/chat/completions",
                        json={"model": candidate_model_name, "messages": parsed_messages, "max_tokens": 1000, "cache": {"no-cache": True}, "metadata": {"tags": _EVAL_INTERNAL_TAGS}},
                        timeout=15.0,
                    )
                    cand_resp.raise_for_status()
                    candidate_output = cand_resp.json()["choices"][0]["message"]["content"] or ""
                except Exception as exc:
                    logger.warning("trigger_eval: candidate model call failed (model=%s): %s", candidate_model_name, exc)

                # Skip rather than scoring ~0 â€” infra timeouts shouldn't crater the
                # mean and fail the gate for non-quality reasons.
                if not candidate_output:
                    continue

            elif kind == "prompt_compress" and not sample.get("is_abstract_fallback"):
                # Swap the compressed system prompt into the real message list and
                # run the same model. Compares two real outputs instead of asking the
                # judge to abstractly guess whether the compressed prompt "would work".
                compressed_text = (payload_data.get("compressed_system_preview") or {}).get("compressed_text")
                original_model = _public_model_name(payload_data.get("model_name")) or "tier-mid"
                raw_msgs = sample.get("raw_messages", [])
                has_system = any(isinstance(m, dict) and m.get("role") == "system" for m in raw_msgs)

                if compressed_text and has_system:
                    swapped_msgs = [
                        {"role": "system", "content": compressed_text} if isinstance(m, dict) and m.get("role") == "system" else m
                        for m in raw_msgs
                    ]
                    try:
                        comp_resp = await gw.post(
                            "/chat/completions",
                            json={"model": original_model, "messages": swapped_msgs, "max_tokens": 1000, "cache": {"no-cache": True}, "metadata": {"tags": _EVAL_INTERNAL_TAGS}},
                            timeout=15.0,
                        )
                        comp_resp.raise_for_status()
                        new_output = comp_resp.json()["choices"][0]["message"]["content"] or ""
                    except Exception as exc:
                        logger.warning("trigger_eval: compressed prompt model call failed (model=%s): %s", original_model, exc)

                if not new_output:
                    continue

            # Use the abstract fallback rubric when there were no real traces
            # (preview-only eval) and a model re-run was not possible.
            if kind == "prompt_compress" and sample.get("is_abstract_fallback"):
                active_rubric = get_rubric("prompt_compress_abstract")
            else:
                active_rubric = rubric_template

            user_content = active_rubric.format(
                feature=feature,
                kind=kind,
                sample_input=sample["sample_input"],
                original_output=sample["original_output"],
                compressed_prompt=sample.get("compressed_prompt", ""),
                candidate_model=candidate_model_name,
                candidate_output=candidate_output,
                new_output=new_output,
            )

            try:
                resp = await gw.post(
                    "/chat/completions",
                    json={
                        "model": judge_model,
                        "messages": [
                            {"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": user_content},
                        ],
                        "max_tokens": 500,
                        "cache": {"no-cache": True},
                        # Internal attribution tags so the OPA hook (required_tags)
                        # allows this call instead of 403-ing it.
                        "metadata": {"tags": _EVAL_INTERNAL_TAGS},
                    },
                )
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"]["content"]
                logger.info("trigger_eval: judge raw response: %s", content[:300])
                score_val, reasoning = _parse_judge_response(content)
                if score_val is None:
                    logger.warning("trigger_eval: could not parse judge score from: %s", content[:200])
                    continue
            except Exception as exc:
                logger.warning("trigger_eval: judge call failed: %s", exc)
                continue

            scores.append(score_val)
            # Enriched entry mirrors eval_runner: reasoning + the before/after
            # artifacts the judge compared, so the dashboard can render a per-testcase
            # report. Candidate side depends on kind: replayed candidate output
            # (downgrade), the recompressed-prompt output (compress with traffic), or
            # the compressed prompt text itself (abstract preview-only fallback).
            is_abstract = bool(sample.get("is_abstract_fallback"))
            if kind == "model_downgrade":
                candidate_side = candidate_output
                candidate_label = candidate_model_name
            elif is_abstract:
                candidate_side = sample.get("compressed_prompt", "")
                candidate_label = ""
            else:
                candidate_side = new_output
                candidate_label = ""
            trace_scores.append({
                "trace_id": str(sample["trace_id"]) if sample.get("trace_id") else None,
                "score": round(score_val, 4),
                "passed": score_val >= _get_eval_threshold(),
                "reasoning": _preview(reasoning),
                "input_preview": _preview(sample.get("sample_input"), 600),
                "original_output": _preview(sample.get("original_output")),
                "candidate_output": _preview(candidate_side),
                "candidate_label": candidate_label,
            })

            # Submit score to Langfuse via the SDK's create_score() (best-effort;
            # needs a trace_id). NOTE: ingestion.batch() on AsyncLangfuseAPI looked
            # like it worked (200, no errors) but the score never actually persisted
            # â€” verified by re-fetching the same trace's scores afterward. create_score()
            # is the documented v4 write path (CLAUDE.md) and is what ae-sdk's
            # post_trace_score uses for every "outcome" score, which does persist.
            trace_id = sample.get("trace_id")
            if trace_id:
                try:
                    sdk_client = _get_langfuse_sdk_client()
                    sdk_client.create_score(
                        trace_id=str(trace_id),
                        name=score_name,
                        value=score_val,
                        data_type="NUMERIC",
                        comment=f"aep-trigger-eval kind={kind}",
                    )
                    langfuse_persisted += 1
                except Exception as exc:
                    langfuse_error = str(exc)
                    logger.warning(
                        "trigger_eval: score ingestion failed for trace=%s: %s",
                        trace_id, exc, exc_info=True,
                    )

    if langfuse_persisted:
        # create_score() buffers in-process; this is a short-lived HTTP request,
        # not a long-running SDK process, so force delivery before returning
        # instead of relying on the background exporter's own schedule.
        try:
            _get_langfuse_sdk_client().flush()
        except Exception as exc:
            logger.warning("trigger_eval: langfuse flush failed: %s", exc)

    if not scores:
        raise HTTPException(status_code=502, detail="Quality judge was unreachable. Check the gateway and try again.")

    mean_score = sum(scores) / len(scores)
    threshold = _get_eval_threshold()
    gate_passed = mean_score >= threshold

    # Persist the fresh score regardless of pass/fail — a manual re-eval on an
    # already-resolved item (e.g. after a judge-logic fix) must overwrite the
    # stale _eval_trace_scores the dashboard reads, not just when it happens to
    # pass. B2: write score and freshness timestamp in ONE atomic UPDATE — never
    # split across two statements so a passing score can never exist without
    # its timestamp.
    now_utc = datetime.now(timezone.utc)
    if gate_passed:
        # Record in-memory too so the apply eval gate passes immediately (no
        # dependency on async Langfuse score ingestion, and works for
        # preview-based evals that have no trace to attach a Langfuse score to).
        _EVAL_RESULTS[str(item_id)] = (mean_score, now_utc)
    try:
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE action_items SET payload = COALESCE(payload, '{}'::jsonb) "
                "|| jsonb_build_object('_eval_score', $2::float, '_eval_score_at', $3::text, '_eval_trace_scores', $4::jsonb) "
                "WHERE id = $1",
                item_id, mean_score, now_utc.isoformat(), json.dumps(trace_scores),
            )
    except Exception as exc:
        logger.warning("trigger_eval: persist eval score failed for %s: %s", item_id, exc)

    # Promote pending_eval → open (pass) or dismissed (fail), and also re-judge
    # an already-open/dismissed item so a manual re-eval (e.g. after a judge-logic
    # fix) can correct a stale verdict instead of leaving it frozen. Excludes
    # applied/reverted — those are deliberate human actions a re-eval must never
    # silently override. Single conditional UPDATE (no read-then-write) so a
    # concurrent eval can't double-promote.
    try:
        new_status = "open" if gate_passed else "dismissed"
        resolved_at = datetime.now(timezone.utc) if new_status == "dismissed" else None
        async with pool.acquire() as conn:
            result = await conn.execute(
                "UPDATE action_items SET status=$1, resolved_at=$2 "
                "WHERE id=$3 AND status IN ('pending_eval', 'open', 'dismissed') AND status != $1",
                new_status, resolved_at, item_id,
            )
        if result != "UPDATE 0":
            logger.info("trigger_eval: transitioned → %s for item_id=%s", new_status, item_id)
    except Exception as exc:
        logger.warning("trigger_eval: status promotion failed for %s: %s", item_id, exc)
    logger.info(
        "trigger_eval: item_id=%s kind=%s preview_fallback=%s scored=%d mean=%.3f gate=%s",
        item_id, kind, used_preview_fallback, len(scores), mean_score, gate_passed,
    )

    return TriggerEvalResult(
        traces_sampled=len(samples),
        scores_submitted=len(scores),
        mean_score=round(mean_score, 4),
        gate_passed=gate_passed,
        threshold=threshold,
        langfuse_scores_persisted=langfuse_persisted,
        langfuse_submission_error=langfuse_error,
        per_trace_scores=trace_scores,
        langfuse_host=os.environ.get("LANGFUSE_HOST", ""),
    )

