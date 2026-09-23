"""Background eval runner — shared judge eval logic for scheduler and HTTP trigger.
 
run_eval_and_promote: runs LLM-as-judge eval for an action item and transitions
its status from 'pending_eval' to 'open' (pass) or 'dismissed' (fail).
 
Used by:
- scheduler.py: after inserting a pending_eval item, fires asyncio.create_task()
- routers/action_items.py: trigger_eval endpoint delegates sampling + scoring here
"""
from __future__ import annotations
 
import json
import logging
import os
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
 
import asyncpg
import httpx
from langfuse.api import AsyncLangfuseAPI
 
logger = logging.getLogger(__name__)


def _public_model_name(model: str | None) -> str:
    """Strip the LiteLLM provider prefix so replay calls pass the OPA model
    allowlist. Langfuse stores the resolved deployment name (e.g.
    "azure/gpt-5.6-luna") but OPA matches the public alias ("tier-low")
    exactly, so the prefixed form is denied with 403.
    """
    if not model:
        return ""
    return model.rsplit("/", 1)[-1]


def _system_text(msgs: list) -> str:
    """Return the system message content from a parsed message list, flattening
    list-form content (OpenAI content parts) into plain text.
    """
    for m in msgs or []:
        if isinstance(m, dict) and m.get("role") == "system":
            content = m.get("content")
            if isinstance(content, list):
                return " ".join(
                    (p.get("text", "") if isinstance(p, dict) else str(p)) for p in content
                )
            return content or ""
    return ""


def _prompt_fingerprint(s: str) -> str:
    """Whitespace-normalized prefix used to decide whether two traces share the
    same system prompt. Same feature can bundle different sub-tasks (usecases)
    with different system prompts; only traces matching the compressed prompt
    are comparable, so a different sub-task can't contaminate the eval score.
    """
    return " ".join((s or "").split())[:400]


def _has_usable_text(raw_output: Any) -> bool:
    """True if raw_output is a completed assistant text answer, not a bare
    tool-call turn (content: null, only tool_calls) or empty/error payload.
    Agents legitimately emit tool-call-only observations mid-loop; scoring the
    judge against one of those isn't a quality comparison — there is no answer
    to compare against.
    """
    obj = raw_output
    if isinstance(obj, str):
        try:
            obj = json.loads(obj)
        except Exception:
            return bool(obj.strip())
    if isinstance(obj, dict):
        content = obj.get("content")
        if isinstance(content, str) and content.strip():
            return True
        if isinstance(content, list) and any(
            (p.get("text") if isinstance(p, dict) else str(p or "")).strip() for p in content
        ):
            return True
        return False
    return bool(obj)


def _to_json_str(raw_output: Any) -> str:
    """Serialize a Langfuse observation's output field to a valid JSON string,
    for storage in _eval_trace_scores. Langfuse's SDK sometimes returns output
    as a dict/list (needs json.dumps to escape nested content) and sometimes as
    a plain str that is ITSELF already JSON-shaped text (e.g. an agent wrote
    '{"content":"' + raw_json_answer + '"}' via string concatenation instead of
    json.dumps, embedding raw unescaped braces/quotes). Blindly str()-ing that
    string passes the corruption straight through — round-trip via json.loads
    first so the final json.dumps re-escapes everything correctly.
    """
    if isinstance(raw_output, str):
        try:
            raw_output = json.loads(raw_output)
        except Exception:
            return raw_output  # genuinely plain text, not JSON — leave as-is
    if isinstance(raw_output, (dict, list)):
        return json.dumps(raw_output)
    return str(raw_output)


