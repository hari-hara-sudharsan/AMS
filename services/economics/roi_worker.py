"""Durable background worker for registration-triggered ROI baselines."""
from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import sqlalchemy as sa

import database

logger = logging.getLogger(__name__)

try:
    import ssl
    import truststore
    _SSL_VERIFY: object = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
except Exception:  # pragma: no cover - truststore is optional in minimal installs
    _SSL_VERIFY = True


# Strict JSON-schema structured output (OpenAI/LiteLLM `response_format:
# json_schema`, `strict: true`). Every field's type excludes null, so the model
# cannot opt out with a null value the way it could under loose `json_object`
# mode — it is constrained to always emit a concrete best-effort value.
# `confidence` is the intended channel for expressing uncertainty instead.
_ROI_RESPONSE_FORMAT: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {
        "name": "roi_baseline_estimate",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "human_minutes_per_task": {
                    "type": "number",
                    "description": "Best-effort estimate of minutes a human doing the equivalent job would spend per task/request. Always a positive number, never null.",
                },
                "market_hourly_rate": {
                    "type": "number",
                    "description": "Best-effort fully-loaded hourly rate for that human role, in market_currency. Always a positive number, never null.",
                },
                "market_currency": {
                    "type": "string",
                    "description": "ISO 4217 currency code for market_hourly_rate, e.g. USD. Default to USD if unspecified.",
                },
                "human_role": {
                    "type": "string",
                    "description": "The closest human job title/role analogue for this agent's task (e.g. 'Medical coder', 'Customer support analyst').",
                },
                "geography": {
                    "type": "string",
                    "description": "Best-effort labor market region for market_hourly_rate, e.g. 'United States'. Default to 'United States' if unspecified.",
                },
                "confidence": {
                    "type": "number",
                    "description": "Confidence in this estimate, from 0.0 (pure guess) to 1.0 (well-evidenced). Use a low number (e.g. 0.2-0.4) for sparse/generic system prompts instead of leaving other fields blank — never null.",
                },
                "evidence": {
                    "type": "string",
                    "description": "1-2 sentence justification citing what in the system prompt/model/agent name informed this estimate.",
                },
                "outcome_unit": {
                    "type": "string",
                    "description": "Full singular business outcome unit including the action, e.g. 'referral letter generated', 'discharge summary generated', or 'onboarding completed'.",
                },
                "outcome_count_label": {
                    "type": "string",
                    "description": "Full plural label for the measured count, e.g. 'referral letters generated' or 'onboardings completed'.",
                },
            },
            "required": [
                "human_minutes_per_task", "market_hourly_rate", "market_currency",
                "human_role", "geography", "confidence", "evidence", "outcome_unit",
                "outcome_count_label",
            ],
            "additionalProperties": False,
        },
    },
}


def _number(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        result = float(value)
        return result if result >= 0 else None
    except (TypeError, ValueError):
        return None


async def _evaluate(client: httpx.AsyncClient, row: dict[str, Any]) -> dict[str, Any]:
    evidence = {
        "project": row["project_key"],
        "agent_name": row["name"],
        "agent_key": row["key"],
        "model": row.get("model"),
        "system_prompt": (row.get("system_prompt") or "")[:12000],
    }
    response = await client.post(
        "/chat/completions",
        json={
            "model": os.environ.get("AEP_ROI_MODEL", "tier-auto"),
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Estimate the human economics of completing the equivalent task that "
                        "this AI agent performs. You MUST always give a concrete best-effort "
                        "numeric/string estimate for every field, based on the closest human "
                        "job analogue implied by the agent's name, system prompt, and model — "
                        "never refuse or leave a field blank. If the system prompt is generic "
                        "or sparse, fall back to the most plausible knowledge-worker analogue "
                        "(e.g. a generalist analyst/reviewer, USD, United States, 15-30 minutes "
                        "per task) rather than declining to answer. Use a numeric `confidence` "
                        "(0.0-1.0) — not a null value — to communicate how well-evidenced the "
                        "estimate is; a low confidence score is expected and fine for sparse "
                        "prompts, but every field must still be populated with a real value."
                    ),
                },
                {"role": "user", "content": json.dumps(evidence)},
            ],
            "response_format": _ROI_RESPONSE_FORMAT,
            # no "temperature" -- gpt-5.6-* Azure deployments reject non-default temperature.
        },
        timeout=float(os.environ.get("ROI_LLM_TIMEOUT_SECONDS", "30")),
    )
    response.raise_for_status()
    body = response.json()
    content = body.get("choices", [{}])[0].get("message", {}).get("content", "{}")
    result = json.loads(content)
    minutes = _number(result.get("human_minutes_per_task"))
    rate = _number(result.get("market_hourly_rate"))
    required = (minutes, rate, result.get("market_currency"), result.get("human_role"), result.get("geography"))
    result["human_minutes_per_task"] = minutes
    result["market_hourly_rate"] = rate
    result["roi_status"] = "ready" if all(value not in (None, "") for value in required) else "insufficient_evidence"
    return result


