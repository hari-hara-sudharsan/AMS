"""Rule: verbose_output_detection — structured-data responses wrapped in unnecessary prose.

Trigger: mean non-JSON preamble/postamble token share > VERBOSE_PREAMBLE_THRESHOLD
         (default 0.2) across scoped observations whose output contains a JSON payload.
Data source: Langfuse observations output text for (project, feature).
quality_risk: none (ADR-0017: no real eval_runner replay path for this kind — see
             knowledge/decisions/ADR-0017. Ships unverified until real replay logic
             is built.)
payload: {"routing_update": {"recommend": "structured_output_mode"}, "feature": feature}

Applies uniformly to user-facing and agent-to-agent calls — the detection operates on
any observation's output text regardless of who consumes it, so no special-casing is
needed to cover agent-to-agent structured-output opportunities.

This heuristic has no ground-truth field to check against (no provider/Langfuse
"verbosity" flag exists) — it is a text-pattern estimate, scoped to extraction/
classification-shaped usecases where a JSON payload is present, specifically to avoid
misfiring on responses that are legitimately prose.
"""
from __future__ import annotations

import json
import logging
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from langfuse.api import AsyncLangfuseAPI

from models.domain import ActionItemCandidate, compute_scope_hash
from rules._langfuse_util import savings_band
from rules._model_registry import get_registry

logger = logging.getLogger(__name__)

_DEFAULT_MIN_OBS = 30
_DEFAULT_PREAMBLE_SHARE_THRESHOLD = 0.2
_PAGE_SIZE = 100
_MAX_OBS_PAGES = 10
_EVIDENCE_SAMPLE_LIMIT = 3
_JSON_OBJECT_RE = re.compile(r"\{.*\}", re.DOTALL)
_JSON_ARRAY_RE = re.compile(r"\[.*\]", re.DOTALL)


def _unwrap_output_dict(output: dict) -> Optional[str]:
    # Langfuse/LiteLLM chat-completion outputs are wrapped as
    # {"content": "...", "role": "assistant", ...}. json.dumps-ing the
    # whole wrapper makes the outer dict's braces span virtually the
    # entire text, which defeats preamble detection. Unwrap to the
    # actual message text whenever present.
    content = output.get("content")
    if isinstance(content, str):
        return content
    choices = output.get("choices")
    if isinstance(choices, list) and choices:
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        if isinstance(message, dict) and isinstance(message.get("content"), str):
            return message["content"]
    return None


def _extract_output_text(obs) -> Optional[str]:
    output = getattr(obs, "output", None)
    if output is None:
        return None
    if isinstance(output, str):
        # Langfuse commonly stores the wrapper itself JSON-encoded as a string
        # (e.g. '{"content": "...", "role": "assistant", ...}') rather than as
        # a dict. Try to unwrap it the same way before falling back to the raw
        # string — otherwise the wrapper's own braces get mistaken for the
        # payload and preamble detection always reads ~0.
        try:
            parsed = json.loads(output)
        except (TypeError, ValueError):
            return output
        if isinstance(parsed, dict):
            unwrapped = _unwrap_output_dict(parsed)
            if unwrapped is not None:
                return unwrapped
        return output
    if isinstance(output, dict):
        unwrapped = _unwrap_output_dict(output)
        if unwrapped is not None:
            return unwrapped
    try:
        return json.dumps(output)
    except (TypeError, ValueError):
        return str(output)


def _preamble_share(text: str) -> Optional[float]:
    """Fraction of `text` (by character count) that falls outside the largest
    JSON object/array span found in it. None when no JSON payload is present.
    """
    match = _JSON_OBJECT_RE.search(text) or _JSON_ARRAY_RE.search(text)
    if not match:
        return None
    payload_len = match.end() - match.start()
    total_len = len(text)
    if total_len == 0:
        return None
    wrapper_len = total_len - payload_len
    return max(0.0, wrapper_len / total_len)


