"""Langfuse data access layer for the AEP Economics Service.

All functions accept an AsyncLangfuseAPI client (injected via FastAPI
dependency) and return raw data structures for compute.py to process.

Tag filter construction:
  All AEP tags are prefixed: "ae.project:{project}", "ae.feature:{feature}"
  This matches _baggage.py in packages/ae-sdk/ae/. Never use unprefixed tag values.

Pagination models:
  trace.list()     -- page-number pagination (meta.total_pages)
  scores.get_many() -- page-number pagination (meta.total_pages)
  Metrics V2       -- no pagination; single aggregated response

Retry policy:
  Transient errors (connect failures, timeouts, HTTP 429/5xx) are retried up to
  3 times with exponential backoff (0.5s, 1s, 2s), all inside the semaphore so
  retries still count against the concurrency cap. On final failure, a warning is
  logged and the function degrades gracefully (returns partial/empty data) instead
  of propagating an exception that would cause the endpoint to return HTTP 500.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

import httpx
from langfuse.api import AsyncLangfuseAPI

logger = logging.getLogger(__name__)

# Upper bound on traces pulled per request. Each Langfuse page is a full internet
# round-trip (~0.4-1.1s through the corporate proxy), so this directly bounds tail
# latency on large windows. Configurable via ECONOMICS_MAX_TRACES.
_MAX_TRACES = int(os.environ.get("ECONOMICS_MAX_TRACES", "1000"))
_PAGE_SIZE = 100  # max safe page size for both trace.list() and scores.get_many()
_CACHE_TTL_SECONDS = int(os.environ.get("AEP_ECONOMICS_CACHE_TTL_SECONDS", "120"))
_CACHE_MAX_ENTRIES = int(os.environ.get("AEP_ECONOMICS_CACHE_MAX_ENTRIES", "128"))

# Shared semaphore bounding ALL outbound Langfuse calls.
# Default = 5 permits (4–6 range per diagnosis; 5 balances throughput vs remote throttling).
# Override via ECONOMICS_LANGFUSE_CONCURRENCY env var.
_langfuse_semaphore = asyncio.Semaphore(int(os.environ.get("ECONOMICS_LANGFUSE_CONCURRENCY", "5")))
_cache_lock = asyncio.Lock()
_cache: dict[tuple[Any, ...], tuple[float, Any]] = {}
_inflight: dict[tuple[Any, ...], asyncio.Task] = {}

# Retry configuration for transient remote failures.
_RETRY_ATTEMPTS = 3
_RETRY_BACKOFF = (0.5, 1.0, 2.0)  # seconds; one entry per attempt after the first


def _is_transient(exc: BaseException) -> bool:
    """Return True when exc is a known transient failure worth retrying."""
    if isinstance(exc, (
        httpx.ConnectError,
        httpx.ConnectTimeout,
        httpx.ReadTimeout,
        httpx.TimeoutException,
        httpx.RemoteProtocolError,
    )):
        return True
    # Langfuse SDK may surface HTTP 429/5xx as an ApiError with a status_code attribute.
    status = getattr(exc, "status_code", None)
    if status is not None and (status == 429 or status >= 500):
        return True
    return False


async def _call_with_retry(coro_fn, *, label: str) -> Any:
    """Run coro_fn() with bounded retries on transient errors.

    coro_fn must be a zero-argument async callable that creates a fresh coroutine
    each time (i.e. a lambda or functools.partial, not a pre-created coroutine).
    Retries are performed inside the caller's semaphore guard.

    On final failure after all retries, logs a warning and re-raises so the
    caller's graceful-degradation except clause handles it.
    """
    last_exc: BaseException | None = None
    for attempt in range(_RETRY_ATTEMPTS):
        try:
            return await coro_fn()
        except BaseException as exc:
            if not _is_transient(exc):
                raise
            last_exc = exc
            if attempt < _RETRY_ATTEMPTS - 1:
                delay = _RETRY_BACKOFF[attempt]
                logger.warning(
                    "%s: transient error (attempt %d/%d), retrying in %.1fs: %s",
                    label, attempt + 1, _RETRY_ATTEMPTS, delay, exc,
                )
                await asyncio.sleep(delay)
            else:
                logger.warning(
                    "%s: transient error on final attempt %d/%d, degrading gracefully: %s",
                    label, attempt + 1, _RETRY_ATTEMPTS, exc,
                )
    # Should not reach here, but satisfies type checkers.
    assert last_exc is not None
    raise last_exc


async def _cached(key: tuple[Any, ...], loader: Callable[[], Awaitable[Any]]) -> Any:
    """Return cached Langfuse data and share one in-flight request per cache key."""
    now = time.monotonic()
    async with _cache_lock:
        cached = _cache.get(key)
        if cached and cached[0] > now:
            return cached[1]

        task = _inflight.get(key)
        if task is None:
            task = asyncio.create_task(loader())
            _inflight[key] = task

    result = await task

    async with _cache_lock:
        if _inflight.get(key) is task:
            _inflight.pop(key, None)
            _cache[key] = (time.monotonic() + _CACHE_TTL_SECONDS, result)
            if len(_cache) > _CACHE_MAX_ENTRIES:
                oldest_key = min(_cache, key=lambda cache_key: _cache[cache_key][0])
                _cache.pop(oldest_key, None)

    return result


async def fetch_traces(
    client: AsyncLangfuseAPI,
    project: str,
    feature: str | None,
    from_ts: datetime,
    to_ts: datetime,
) -> tuple[list[Any], bool]:
    key = ("traces", project, feature or "", from_ts.isoformat(), to_ts.isoformat())
    return await _cached(key, lambda: _fetch_traces_uncached(client, project, feature, from_ts, to_ts))


async def _fetch_traces_uncached(
    client: AsyncLangfuseAPI,
    project: str,
    feature: str | None,
    from_ts: datetime,
    to_ts: datetime,
) -> tuple[list[Any], bool]:
    """Fetch up to 1000 traces matching (project, [feature], time window).

    feature=None omits the feature tag filter (returns all features for project).
    Returns (traces, truncated).
    - traces: List[TraceWithDetails] -- each has .id, .total_cost, .tags
    - truncated: True if the 1000-trace cap was hit (D-05)

    Uses fields="core,metrics" to ensure total_cost is populated (Pitfall 4).
    Tag filter uses "all of" semantics (trace must have BOTH tags).
    """
    tag_project = f"ae.project:{project}"
    tags = [tag_project]
    if feature:
        tags.append(f"ae.feature:{feature}")

    # Cap on how many pages we will ever pull (derived from the trace cap).
    max_pages = max(1, (_MAX_TRACES + _PAGE_SIZE - 1) // _PAGE_SIZE)

    async def _fetch_page(page_no: int) -> Any:
        """Fetch one page under the shared Langfuse concurrency cap, with retries."""
        async with _langfuse_semaphore:
            return await _call_with_retry(
                lambda: client.trace.list(
                    tags=tags,
                    from_timestamp=from_ts,
                    to_timestamp=to_ts,
                    limit=_PAGE_SIZE,
                    page=page_no,
                    fields="core,metrics",
                ),
                label=f"fetch_traces(project={project}, page={page_no})",
            )

    traces: list[Any] = []
    truncated = False

    try:
        # Page 1 first: we need meta.total_pages to know how many pages exist.
        first = await _fetch_page(1)
        traces.extend(first.data)
        total_pages = int(getattr(first.meta, "total_pages", 1) or 1)
        pages_to_fetch = min(total_pages, max_pages)

        # Phase 0.1: fetch the remaining pages CONCURRENTLY instead of serially.
        # The shared semaphore still bounds real concurrency to its permit count,
        # so this turns N sequential round-trips into ceil(N/permits) batched ones
        # without increasing load on Langfuse. Results preserve page order.
        if pages_to_fetch > 1:
            rest = await asyncio.gather(
                *(_fetch_page(p) for p in range(2, pages_to_fetch + 1)),
                return_exceptions=True,
            )
            for page_no, res in enumerate(rest, start=2):
                if isinstance(res, BaseException):
                    # One page failed after its own retries: log and keep partial
                    # data rather than failing the whole request.
                    logger.warning(
                        "fetch_traces: page %d failed for project=%s: %s",
                        page_no, project, res,
                    )
                    continue
                traces.extend(res.data)

        logger.debug(
            "fetch_traces project=%s pages_fetched=%d total_pages=%d traces=%d",
            project, pages_to_fetch, total_pages, len(traces),
        )

        # Truncated if there was more data than the cap allowed us to pull.
        truncated = total_pages > pages_to_fetch or len(traces) > _MAX_TRACES
        if len(traces) > _MAX_TRACES:
            traces = traces[:_MAX_TRACES]
    except (httpx.ReadTimeout, httpx.ConnectTimeout, httpx.TimeoutException,
            httpx.ConnectError, httpx.RemoteProtocolError) as exc:
        logger.warning("fetch_traces: Langfuse error for project=%s: %s", project, exc)
    except BaseException as exc:
        # Catch SDK ApiError (429/5xx) that exhausted retries.
        status = getattr(exc, "status_code", None)
        if status is not None and (status == 429 or status >= 500):
            logger.warning(
                "fetch_traces: Langfuse API error status=%s for project=%s: %s",
                status, project, exc,
            )
        else:
            raise

    return traces, truncated


async def fetch_outcome_scores(
    client: AsyncLangfuseAPI,
    from_ts: datetime,
    to_ts: datetime,
    outcome_threshold: float = 0.7,
    score_name: str = "outcome",
) -> dict[str, float]:
    key = ("outcome_scores", from_ts.isoformat(), to_ts.isoformat(), outcome_threshold, score_name)
    return await _cached(key, lambda: _fetch_outcome_scores_uncached(client, from_ts, to_ts, outcome_threshold, score_name))


async def _fetch_outcome_scores_uncached(
    client: AsyncLangfuseAPI,
    from_ts: datetime,
    to_ts: datetime,
    outcome_threshold: float = 0.7,
    score_name: str = "outcome",
) -> dict[str, float]:
    """Fetch outcome scores >= threshold in the time window.

    Returns {trace_id: score_value} for all traces with a passing score.
    Empty dict means no outcome scores exist (D-09 null fallback trigger).

    Uses page-number pagination; scores API max page size is 100 (Pitfall 5).
    """
    scores_by_trace: dict[str, float] = {}
    page = 1

    try:
        while True:
            async with _langfuse_semaphore:
                result = await _call_with_retry(
                    lambda: client.scores.get_many(
                        name=score_name,
                        from_timestamp=from_ts,
                        to_timestamp=to_ts,
                        operator=">=",
                        value=outcome_threshold,
                        data_type="NUMERIC",
                        page=page,
                        limit=_PAGE_SIZE,
                    ),
                    label=f"fetch_outcome_scores(page={page})",
                )
            for score in result.data:
                if hasattr(score, "value") and score.trace_id:
                    scores_by_trace[score.trace_id] = float(score.value)

            meta = result.meta
            if page >= meta.total_pages:
                break
            page += 1
    except (httpx.ReadTimeout, httpx.ConnectTimeout, httpx.TimeoutException,
            httpx.ConnectError, httpx.RemoteProtocolError) as exc:
        logger.warning("fetch_outcome_scores: Langfuse error on page %d: %s", page, exc)
    except BaseException as exc:
        status = getattr(exc, "status_code", None)
        if status is not None and (status == 429 or status >= 500):
            logger.warning(
                "fetch_outcome_scores: Langfuse API error status=%s on page %d: %s",
                status, page, exc,
            )
        else:
            raise

    logger.debug("fetch_outcome_scores found %d matching scores", len(scores_by_trace))
    return scores_by_trace


async def fetch_guardrail_breaches(
    client: AsyncLangfuseAPI,
    from_ts: datetime,
    to_ts: datetime,
    score_name: str = "guardrail_breach",
) -> set[str]:
    key = ("guardrail_breaches", from_ts.isoformat(), to_ts.isoformat(), score_name)
    return await _cached(key, lambda: _fetch_guardrail_breaches_uncached(client, from_ts, to_ts, score_name))


async def _fetch_guardrail_breaches_uncached(
    client: AsyncLangfuseAPI,
    from_ts: datetime,
    to_ts: datetime,
    score_name: str = "guardrail_breach",
) -> set[str]:
    """Fetch trace IDs that have a guardrail_breach score in the time window.

    Returns a set of trace_ids where a guardrail_breach score was posted.
    Empty set means no breaches in window (guardrail_alert = False).

    The guardrail_breach score is posted by the AEP SDK when AEPGuardrailBreach
    fires (added in Plan 02-05). Score value = 1.0 always.
    """
    breached_trace_ids: set[str] = set()
    page = 1

    try:
        while True:
            async with _langfuse_semaphore:
                result = await _call_with_retry(
                    lambda: client.scores.get_many(
                        name=score_name,
                        from_timestamp=from_ts,
                        to_timestamp=to_ts,
                        data_type="NUMERIC",
                        page=page,
                        limit=_PAGE_SIZE,
                    ),
                    label=f"fetch_guardrail_breaches(page={page})",
                )
            for score in result.data:
                if score.trace_id:
                    breached_trace_ids.add(score.trace_id)

            meta = result.meta
            if page >= meta.total_pages:
                break
            page += 1
    except (httpx.ReadTimeout, httpx.ConnectTimeout, httpx.TimeoutException,
            httpx.ConnectError, httpx.RemoteProtocolError) as exc:
        logger.warning("fetch_guardrail_breaches: Langfuse error on page %d: %s", page, exc)
    except BaseException as exc:
        status = getattr(exc, "status_code", None)
        if status is not None and (status == 429 or status >= 500):
            logger.warning(
                "fetch_guardrail_breaches: Langfuse API error status=%s on page %d: %s",
                status, page, exc,
            )
        else:
            raise

    return breached_trace_ids


def _score_retry_after_seconds(exc: BaseException) -> float | None:
    """Best-effort extraction of a Retry-After hint from a 429/5xx exception.

    Returns the delay in seconds when the exception exposes a ``retry_after`` /
    ``Retry-After`` value (attribute or in a ``headers`` mapping), else None so
    the caller falls back to the fixed backoff schedule.
    """
    for attr in ("retry_after", "retry_after_seconds"):
        val = getattr(exc, attr, None)
        if val is not None:
            try:
                return float(val)
            except (TypeError, ValueError):
                pass
    headers = getattr(exc, "headers", None)
    if headers is not None:
        try:
            raw = headers.get("Retry-After") or headers.get("retry-after")
        except AttributeError:
            raw = None
        if raw is not None:
            try:
                return float(raw)
            except (TypeError, ValueError):
                pass
    return None


async def fetch_langfuse_scores(
    client: AsyncLangfuseAPI,
    from_timestamp: datetime,
    to_timestamp: datetime,
    page_size: int = 100,
) -> list[dict]:
    """Page through ALL numeric Langfuse scores in the window for the SSoT mirror.

    Unlike fetch_outcome_scores/fetch_guardrail_breaches (which filter by a single
    score name), this pulls every NUMERIC score so the control plane can mirror
    them into ``langfuse_scores`` and stop making slow per-request live-REST score
    calls during serving.

    Returns a list of PII-safe plain dicts. ``string_value`` is kept ONLY for
    CATEGORICAL scores (labels like 'pass'/'fail'); free-text comment/rationale
    fields are NEVER mapped — they can echo model completions (PII).

    Uses the same page-number pagination + _call_with_retry + semaphore +
    graceful-degradation pattern as fetch_guardrail_breaches. On a 429 that
    exposes a Retry-After hint we honor it (best-effort) instead of failing.
    """
    scores: list[dict] = []
    page = 1

    try:
        while True:
            async with _langfuse_semaphore:
                try:
                    result = await _call_with_retry(
                        lambda: client.scores.get_many(
                            from_timestamp=from_timestamp,
                            to_timestamp=to_timestamp,
                            data_type="NUMERIC",
                            page=page,
                            limit=page_size,
                        ),
                        label=f"fetch_langfuse_scores(page={page})",
                    )
                except BaseException as exc:
                    # Honor a server-provided Retry-After once, then re-raise into
                    # the outer graceful-degradation handler (partial results kept).
                    delay = _score_retry_after_seconds(exc)
                    status = getattr(exc, "status_code", None)
                    if delay is not None and status == 429:
                        logger.warning(
                            "fetch_langfuse_scores: 429 with Retry-After=%.1fs on page %d",
                            delay, page,
                        )
                        await asyncio.sleep(delay)
                        result = await _call_with_retry(
                            lambda: client.scores.get_many(
                                from_timestamp=from_timestamp,
                                to_timestamp=to_timestamp,
                                data_type="NUMERIC",
                                page=page,
                                limit=page_size,
                            ),
                            label=f"fetch_langfuse_scores(page={page},retry-after)",
                        )
                    else:
                        raise
            for score in result.data:
                source_score_id = getattr(score, "id", None)
                data_type = getattr(score, "data_type", None)
                raw_value = getattr(score, "value", None)
                try:
                    value = float(raw_value) if raw_value is not None else None
                except (TypeError, ValueError):
                    value = None
                # PII: only CATEGORICAL labels land in string_value. NEVER map any
                # comment/rationale field — judge comments echo completions.
                string_value = getattr(score, "string_value", None) if data_type == "CATEGORICAL" else None
                scores.append({
                    "source_score_id": source_score_id,
                    "trace_id": getattr(score, "trace_id", None),
                    "observation_id": getattr(score, "observation_id", None),
                    "name": getattr(score, "name", None),
                    "value": value,
                    "string_value": string_value,
                    "data_type": data_type,
                    "timestamp": getattr(score, "timestamp", None),
                })

            meta = result.meta
            if page >= meta.total_pages:
                break
            page += 1
    except (httpx.ReadTimeout, httpx.ConnectTimeout, httpx.TimeoutException,
            httpx.ConnectError, httpx.RemoteProtocolError) as exc:
        logger.warning("fetch_langfuse_scores: Langfuse error on page %d: %s", page, exc)
    except BaseException as exc:
        status = getattr(exc, "status_code", None)
        if status is not None and (status == 429 or status >= 500):
            logger.warning(
                "fetch_langfuse_scores: Langfuse API error status=%s on page %d: %s",
                status, page, exc,
            )
        else:
            raise

    logger.debug("fetch_langfuse_scores pulled %d scores", len(scores))
    return scores


async def fetch_tokens_by_trace(
    client: AsyncLangfuseAPI,
    trace_ids: set[str],
    from_ts: datetime,
    to_ts: datetime,
) -> dict[str, int]:
    """Sum GENERATION token usage per trace_id over the window.

    trace.list(fields="core,metrics") does not populate token usage on the
    trace object, so we aggregate it from GENERATION observations (same source
    as model-distribution). Restricted to the supplied trace_ids and capped at
    1000 observations to bound latency. Degrades to {} on transient failures.
    """
    if not trace_ids:
        return {}
    tokens: dict[str, int] = {}
    cursor: str | None = None
    seen = 0
    _OBS_PAGE = 100
    _OBS_CAP = 1000
    try:
        while seen < _OBS_CAP:
            async with _langfuse_semaphore:
                result = await _call_with_retry(
                    lambda: client.observations.get_many(
                        type="GENERATION",
                        from_start_time=from_ts,
                        to_start_time=to_ts,
                        fields="core,usage",
                        limit=_OBS_PAGE,
                        cursor=cursor,
                    ),
                    label="fetch_tokens_by_trace",
                )
            for obs in result.data:
                tid = str(getattr(obs, "trace_id", "") or "")
                if tid not in trace_ids:
                    continue
                usage = getattr(obs, "usage", None)
                inp = int(getattr(usage, "input", None) or getattr(usage, "input_tokens", None) or 0) if usage else 0
                out = int(getattr(usage, "output", None) or getattr(usage, "output_tokens", None) or 0) if usage else 0
                total = inp + out
                # fallback to obs-level total_tokens if usage fields are both empty
                if total == 0:
                    raw = getattr(obs, "total_tokens", None)
                    if raw is None and usage is not None:
                        raw = getattr(usage, "total", None)
                    if raw:
                        try:
                            total = int(raw)
                        except (TypeError, ValueError):
                            pass
                if total:
                    tokens[tid] = tokens.get(tid, 0) + total
            seen += len(result.data)
            cursor = getattr(result.meta, "cursor", None)
            if not cursor or len(result.data) < _OBS_PAGE:
                break
    except (httpx.ReadTimeout, httpx.ConnectTimeout, httpx.TimeoutException,
            httpx.ConnectError, httpx.RemoteProtocolError) as exc:
        logger.warning("fetch_tokens_by_trace: Langfuse error: %s", exc)
    except BaseException as exc:
        status = getattr(exc, "status_code", None)
        if status is not None and (status == 429 or status >= 500):
            logger.warning("fetch_tokens_by_trace: Langfuse API error status=%s: %s", status, exc)
        else:
            raise
    return tokens


async def fetch_tokens_for_tag(
    client: AsyncLangfuseAPI,
    project: str,
    dim: str,
    tag_value: str,
    from_ts: datetime,
    to_ts: datetime,
) -> int:
    """Return total tokens for observations whose trace carries a specific tag value.

    Uses Metrics V2 view=observations with totalTokens sum filtered to
    ae.project:{project} AND ae.{dim}:{tag_value}. Degrades to 0 on any failure.
    """
    import compute_attribution as ca  # imported here to avoid circular at module-load

    prefix = ca.DIMENSIONS.get(dim)
    if not prefix:
        return 0
    query = {
        "view": "observations",
        "metrics": [{"measure": "totalTokens", "aggregation": "sum"}],
        "filters": [
            {
                "type": "arrayOptions",
                "column": "tags",
                "operator": "all of",
                "value": [f"ae.project:{project}", f"{prefix}:{tag_value}"],
            }
        ],
        "fromTimestamp": from_ts.isoformat(),
        "toTimestamp": to_ts.isoformat(),
    }
    try:
        async with _langfuse_semaphore:
            result = await _call_with_retry(
                lambda: client.metrics.metrics(query=json.dumps(query)),
                label=f"fetch_tokens_for_tag:{dim}:{tag_value}",
            )
        data = result.data if hasattr(result, "data") else result
        normalized = _normalize_metrics_v2(data)
        return int(float(normalized.get("sum_totalTokens", 0) or 0))
    except Exception as exc:
        logger.warning("fetch_tokens_for_tag(%s:%s): %s", dim, tag_value, exc)
        return 0


def _normalize_metrics_v2(data: list[dict[str, Any]]) -> dict[str, Any]:
    """Normalize Metrics V2 response into a flat {key: value} dict.

    RESEARCH.md Open Question 1: Metrics V2 response key format is not
    documented. Two possible shapes observed in practice:
      Shape A (flat): [{"totalCost_p99": 0.5, "totalCost_p50": 0.01, ...}]
      Shape B (nested): [{"metric": "totalCost", "aggregation": "p99", "value": 0.5}]

    This function handles both shapes and returns a unified dict.
    MUST be validated against a real Langfuse Cloud instance before Phase 2
    is considered complete. Add an integration test in tests/integration/ that
    calls Langfuse Cloud with real credentials and asserts the key format.
    """
    if not data:
        return {}

    first = data[0]

    # Shape A: flat dict with compound keys like "totalCost_p99"
    if isinstance(first, dict) and any("_" in k for k in first.keys()):
        return first  # already flat

    # Shape B: list of {metric, aggregation, value} records
    if isinstance(first, dict) and "metric" in first and "aggregation" in first:
        normalized: dict[str, Any] = {}
        for record in data:
            key = f"{record['metric']}_{record['aggregation']}"
            normalized[key] = record.get("value")
        return normalized

    # Unknown shape -- return as-is and log for investigation
    logger.warning(
        "_normalize_metrics_v2: unrecognized response shape: %s",
        type(first).__name__,
    )
    return first if isinstance(first, dict) else {}


async def fetch_tail_risk_metrics_v2(
    client: AsyncLangfuseAPI,
    project: str,
    feature: str | None,
    from_ts: datetime,
    to_ts: datetime,
) -> dict[str, Any]:
    """Fetch P50/P95/P99/max cost aggregations via Langfuse Metrics V2.

    feature=None omits the feature tag filter.
    Returns normalized flat dict, e.g.:
      {"totalCost_p50": 0.01, "totalCost_p95": 0.08, "totalCost_p99": 0.5, ...}
    """
    tag_project = f"ae.project:{project}"
    tag_values = [tag_project]
    if feature:
        tag_values.append(f"ae.feature:{feature}")
    query = {
        "view": "observations",
        "metrics": [
            {"measure": "totalCost", "aggregation": "p50"},
            {"measure": "totalCost", "aggregation": "p95"},
            {"measure": "totalCost", "aggregation": "p99"},
            {"measure": "totalCost", "aggregation": "max"},
            {"measure": "totalCost", "aggregation": "sum"},
            {"measure": "count", "aggregation": "count"},
        ],
        "filters": [
            {
                "type": "arrayOptions",
                "column": "tags",
                "operator": "all of",
                "value": tag_values,
            },
            {"type": "string", "column": "type", "operator": "=", "value": "GENERATION"},
        ],
        "fromTimestamp": from_ts.isoformat(),
        "toTimestamp": to_ts.isoformat(),
    }
    try:
        async with _langfuse_semaphore:
            response = await _call_with_retry(
                lambda: client.metrics.metrics(query=json.dumps(query)),
                label=f"fetch_tail_risk_metrics_v2(project={project})",
            )
    except (httpx.ReadTimeout, httpx.ConnectTimeout, httpx.TimeoutException,
            httpx.ConnectError, httpx.RemoteProtocolError) as exc:
        logger.warning("fetch_tail_risk_metrics_v2: Langfuse error for project=%s: %s", project, exc)
        return {}
    except BaseException as exc:
        status = getattr(exc, "status_code", None)
        if status is not None and (status == 429 or status >= 500):
            logger.warning(
                "fetch_tail_risk_metrics_v2: Langfuse API error status=%s for project=%s: %s",
                status, project, exc,
            )
            return {}
        raise
    return _normalize_metrics_v2(response.data if hasattr(response, "data") else [])


async def fetch_trend_metrics_v2(
    client: AsyncLangfuseAPI,
    project: str,
    feature: str | None,
    from_ts: datetime,
    to_ts: datetime,
) -> dict[str, Any]:
    """Fetch totalCost and totalTokens aggregations for trend analysis (AN-04).

    feature=None omits the feature tag filter.
    Returns normalized flat dict with totalCost_sum and totalTokens_sum.
    Called twice per trend request (current window + comparison window).
    """
    tag_project = f"ae.project:{project}"
    tag_values = [tag_project]
    if feature:
        tag_values.append(f"ae.feature:{feature}")
    query = {
        "view": "observations",
        "metrics": [
            {"measure": "totalCost", "aggregation": "sum"},
            {"measure": "totalTokens", "aggregation": "sum"},
        ],
        "filters": [
            {
                "type": "arrayOptions",
                "column": "tags",
                "operator": "all of",
                "value": tag_values,
            },
            {"type": "string", "column": "type", "operator": "=", "value": "GENERATION"},
        ],
        "fromTimestamp": from_ts.isoformat(),
        "toTimestamp": to_ts.isoformat(),
    }
    try:
        async with _langfuse_semaphore:
            response = await _call_with_retry(
                lambda: client.metrics.metrics(query=json.dumps(query)),
                label=f"fetch_trend_metrics_v2(project={project})",
            )
    except (httpx.ReadTimeout, httpx.ConnectTimeout, httpx.TimeoutException,
            httpx.ConnectError, httpx.RemoteProtocolError) as exc:
        logger.warning("fetch_trend_metrics_v2: Langfuse error for project=%s: %s", project, exc)
        return {}
    except BaseException as exc:
        status = getattr(exc, "status_code", None)
        if status is not None and (status == 429 or status >= 500):
            logger.warning(
                "fetch_trend_metrics_v2: Langfuse API error status=%s for project=%s: %s",
                status, project, exc,
            )
            return {}
        raise
    return _normalize_metrics_v2(response.data if hasattr(response, "data") else [])