async def _claim_one(session) -> dict[str, Any] | None:
    stale_running_seconds = int(os.environ.get("ROI_STALE_RUNNING_SECONDS", "600"))
    stale_before = datetime.now(timezone.utc) - timedelta(seconds=stale_running_seconds)
    row = (await session.execute(sa.text("""
        SELECT a.id, a.key, a.name, a.system_prompt, a.model, p.key AS project_key
        FROM agents a
        JOIN projects p ON p.id = a.project_id
        WHERE a.roi_status IS NULL
           OR a.roi_status IN ('pending', 'failed', 'insufficient_evidence')
           OR (a.roi_status = 'running' AND a.roi_evaluated_at < :stale_before)
        ORDER BY a.updated_at NULLS FIRST, a.id
        LIMIT 1
        FOR UPDATE SKIP LOCKED
    """), {"stale_before": stale_before})).mappings().first()
    if row is None:
        return None
    await session.execute(sa.text("""
        UPDATE agents
        SET roi_status = 'running', roi_error = NULL, roi_evaluated_at = :now
        WHERE id = :id
    """), {"id": row["id"], "now": datetime.now(timezone.utc)})
    await session.commit()
    return dict(row)


async def _process_one(client: httpx.AsyncClient) -> bool:
    maker = database.get_bg_session_maker()
    if maker is None:
        return False
    async with maker() as session:
        row = await _claim_one(session)
    if row is None:
        return False

    try:
        result = await _evaluate(client, row)
        async with maker() as session:
            await session.execute(sa.text("""
                UPDATE agents SET
                    roi_status = :status,
                    roi_human_minutes_per_task = :minutes,
                    roi_market_hourly_rate = :rate,
                    roi_market_currency = :currency,
                    roi_human_role = :role,
                    roi_geography = :geography,
                    roi_confidence = :confidence,
                    roi_evidence = CAST(:evidence AS json),
                    roi_error = NULL,
                    roi_evaluated_at = :now
                WHERE id = :id
            """), {
                "id": row["id"], "status": result["roi_status"],
                "minutes": result.get("human_minutes_per_task"),
                "rate": result.get("market_hourly_rate"),
                "currency": result.get("market_currency"), "role": result.get("human_role"),
                "geography": result.get("geography"), "confidence": _number(result.get("confidence")),
                "evidence": json.dumps({
                    "summary": result.get("evidence", ""),
                    "outcome_unit": result.get("outcome_unit", ""),
                    "outcome_count_label": result.get("outcome_count_label", ""),
                }), "now": datetime.now(timezone.utc),
            })
            await session.commit()
        logger.info("ROI evaluation %s/%s completed with status=%s", row["project_key"], row["key"], result["roi_status"])
    except Exception as exc:  # noqa: BLE001
        # Keep prompts/responses out of logs, but preserve the exception type,
        # traceback, and HTTP metadata needed to diagnose a failed evaluation.
        if isinstance(exc, httpx.HTTPStatusError):
            response_body = exc.response.text[:500] if exc.response is not None else ""
            logger.error(
                "ROI evaluation %s/%s failed: type=%s status=%s body=%r",
                row["project_key"], row["key"], type(exc).__name__,
                exc.response.status_code if exc.response is not None else None,
                response_body,
                exc_info=True,
            )
        else:
            logger.error(
                "ROI evaluation %s/%s failed: type=%s detail=%r",
                row["project_key"], row["key"], type(exc).__name__, str(exc),
                exc_info=True,
            )
        async with maker() as session:
            await session.execute(sa.text("""
                UPDATE agents SET roi_status = 'failed', roi_error = :error, roi_evaluated_at = :now WHERE id = :id
            """), {"id": row["id"], "error": str(exc)[:1000], "now": datetime.now(timezone.utc)})
            await session.commit()
    return True


async def run_roi_batch(batch_size: int | None = None) -> int:
    """Process a bounded batch immediately for the manual trigger endpoint."""
    size = max(1, int(batch_size or os.environ.get("ROI_WORKER_BATCH_SIZE", "5")))
    base_url = os.environ.get("LITELLM_URL", "http://localhost:4000").rstrip("/")
    headers = {"Authorization": f"Bearer {os.environ.get('LITELLM_MASTER_KEY', '')}"}
    processed = 0
    async with httpx.AsyncClient(base_url=base_url, headers=headers, timeout=35.0, verify=_SSL_VERIFY) as client:
        for _ in range(size):
            if not await _process_one(client):
                break
            processed += 1
    return processed


async def roi_worker_loop() -> None:
    interval = float(os.environ.get("ROI_WORKER_INTERVAL_SECONDS", "30"))
    batch_size = max(1, int(os.environ.get("ROI_WORKER_BATCH_SIZE", "5")))
    base_url = os.environ.get("LITELLM_URL", "http://localhost:4000").rstrip("/")
    headers = {"Authorization": f"Bearer {os.environ.get('LITELLM_MASTER_KEY', '')}"}
    logger.info("ROI worker started (interval=%ss, batch_size=%s)", interval, batch_size)
    async with httpx.AsyncClient(base_url=base_url, headers=headers, timeout=35.0, verify=_SSL_VERIFY) as client:
        while True:
            try:
                processed = 0
                for _ in range(batch_size):
                    if not await _process_one(client):
                        break
                    processed += 1
                if processed == 0:
                    await asyncio.sleep(interval)
            except asyncio.CancelledError:
                logger.info("ROI worker stopped")
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning("ROI worker cycle failed: %s", exc)
                await asyncio.sleep(interval)