async def evaluate_verbose_output_detection(
    project_id: uuid.UUID,
    feature: str,
    window_hours: int,
    langfuse: AsyncLangfuseAPI,
    preamble_share_threshold: Optional[float] = None,
) -> list[ActionItemCandidate]:
    """Evaluate verbose_output_detection rule for a specific (project, feature).

    Returns [] on any error, insufficient data, or no JSON-shaped responses found.
    """
    threshold = preamble_share_threshold if preamble_share_threshold is not None else float(
        os.environ.get("VERBOSE_PREAMBLE_THRESHOLD", str(_DEFAULT_PREAMBLE_SHARE_THRESHOLD))
    )
    min_obs = int(os.environ.get("VERBOSE_OUTPUT_MIN_OBS", str(_DEFAULT_MIN_OBS)))
    registry = await get_registry()

    now = datetime.now(timezone.utc)
    from_ts = now - timedelta(hours=window_hours)

    tag_filter = json.dumps([
        {"type": "arrayOptions", "column": "tags", "operator": "any of", "value": [f"ae.project:{project_id}"]},
        {"type": "arrayOptions", "column": "tags", "operator": "any of", "value": [f"ae.feature:{feature}"]},
    ])
    scoped_obs = []
    cursor: str | None = None
    for _ in range(_MAX_OBS_PAGES):
        try:
            obs_result = await langfuse.observations.get_many(
                type="GENERATION",
                from_start_time=from_ts,
                to_start_time=now,
                fields="core,usage,io,model",
                filter=tag_filter,
                limit=_PAGE_SIZE,
                cursor=cursor,
            )
            batch = obs_result.data or []
            scoped_obs.extend(batch)
            cursor = getattr(obs_result.meta, "cursor", None)
            if not cursor or len(batch) < _PAGE_SIZE:
                break
        except Exception as exc:
            logger.warning("verbose_output_detection: observations.get_many error: %s", exc)
            break

    logger.info(
        "verbose_output_detection: DEBUG project=%s feature=%s scoped_obs=%d min_obs=%d",
        project_id, feature, len(scoped_obs), min_obs,
    )
    if len(scoped_obs) < min_obs:
        return []

    json_shaped_shares: list[float] = []
    output_token_counts: list[int] = []
    evidence_samples: list[dict] = []
    for o in scoped_obs:
        text = _extract_output_text(o)
        if not text:
            continue
        share = _preamble_share(text)
        if share is None:
            continue
        json_shaped_shares.append(share)
        usage = getattr(o, "usage_details", None) or {}
        output_tokens = usage.get("output") or 0
        output_token_counts.append(output_tokens)
        match = _JSON_OBJECT_RE.search(text) or _JSON_ARRAY_RE.search(text)
        if match:
            evidence_samples.append({"trace_id": str(getattr(o, "trace_id", "") or ""), "observation_id": str(getattr(o, "id", "") or ""), "output": text, "preamble": text[:match.start()], "json_payload": text[match.start():match.end()], "postamble": text[match.end():], "output_tokens": int(output_tokens), "preamble_share": round(share, 3)})

    logger.info(
        "verbose_output_detection: DEBUG project=%s feature=%s json_shaped_count=%d shares_sample=%s",
        project_id, feature, len(json_shaped_shares), json_shaped_shares[:5],
    )
    # Require enough JSON-shaped responses to trust this is a JSON/extraction usecase,
    # not a handful of coincidental matches.
    if len(json_shaped_shares) < min_obs:
        return []

    mean_preamble_share = sum(json_shaped_shares) / len(json_shaped_shares)
    logger.info(
        "verbose_output_detection: DEBUG project=%s feature=%s mean_preamble_share=%.3f threshold=%.3f",
        project_id, feature, mean_preamble_share, threshold,
    )
    if mean_preamble_share <= threshold:
        return []

    from collections import Counter as _Counter
    model_names = [
        getattr(o, "provided_model_name", None) or getattr(o, "model", None)
        for o in scoped_obs
    ]
    model_names = [m for m in model_names if m]
    detected_model: str | None = _Counter(model_names).most_common(1)[0][0] if model_names else None

    output_pricing = registry.pricing_for(detected_model, (0.0000035, 0.0000105))
    mean_output_tokens = (
        sum(output_token_counts) / len(output_token_counts) if output_token_counts else 0.0
    )
    calls_per_day = len(scoped_obs) / max(window_hours, 1) * 24

    savings_per_call = mean_output_tokens * mean_preamble_share * output_pricing[1]
    est_savings = round(savings_per_call * calls_per_day * 365, 2)
    band = savings_band(est_savings)

    min_savings_usd_yr = float(os.environ.get("MIN_SAVINGS_USD_YR", "120"))
    if est_savings < min_savings_usd_yr:
        return []

    scope = {"feature": feature}

    candidate = ActionItemCandidate(
        id=uuid.uuid4(),
        project_id=project_id,
        kind="verbose_output_detection",
        scope=scope,
        scope_hash=compute_scope_hash(scope),
        est_savings_usd_yr=band["mid"],
        quality_risk="none",
        payload={
            "routing_update": {"recommend": "structured_output_mode"},
            "feature": feature,
            "current_model": detected_model,
            "preamble_share": round(mean_preamble_share, 3),
            "sample_size": len(json_shaped_shares),
            "mean_output_tokens": round(mean_output_tokens, 1),
            "calls_per_day": round(calls_per_day, 2),
            "savings_band": band,
            "savings_basis": (
                f"mean output tokens {round(mean_output_tokens, 0)} × "
                f"{round(mean_preamble_share, 2)} preamble/postamble share × output price × "
                f"{round(calls_per_day, 1)} calls/day × 365"
            ),
            "detection_evidence": {"version": 1, "kind": "verbose_output", "samples": sorted(evidence_samples, key=lambda s: s["preamble_share"], reverse=True)[:_EVIDENCE_SAMPLE_LIMIT]},
        },
    )
    logger.info(
        "verbose_output_detection triggered for project=%s feature=%s preamble_share=%.2f",
        project_id, feature, mean_preamble_share,
    )
    return [candidate]
