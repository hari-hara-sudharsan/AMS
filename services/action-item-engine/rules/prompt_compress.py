"""Rule: prompt_compress — detect high mean prompt token count at high call volume.

Trigger: mean(observation.usage.input) > PROMPT_TOKEN_THRESHOLD (default 1500)
         AND calls/day > PROMPT_CALL_THRESHOLD (default 100)
Data source: Langfuse observations (input token counts) for trigger;
             Economics Service /metrics/cost-per-task for savings estimate only.
quality_risk: eval_required (LLMLingua-2 compression changes output)
payload: {"enable_compression": true, "route": feature, "mean_input_tokens": N}

Scoping: observations.get_many() with server-side tag filter (traceTags) for
ae.project:X and ae.feature:Y — avoids client-side filtering that drops results
when high-volume features bury scoped observations past the page cap.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import ssl as _ssl
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
from langfuse.api import AsyncLangfuseAPI

from models.domain import ActionItemCandidate, compute_scope_hash
from rules._langfuse_util import annualize, recent_majority_model, savings_band
from rules._model_registry import get_registry

logger = logging.getLogger(__name__)

# Behind a TLS-inspecting proxy (e.g. Zscaler) the default certifi bundle does
# not trust the corporate CA, so an HTTPS COMPRESSOR_URL (the deployed model-hub)
# fails CERTIFICATE_VERIFY_FAILED. truststore uses the OS trust store (which
# includes the corporate root); falls back to httpx's default when unavailable.
try:
    import truststore as _truststore
    _COMPRESSOR_SSL_VERIFY: object = _truststore.SSLContext(_ssl.PROTOCOL_TLS_CLIENT)
except Exception:  # pragma: no cover - truststore optional
    _COMPRESSOR_SSL_VERIFY = True

_DEFAULT_PROMPT_TOKEN_THRESHOLD = 1000
_DEFAULT_CALL_THRESHOLD = 100
_DEFAULT_MIN_OBS = 30  # statistical floor for the mean-token estimate
_DEFAULT_COMPRESSION_RATIO = 0.6  # LLMLingua-2 target ratio (raised from 0.5 as a fabrication safety margin)
_DEFAULT_TOKEN_COST_SHARE = 0.5  # share of cost driven by input tokens
_PAGE_SIZE = 100
_MAX_OBS_PAGES = 10  # cap at 1000 observations to prevent runaway fetches

COMPRESSOR_URL = os.environ.get("COMPRESSOR_URL", "http://compressor:8004")


async def _get_compressed_preview(text: str, target_ratio: float = _DEFAULT_COMPRESSION_RATIO) -> dict | None:
    """Call the compressor (local sidecar or deployed model-hub) for a preview."""
    compressor_url = os.environ.get("COMPRESSOR_URL", "http://compressor:8004")
    try:
        async with httpx.AsyncClient(
            base_url=compressor_url, timeout=60.0, verify=_COMPRESSOR_SSL_VERIFY
        ) as client:
            resp = await client.post(
                "/compress",
                json={"text": text, "target_ratio": target_ratio},
            )
            resp.raise_for_status()
            return resp.json()
    except Exception as exc:
        logger.warning("prompt_compress: compressor unavailable: %s", exc)
        return None


async def _fetch_system_prompt(
    langfuse: AsyncLangfuseAPI,
    project_id: uuid.UUID,
    feature: str,
    tag_filter: str,
    from_ts: datetime | None = None,
    now: datetime | None = None,
) -> str | None:
    """Fetch the most recent system prompt for this project+feature from Langfuse."""
    _now = now or datetime.now(timezone.utc)
    _from = from_ts or (_now - timedelta(hours=48))
    try:
        obs_result = await langfuse.observations.get_many(
            type="GENERATION",
            from_start_time=_from,
            to_start_time=_now,
            fields="core,io",
            filter=tag_filter,
            limit=5,
        )
        for obs in obs_result.data or []:
            raw_input = getattr(obs, "input", None)
            if not raw_input:
                continue
            system_text = _extract_system_prompt_from_input(raw_input)
            if system_text and not system_text.strip().startswith(("{", "[")):
                return system_text
    except Exception as exc:
        logger.warning("prompt_compress: could not fetch system prompt: %s", exc)
    return None


def _extract_system_prompt_from_input(raw_input) -> str | None:
    """Extract system message text from a Langfuse observation input field."""
    if isinstance(raw_input, str):
        try:
            raw_input = json.loads(raw_input)
        except (json.JSONDecodeError, ValueError):
            return raw_input or None

    messages = None
    if isinstance(raw_input, list):
        messages = raw_input
    elif isinstance(raw_input, dict):
        messages = raw_input.get("messages") or []

    if not messages:
        return None

    for msg in messages:
        if not isinstance(msg, dict):
            continue
        if msg.get("role") != "system":
            continue
        content = msg.get("content", "")
        if isinstance(content, str):
            return content or None
        if isinstance(content, list):
            return " ".join(
                part.get("text", "") for part in content
                if isinstance(part, dict) and part.get("type") == "text"
            ) or None
    return None


async def evaluate_prompt_compress(
    project_id: uuid.UUID,
    feature: str,
    window_hours: int,
    economics_client: httpx.AsyncClient,
    langfuse: AsyncLangfuseAPI,
    prompt_token_threshold: Optional[int] = None,
    call_threshold: Optional[int] = None,
) -> list[ActionItemCandidate]:
    """Evaluate prompt_compress rule for a specific (project, feature).

    Returns [] on any error — rules are best-effort.
    """
    token_t = prompt_token_threshold if prompt_token_threshold is not None else int(
        os.environ.get("PROMPT_TOKEN_THRESHOLD", str(_DEFAULT_PROMPT_TOKEN_THRESHOLD))
    )
    call_t = call_threshold if call_threshold is not None else int(
        os.environ.get("PROMPT_CALL_THRESHOLD", str(_DEFAULT_CALL_THRESHOLD))
    )

    min_obs = int(os.environ.get("PROMPT_COMPRESS_MIN_OBS", str(_DEFAULT_MIN_OBS)))

    now = datetime.now(timezone.utc)
    from_ts = now - timedelta(hours=window_hours)

    # Step 1: Fetch observations scoped to project+feature via server-side tag filter.
    # observations.get_many supports filter=[{column:"tags",...}] (traceTags alias)
    # which avoids client-side filtering that drops results when high-volume features
    # bury scoped observations past the global page cap.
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
                fields="core,usage,model",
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
            logger.warning("prompt_compress: observations.get_many error: %s", exc)
            break

    if not scoped_obs:
        logger.info("prompt_compress: no scoped observations found project=%s feature=%s", project_id, feature)
        return []

    # Step 3: Compute mean input tokens and calls/day from actual observation usage
    # langfuse 4.x: usage_details is a Dict[str, int]; key "input" = prompt token count.
    input_tokens = [
        (getattr(o, "usage_details", None) or {}).get("input")
        for o in scoped_obs
    ]
    input_tokens = [t for t in input_tokens if t is not None]

    # Capture the current model for cost display in the dashboard. Recency-biased
    # majority vote (not the full 90-day window) so this reflects what's deployed
    # *now*, not months of pre-swap history.
    detected_model: str | None = recent_majority_model(scoped_obs)
    registry = await get_registry()
    # When Langfuse doesn't surface a model name, default to the registry's
    # frontier-tier representative — the gateway routes there by default, so
    # cheap-rate pricing would massively underestimate savings. Tierless
    # registry → leave None (conservative floor pricing applies below).
    if not detected_model:
        detected_model = registry.frontier_model()
        if detected_model:
            logger.info("prompt_compress: no model name detected, defaulting to frontier (%s)", detected_model)

    # Statistical floor: don't size a compression estimate on a few calls.
    if len(input_tokens) < min_obs:
        logger.info(
            "prompt_compress: insufficient obs project=%s feature=%s n=%d (min=%d)",
            project_id, feature, len(input_tokens), min_obs,
        )
        return []

    mean_input_tokens = sum(input_tokens) / len(input_tokens)
    calls_per_day = len(scoped_obs) / max(window_hours, 1) * 24

    # Volume gate: compressing a rarely-called feature isn't worth a persistent
    # action item regardless of prompt size.
    if calls_per_day <= call_t:
        logger.info(
            "prompt_compress: below call threshold project=%s feature=%s calls_per_day=%.1f (t=%d)",
            project_id, feature, calls_per_day, call_t,
        )
        return []

    ratio = float(os.environ.get("PROMPT_COMPRESS_RATIO", str(_DEFAULT_COMPRESSION_RATIO)))

    # Fetch system prompt first — the trigger is based on system prompt size only,
    # not total input tokens. User message tokens vary per call and are compressed
    # on-the-fly; only a large static system prompt warrants a persistent action item.
    compressed_system_preview = None
    system_prompt_tokens = 0
    system_prompt_text = await _fetch_system_prompt(
        langfuse, project_id, feature, tag_filter
    )
    if system_prompt_text:
        compressed_system_preview = await _get_compressed_preview(system_prompt_text, ratio)
        if compressed_system_preview:
            compressed_system_preview["original_text"] = system_prompt_text
            # Use compressor's BPE token count — more accurate than chars/4 estimate
            system_prompt_tokens = compressed_system_preview.get("original_tokens") or len(system_prompt_text) // 4
        else:
            system_prompt_tokens = len(system_prompt_text) // 4

    if system_prompt_tokens <= token_t:
        logger.info(
            "prompt_compress: below token threshold project=%s feature=%s system_prompt_tokens=%d (t=%d)",
            project_id, feature, system_prompt_tokens, token_t,
        )
        return []

    # Step 4: Compute savings from token counts + model pricing (no economics service needed).
    # Savings = tokens_saved_per_call * input_cost_per_token * calls_per_day * 365
    # Pricing comes from the gateway model registry (static-table fallback).
    # Default = conservative floor rate so unknown models don't overstate compression savings.
    input_cost = registry.input_cost(detected_model)
    tokens_saved_per_call = system_prompt_tokens * ratio
    est_savings = round(tokens_saved_per_call * input_cost * calls_per_day * 365, 2)
    band = savings_band(est_savings)
    # Real, non-projected savings actually observed in the window (no
    # extrapolation) — calls_per_day * observed_days == len(scoped_obs).
    observed_days = round(window_hours / 24, 3)
    observed_cost_usd = round(tokens_saved_per_call * input_cost * len(scoped_obs), 2)

    min_savings_usd_yr = float(os.environ.get("MIN_SAVINGS_USD_YR", "120"))
    if est_savings < min_savings_usd_yr:
        logger.info(
            "prompt_compress: below min savings threshold project=%s feature=%s est_savings=%.2f (min=%.2f)",
            project_id, feature, est_savings, min_savings_usd_yr,
        )
        return []

    prompt_hash = (
        hashlib.sha256(system_prompt_text.encode()).hexdigest()
        if system_prompt_text else ""
    )

    scope = {"feature": feature}

    candidate = ActionItemCandidate(
        id=uuid.uuid4(),
        project_id=project_id,
        kind="prompt_compress",
        scope=scope,
        scope_hash=compute_scope_hash(scope),
        est_savings_usd_yr=band["mid"],  # point estimate = savings_band mid
        quality_risk="eval_required",
        initial_status="pending_eval",
        payload={
            "enable_compression": True,
            "route": feature,
            "compressed_system_preview": compressed_system_preview,
            "mean_input_tokens": round(mean_input_tokens, 1),
            "system_prompt_tokens": system_prompt_tokens,
            "model_name": detected_model,
            "sample_size": len(input_tokens),
            "savings_band": band,
            "observed_days": observed_days,
            "observed_cost_usd": observed_cost_usd,
            "savings_basis": (
                f"{int(system_prompt_tokens)} sys tokens × {ratio} compression "
                f"× {round(calls_per_day, 1)} calls/day × 365 @ {detected_model} input rate"
            ),
            "prompt_hash": prompt_hash,
        },
    )
    logger.info(
        "prompt_compress triggered for project=%s feature=%s mean_input_tokens=%.0f calls_per_day=%.1f",
        project_id, feature, mean_input_tokens, calls_per_day,
    )
    return [candidate]