async def _resolve_final_text_output(
    langfuse: "AsyncLangfuseAPI", trace_id: Optional[str], fallback_output: Any
) -> Any:
    """When a sampled observation is tool-call-only, walk the same trace forward
    to find the eventual final assistant text response instead of discarding the
    sample outright — an agent's tool-call turn is a mid-loop step, not its
    answer, but the trace usually completes with a real one.
    """
    if _has_usable_text(fallback_output) or not trace_id:
        return fallback_output
    try:
        obs_result = await langfuse.observations.get_many(
            type="GENERATION", trace_id=trace_id, fields="core,io",
        )
        candidates = obs_result.data or []
    except Exception as exc:
        logger.warning("eval_runner: trace walk-forward failed for trace_id=%s: %s", trace_id, exc)
        return fallback_output
    for obs in sorted(candidates, key=lambda o: getattr(o, "start_time", None) or 0, reverse=True):
        out = getattr(obs, "output", None)
        if _has_usable_text(out):
            return out
    return fallback_output


_DEFAULT_EVAL_THRESHOLD = 0.7
# Candidate-model replay timeout — remote gateways with max_tokens=1000 routinely
# exceed 15s; timed-out samples are skipped, thinning the eval sample base.
_REPLAY_TIMEOUT = float(os.environ.get("AEP_EVAL_REPLAY_TIMEOUT_SECONDS", "45"))
 
try:
    import ssl as _ssl
    import truststore as _truststore
    _GATEWAY_SSL_VERIFY: object = _truststore.SSLContext(_ssl.PROTOCOL_TLS_CLIENT)
except Exception:
    _GATEWAY_SSL_VERIFY = True
 
 
@dataclass
class EvalResult:
    traces_sampled: int
    scores_submitted: int
    mean_score: float
    gate_passed: bool
 
 
def _get_eval_threshold() -> float:
    return float(os.environ.get("AEP_EVAL_THRESHOLD", str(_DEFAULT_EVAL_THRESHOLD)))
 
 
# Internal attribution tags for the eval's own gateway calls (candidate replay +
# LLM-as-judge). The gateway's OPA hook (hook 1) default-denies calls missing the
# required ae.team/ae.feature tags → 403; untagged eval calls silently 403 whenever
# OPA is healthy, leaving every item stuck in pending_eval. Mirrors the
# quality-router self-call workaround (route_quality_gate.py). Sent as metadata.tags.
# ae.project is "default" (not a real tenant project) so this internal spend is
# still visible in cost/optimization views under its own agent_name, rather than
# invisible.
_EVAL_INTERNAL_TAGS = [
    "ae.project:default",
    "ae.environment:internal",
    "ae.team:aep-platform",
    "ae.feature:eval-gate",
    "ae.usecase:eval-judge",
    "ae.agent_name:aep-eval-runner",
]


# Per-trace artifact text cap. The enriched _eval_trace_scores entries carry the
# replayed inputs/outputs so the dashboard can show a before/after comparison;
# cap each field so the action_items.payload JSONB stays small.
_TRACE_TEXT_CAP = 800


def _preview(text: Any, cap: int = _TRACE_TEXT_CAP) -> str:
    """Return a trimmed, single-string preview of an eval artifact for the UI."""
    if text is None:
        return ""
    s = text if isinstance(text, str) else str(text)
    return s.strip()[:cap]


def _parse_judge_response(content: str) -> tuple[float | None, str]:
    """Extract (score, reasoning) from an LLM judge response.

    Score is a 0.0–1.0 float (None if unparseable); reasoning is the judge's
    one-sentence explanation ('' if absent). Handles markdown fences and the
    partial/garbled JSON the token limit sometimes produces.
    """
    if not content:
        return None, ""
    import re as _re
    import json as _json

    cleaned = content.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("```", 2)[1] if "```" in cleaned[3:] else cleaned[3:]
        cleaned = cleaned.removeprefix("json").strip()

    start = cleaned.find("{")
    if start != -1:
        for end in range(len(cleaned), start, -1):
            chunk = cleaned[start:end]
            if not chunk.endswith("}"):
                continue
            try:
                parsed = _json.loads(chunk)
                if isinstance(parsed, dict) and "score" in parsed:
                    score = max(0.0, min(1.0, float(parsed["score"])))
                    r = parsed.get("reasoning")
                    return score, (r.strip() if isinstance(r, str) else "")
            except Exception:
                pass
            break

    score = None
    m = _re.search(r'"?score"?\s*[:=]\s*([0-9]*\.?[0-9]+)', cleaned, _re.IGNORECASE)
    if m:
        try:
            score = max(0.0, min(1.0, float(m.group(1))))
        except Exception:
            score = None
    # Tolerate an unterminated reasoning value: the token limit often truncates
    # the JSON mid-string, so capture to end and strip any trailing quote/brace.
    rm = _re.search(r'"?reasoning"?\s*[:=]\s*"?(.+?)"?\s*}?\s*$', cleaned, _re.IGNORECASE | _re.DOTALL)
    reasoning = rm.group(1).strip() if rm else ""
    return score, reasoning


def _parse_judge_score(content: str) -> float | None:
    """Extract a 0.0–1.0 score from an LLM judge response."""
    if not content:
        return None
    import re as _re
    import json as _json
 
    cleaned = content.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("```", 2)[1] if "```" in cleaned[3:] else cleaned[3:]
        cleaned = cleaned.removeprefix("json").strip()
 
    start = cleaned.find("{")
    if start != -1:
        for end in range(len(cleaned), start, -1):
            chunk = cleaned[start:end]
            if not chunk.endswith("}"):
                continue
            try:
                parsed = _json.loads(chunk)
                if isinstance(parsed, dict) and "score" in parsed:
                    return max(0.0, min(1.0, float(parsed["score"])))
            except Exception:
                pass
            break
 
    m = _re.search(r'"?score"?\s*[:=]\s*([0-9]*\.?[0-9]+)', cleaned, _re.IGNORECASE)
    if m:
        try:
            return max(0.0, min(1.0, float(m.group(1))))
        except Exception:
            return None
    return None
 
 
def _parse_jsonb(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (json.JSONDecodeError, ValueError):
            return {}
    return value or {}
 
 
async def run_eval_and_promote(
    item_id: uuid.UUID,
    pool: asyncpg.Pool,
    langfuse: AsyncLangfuseAPI,
    gateway_url: Optional[str] = None,
    judge_model: Optional[str] = None,
) -> EvalResult:
    """Run LLM-as-judge eval for item_id and promote pending_eval → open/dismissed.
 
    Fetches traces/observations for the item's project+feature, calls the judge,
    and updates the action item status based on the mean score.
 
    Returns EvalResult with summary (scores_submitted=0 means eval couldn't run).
    This function never raises — all errors are logged and result in gate_failed.
    """
    from domains.eval_gate.rubrics import SYSTEM_PROMPT, get_rubric
 
    if gateway_url is None:
        gateway_url = os.environ.get("LITELLM_URL", "http://gateway:4000")
    if judge_model is None:
        judge_model = os.environ.get("AEP_EVAL_JUDGE_MODEL") or "tier-mid"
 
    gateway_key = os.environ.get("LITELLM_MASTER_KEY", "")
    threshold = _get_eval_threshold()
 
    # Load action item
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT id, project_id, kind, scope, payload, quality_risk, status "
                "FROM action_items WHERE id=$1",
                item_id,
            )
    except Exception as exc:
        logger.warning("eval_runner: DB read failed for item_id=%s: %s", item_id, exc)
        return EvalResult(0, 0, 0.0, False)
 
    if row is None:
        logger.warning("eval_runner: item_id=%s not found", item_id)
        return EvalResult(0, 0, 0.0, False)
 
    if row["status"] not in ("pending_eval", "open"):
        logger.info("eval_runner: item_id=%s already in status=%s — skipping", item_id, row["status"])
        return EvalResult(0, 0, 0.0, False)
 
    scope_data = _parse_jsonb(row.get("scope", {}))
    feature = scope_data.get("feature", "")
    kind = row["kind"]
    project_id_val = row.get("project_id")
    payload_data = _parse_jsonb(row.get("payload", {}))
 
    # Resolve project key for Langfuse tag scoping
    project_tag = str(project_id_val)
    try:
        async with pool.acquire() as conn:
            key_row = await conn.fetchrow("SELECT key FROM projects WHERE id=$1", project_id_val)
        if key_row and key_row["key"]:
            project_tag = key_row["key"]
    except Exception as exc:
        logger.warning("eval_runner: could not resolve project key: %s", exc)
    logger.info(
        "eval_runner: DEBUG item_id=%s kind=%s feature=%s project_id_val=%s project_tag=%s",
        item_id, kind, feature, project_id_val, project_tag,
    )

    now_ts = datetime.now(timezone.utc)
    from_ts = now_ts - timedelta(hours=168)

    samples: list[dict] = []
    preview = payload_data.get("compressed_system_preview")
 
    if kind == "prompt_compress":
        compressed_text = preview.get("compressed_text") if isinstance(preview, dict) else None
        original_text = preview.get("original_text") if isinstance(preview, dict) else None
        if not (compressed_text and original_text):
            # Can't evaluate without the preview — keep pending_eval so the sweep
            # (or a manual trigger-eval) can retry; do NOT dismiss on missing data.
            logger.warning(
                "eval_runner: prompt_compress item_id=%s has no compressed_system_preview — leaving pending_eval",
                item_id,
            )
            return EvalResult(0, 0, 0.0, False)

        # Prefer real production traces: swap the compressed system prompt into the
        # real captured message list and replay against the original model, so the
        # judge compares two REAL outputs instead of guessing from prompt text alone
        # (mirrors trigger_eval's replay logic — never comparing a raw trace input
        # against itself, which would always pass).
        scoped_obs: list = []
        try:
            tag_filter = json.dumps([
                {"type": "arrayOptions", "column": "tags", "operator": "any of", "value": [f"ae.project:{project_tag}"]},
                {"type": "arrayOptions", "column": "tags", "operator": "any of", "value": [f"ae.feature:{feature}"]},
            ])
            obs_result = await langfuse.observations.get_many(
                type="GENERATION",
                from_start_time=from_ts,
                to_start_time=now_ts,
                fields="core,io",
                filter=tag_filter,
                limit=6,
            )
            scoped_obs = (obs_result.data or [])[:6]
        except Exception as exc:
            logger.warning("eval_runner: observations.get_many error: %s", exc)

        for obs in scoped_obs:
            raw_input = getattr(obs, "input", None) or ""
            raw_output = getattr(obs, "output", None) or ""
            parsed_msgs: list = []
            if isinstance(raw_input, list):
                parsed_msgs = raw_input
            elif isinstance(raw_input, dict):
                parsed_msgs = raw_input.get("messages") or []
            if not any(isinstance(m, dict) and m.get("role") == "system" for m in parsed_msgs):
                continue  # nothing to swap in this trace
            # Same-system-prompt gate: only compare traces whose system prompt
            # matches the one we compressed. A single feature can bundle several
            # usecases with different system prompts; judging a mismatched task
            # produces a spurious low score that fails an otherwise-good gate.
            if original_text and _prompt_fingerprint(_system_text(parsed_msgs)) != _prompt_fingerprint(original_text):
                continue
            raw_input_str = json.dumps(raw_input) if isinstance(raw_input, (dict, list)) else str(raw_input)
            trace_id = getattr(obs, "trace_id", None)
            raw_output = await _resolve_final_text_output(langfuse, trace_id, raw_output)
            if not _has_usable_text(raw_output):
                continue  # trace never produced a completed answer — not a valid baseline
            samples.append({
                "trace_id": trace_id,
                "sample_input": raw_input_str[:24000],
                "original_output": _to_json_str(raw_output)[:8000],
                "compressed_prompt": compressed_text,
                "raw_messages": parsed_msgs,
            })

        if not samples:
            # No real traffic yet (or none with a system message to swap) — do NOT
            # fall back to an abstract text-vs-text comparison; that never verifies
            # real model behavior. Leave pending_eval so the sweep retries once
            # production traffic with a system message is available.
            logger.warning(
                "eval_runner: prompt_compress item_id=%s has no scoped trace with a "
                "system message to replay — leaving pending_eval for retry",
                item_id,
            )
            return EvalResult(0, 0, 0.0, False)
    else:
        # Fetch recent observations via server-side tag filter
        scoped_obs: list = []
        try:
            tag_filter = json.dumps([
                {"type": "arrayOptions", "column": "tags", "operator": "any of", "value": [f"ae.project:{project_tag}"]},
                {"type": "arrayOptions", "column": "tags", "operator": "any of", "value": [f"ae.feature:{feature}"]},
            ])
            obs_result = await langfuse.observations.get_many(
                type="GENERATION",
                from_start_time=from_ts,
                to_start_time=now_ts,
                fields="core,io",
                filter=tag_filter,
                limit=6,
            )
            scoped_obs = (obs_result.data or [])[:6]
        except Exception as exc:
            logger.warning("eval_runner: observations.get_many error: %s", exc)
        logger.info(
            "eval_runner: DEBUG item_id=%s tag_filter=%s from_ts=%s scoped_obs=%d",
            item_id, tag_filter, from_ts, len(scoped_obs),
        )

        for obs in scoped_obs:
            raw_input = getattr(obs, "input", None) or ""
            raw_output = getattr(obs, "output", None) or ""
            trace_id = getattr(obs, "trace_id", None)
            raw_output = await _resolve_final_text_output(langfuse, trace_id, raw_output)
            if not _has_usable_text(raw_output):
                continue  # trace never produced a completed answer — not a valid baseline
            if isinstance(raw_input, (dict, list)):
                raw_input = json.dumps(raw_input)
            samples.append({
                # Keep the full input so replay reconstructs the real message list
                # (system + user). Truncating here corrupts the JSON, forcing the
                # candidate to run WITHOUT its system prompt → artificially low scores.
                # The judge prompt truncates its own view separately for token cost.
                "trace_id": trace_id,
                "sample_input": str(raw_input)[:24000],
                "original_output": _to_json_str(raw_output)[:8000],
                "compressed_prompt": "",
            })
 
    if not samples:
        # Infra/data gap (Langfuse indexing lag, no traffic yet) — keep pending_eval
        # for retry rather than permanently dismissing a potentially valid item.
        logger.warning("eval_runner: no samples for item_id=%s — leaving pending_eval for retry", item_id)
        return EvalResult(0, 0, 0.0, False)
 
    rubric_template = get_rubric(kind)
    score_name = f"aep-eval-{item_id}"
    routing_to = (payload_data.get("routing_update") or {}).get("to", "")

    # Candidate tiers to evaluate. For model_downgrade the rule emits an ordered
    # cheapest→most-expensive list; the gate replays each and keeps the CHEAPEST
    # tier that clears the quality bar. Other kinds have a single candidate
    # (the compressed prompt) and run one pass with tier=None.
    if kind == "model_downgrade":
        candidate_tiers: list[Optional[str]] = [
            t for t in (payload_data.get("candidate_tiers") or [])
            if isinstance(t, str) and t.startswith("tier-")
        ]
        if not candidate_tiers:
            candidate_tiers = [routing_to or "tier-mid"]
    else:
        candidate_tiers = [None]

    async def _replay(gw: httpx.AsyncClient, tier: str, raw_si: str) -> str:
        """Replay a sample's real input against a candidate tier; '' on failure."""
        try:
            try:
                parsed_messages = json.loads(raw_si)
                if isinstance(parsed_messages, dict) and "messages" in parsed_messages:
                    parsed_messages = parsed_messages["messages"]
                if not isinstance(parsed_messages, list):
                    parsed_messages = [{"role": "user", "content": raw_si[:3000]}]
            except Exception:
                parsed_messages = [{"role": "user", "content": raw_si[:3000]}]

            cand_resp = await gw.post(
                "/chat/completions",
                json={"model": tier, "messages": parsed_messages,
                      # no "temperature" -- gpt-5.6-* Azure deployments reject non-default temperature.
                      "max_tokens": 1000,
                      "cache": {"no-cache": True},
                      "metadata": {"tags": _EVAL_INTERNAL_TAGS}},
                timeout=_REPLAY_TIMEOUT,
            )
            cand_resp.raise_for_status()
            return cand_resp.json()["choices"][0]["message"]["content"] or ""
        except Exception as exc:
            # repr(): httpx timeout exceptions str() to "" — hide nothing
            logger.warning("eval_runner: candidate model call failed (model=%s): %r", tier, exc)
            return ""

    async def _replay_compressed_prompt(gw: httpx.AsyncClient, raw_msgs: list, compressed_text: str) -> str:
        """Swap the compressed system prompt into a real captured message list and
        replay against the same model that produced the original output; '' on
        failure or when there's no system message to swap."""
        try:
            if not compressed_text:
                return ""
            has_system = any(isinstance(m, dict) and m.get("role") == "system" for m in raw_msgs)
            if not has_system:
                return ""
            swapped_msgs = [
                {"role": "system", "content": compressed_text} if isinstance(m, dict) and m.get("role") == "system" else m
                for m in raw_msgs
            ]
            original_model = _public_model_name(payload_data.get("model_name")) or "tier-mid"
            resp = await gw.post(
                "/chat/completions",
                json={"model": original_model, "messages": swapped_msgs,
                      # no "temperature" -- gpt-5.6-* Azure deployments reject non-default temperature.
                      "max_tokens": 1000,
                      "cache": {"no-cache": True},
                      "metadata": {"tags": _EVAL_INTERNAL_TAGS}},
                timeout=_REPLAY_TIMEOUT,
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"] or ""
        except Exception as exc:
            logger.warning("eval_runner: compressed prompt replay failed: %r", exc)
            return ""

    async def _judge(gw: httpx.AsyncClient, sample: dict, replayed_output: str, candidate_label: str) -> tuple[Optional[float], str]:
        """Run the judge for one sample; (score, reasoning). score None on transport/parse failure.

        replayed_output is whatever the caller replayed for this sample — routed
        into the rubric's {candidate_output} placeholder for model_downgrade or
        {new_output} for prompt_compress (real-trace replay).
        """
        user_content = rubric_template.format(
            feature=feature,
            kind=kind,
            sample_input=sample["sample_input"][:8000],
            original_output=sample["original_output"][:8000],
            compressed_prompt=sample.get("compressed_prompt", ""),
            candidate_model=candidate_label,
            candidate_output=replayed_output if kind == "model_downgrade" else "",
            new_output=replayed_output if kind == "prompt_compress" else "",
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
                    # no "temperature" -- gpt-5.6-* Azure deployments reject non-default temperature.
                    "max_tokens": 500,
                    "cache": {"no-cache": True},
                    "metadata": {"tags": _EVAL_INTERNAL_TAGS},
                },
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            sv, reasoning = _parse_judge_response(content)
            if sv is None:
                logger.warning("eval_runner: could not parse judge score from: %s", content[:200])
            return sv, reasoning
        except Exception as exc:
            logger.warning("eval_runner: judge call failed: %s", exc)
            return None, ""

    passed = False
    produced_any = False
    winner_tier: Optional[str] = None
    winner_scores: list[float] = []
    winner_trace: list[dict] = []
    best_mean = 0.0

    try:
        async with httpx.AsyncClient(
            base_url=gateway_url,
            timeout=30.0,
            verify=_GATEWAY_SSL_VERIFY,
            headers={"Authorization": f"Bearer {gateway_key}"} if gateway_key else {},
        ) as gw:
            for tier in candidate_tiers:  # cheapest first for model_downgrade
                t_scores: list[float] = []
                t_trace: list[dict] = []
                for sample in samples:
                    replayed_output = ""
                    if kind == "model_downgrade":
                        if not sample["sample_input"]:
                            continue
                        replayed_output = await _replay(gw, tier, sample["sample_input"])
                        if not replayed_output:
                            continue
                    elif kind == "prompt_compress":
                        replayed_output = await _replay_compressed_prompt(
                            gw, sample.get("raw_messages", []), sample.get("compressed_prompt", "")
                        )
                        if not replayed_output:
                            continue
                    sv, reasoning = await _judge(gw, sample, replayed_output, tier or "")
                    if sv is None:
                        continue
                    t_scores.append(sv)
                    tid = sample.get("trace_id")
                    # Enriched entry: the dashboard "View evaluation details" report
                    # reads reasoning + the before/after artifacts the judge compared.
                    t_trace.append({
                        "trace_id": str(tid) if tid else None,
                        "score": round(sv, 4),
                        "passed": sv >= threshold,
                        "reasoning": _preview(reasoning),
                        "input_preview": _preview(sample.get("sample_input"), 600),
                        "original_output": _preview(sample.get("original_output")),
                        "candidate_output": _preview(replayed_output),
                        "candidate_label": tier or "",
                    })

                if not t_scores:
                    if kind == "model_downgrade":
                        logger.info(
                            "eval_runner: item_id=%s tier=%s produced no judgeable samples — trying next",
                            item_id, tier,
                        )
                    continue

                produced_any = True
                t_mean = sum(t_scores) / len(t_scores)
                if kind == "model_downgrade":
                    logger.info(
                        "eval_runner: item_id=%s tier=%s scored=%d mean=%.3f (threshold=%.2f)",
                        item_id, tier, len(t_scores), t_mean, threshold,
                    )
                if t_mean > best_mean:
                    best_mean = t_mean
                if t_mean >= threshold:
                    passed = True
                    winner_tier = tier
                    winner_scores = t_scores
                    winner_trace = t_trace
                    break  # cheapest passing tier wins — stop climbing
    except Exception as exc:
        logger.warning("eval_runner: gateway error for item_id=%s: %s", item_id, exc)

    if not produced_any:
        # Judge/candidate unreachable or unparseable — an infra failure, not a
        # quality verdict. Keep pending_eval so the sweep can retry instead of
        # permanently dismissing a potentially valid optimization.
        logger.warning("eval_runner: no scores produced for item_id=%s — leaving pending_eval for retry", item_id)
        return EvalResult(len(samples), 0, 0.0, False)

    if not passed:
        await _set_status(pool, item_id, "dismissed", None, trace_scores=None)
        logger.info(
            "eval_runner: item_id=%s kind=%s — no candidate cleared gate (best_mean=%.3f, threshold=%.2f) → dismissed",
            item_id, kind, best_mean, threshold,
        )
        return EvalResult(len(samples), 0, round(best_mean, 4), False)

    mean_score = sum(winner_scores) / len(winner_scores)

    # model_downgrade: rewrite the routing target + recompute savings for the
    # cheapest tier that actually cleared the gate (may differ from the rule's
    # best-case cheapest tier displayed on the item).
    if kind == "model_downgrade" and winner_tier:
        await _finalize_downgrade_winner(pool, item_id, winner_tier, payload_data)

    # Submit Langfuse scores for the winning tier's traces only. Uses the sync SDK
    # create_score() — the documented v4 write path; ingestion.batch() on
    # AsyncLangfuseAPI returns 200 but the score never persists.
    submitted = False
    for ts in winner_trace:
        tid = ts.get("trace_id")
        if not tid:
            continue
        try:
            from domains._shared import _get_langfuse_sdk_client
            _get_langfuse_sdk_client().create_score(
                trace_id=tid,
                name=score_name,
                value=ts["score"],
                data_type="NUMERIC",
                comment=f"aep-background-eval kind={kind}",
            )
            submitted = True
        except Exception as exc:
            logger.warning("eval_runner: score.create failed: %s", exc)
    if submitted:
        try:
            from domains._shared import _get_langfuse_sdk_client
            _get_langfuse_sdk_client().flush()
        except Exception as exc:
            logger.warning("eval_runner: langfuse flush failed: %s", exc)

    await _set_status(pool, item_id, "open", mean_score, trace_scores=winner_trace)
    logger.info(
        "eval_runner: item_id=%s kind=%s winner=%s scored=%d mean=%.3f gate=pass → status=open",
        item_id, kind, winner_tier, len(winner_scores), mean_score,
    )
    return EvalResult(len(samples), len(winner_scores), round(mean_score, 4), True)
 
 
async def _finalize_downgrade_winner(
    pool: asyncpg.Pool,
    item_id: uuid.UUID,
    winner_tier: str,
    payload_data: dict,
) -> None:
    """Rewrite a model_downgrade item's target + savings to the tier that passed.

    The rule advertises the cheapest tier (best-case savings); the gate may end
    up selecting a more expensive tier that actually preserved quality. Recompute
    est_savings for the winning tier and update routing_update.to / candidate_*.
    """
    from rules._langfuse_util import savings_band
    from rules._model_registry import get_registry
    from rules._pricing import pricing_for

    registry = await get_registry()
    winning_model = registry.model_for_tier(winner_tier)
    current_model = payload_data.get("current_model") or "gpt-5.6-sol"
    mean_in = float(payload_data.get("mean_input_tokens") or 0)
    mean_out = float(payload_data.get("mean_output_tokens") or 0)
    cpd = float(payload_data.get("calls_per_day") or 0)

    cur_p = pricing_for(current_model, (0.0000035, 0.0000105))
    cand_p = pricing_for(winner_tier, (0.0000005, 0.0000015))
    per_call = max(
        0.0,
        (mean_in * cur_p[0] + mean_out * cur_p[1]) - (mean_in * cand_p[0] + mean_out * cand_p[1]),
    )
    est = round(per_call * cpd * 365, 2)
    band = savings_band(est)
    basis = (
        f"(current {current_model} vs {winning_model}) per-call cost delta "
        f"× {round(cpd, 1)} calls/day × 365"
    )
    try:
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE action_items SET est_savings_usd_yr=$2, "
                "payload = COALESCE(payload, '{}'::jsonb) || jsonb_build_object("
                "  'candidate_tier', $3::text, 'candidate_model', $4::text, "
                "  'routing_update', COALESCE(payload->'routing_update', '{}'::jsonb) "
                "                    || jsonb_build_object('to', $3::text), "
                "  'savings_band', $5::jsonb, 'savings_basis', $6::text) "
                "WHERE id=$1",
                item_id, band["mid"], winner_tier, winning_model, json.dumps(band), basis,
            )
    except Exception as exc:
        logger.warning("eval_runner: could not finalize winner savings for item_id=%s: %s", item_id, exc)


async def _set_status(
    pool: asyncpg.Pool,
    item_id: uuid.UUID,
    status: str,
    eval_score: Optional[float] = None,
    trace_scores: Optional[list[dict]] = None,
) -> None:
    """Update action item status and optionally persist eval score in payload.
 
    Status, score and freshness timestamp are written in ONE atomic UPDATE —
    never split across statements so a reader can never observe an 'open' item
    whose passing score/timestamp haven't landed yet (and the freshness gate in
    check_eval_gate requires _eval_score_at).
    """
    try:
        async with pool.acquire() as conn:
            now_utc = datetime.now(timezone.utc)
            resolved_at = now_utc if status == "dismissed" else None
            if eval_score is not None:
                await conn.execute(
                    "UPDATE action_items SET status=$1, resolved_at=$2, "
                    "payload = COALESCE(payload, '{}'::jsonb) "
                    "|| jsonb_build_object('_eval_score', $4::float, '_eval_score_at', $5::text, "
                    "                      '_eval_trace_scores', $6::jsonb) "
                    "WHERE id=$3",
                    status, resolved_at, item_id, eval_score, now_utc.isoformat(),
                    json.dumps(trace_scores or []),
                )
            else:
                await conn.execute(
                    "UPDATE action_items SET status=$1, resolved_at=$2 WHERE id=$3",
                    status, resolved_at, item_id,
                )
    except Exception as exc:
        logger.warning("eval_runner: _set_status failed for item_id=%s status=%s: %s", item_id, status, exc)