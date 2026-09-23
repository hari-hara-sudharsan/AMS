"""Postgres read model for fast overview metrics.

Only accounting and AEP metadata fields are copied from LiteLLM spend logs.
Raw prompts, messages, completions, provider responses, request bodies, bearer
tokens, and API keys are intentionally never selected or stored here.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

import database
import fetchers
import overview_cache

logger = logging.getLogger(__name__)

SOURCE = "litellm_spend_logs"
OVERVIEW_TTL_SECONDS = 120
OVERVIEW_MAX_STALE_SECONDS = 900

# Langfuse scores mirror (todo p2-langfuse-sync). Poll all NUMERIC/CATEGORICAL
# scores into langfuse_scores so serving no longer needs slow per-request
# live-REST score calls.
SCORES_SOURCE = "langfuse_scores"
# Bounded re-scan window on each poll: absorbs score-ingestion lag (a judge may
# post a score minutes/hours after the trace). The idempotent upsert dedupes the
# overlap, so re-scanning is safe.
SCORES_LOOKBACK_HOURS = int(os.environ.get("ECONOMICS_SCORES_LOOKBACK_HOURS", "24"))
SCORES_INITIAL_BACKFILL_DAYS = int(os.environ.get("ECONOMICS_SCORES_BACKFILL_DAYS", "7"))

# In-process read cache for overview snapshots. Snapshots only change on sync
# (daily job + manual Sync button), so reads can be served from memory and skip
# the ~300ms-per-round-trip hop to the shared Azure Postgres. Keyed by
# (project_key, window_label) -> (monotonic_expiry, computed_at, source_watermark, payload).
# Invalidated immediately whenever a snapshot is recomputed (see recompute_snapshot).
# Because invalidation is explicit on every sync, the TTL is only a safety net for
# out-of-band snapshot writes, so it can be generous.
OVERVIEW_CACHE_TTL_SECONDS = float(os.environ.get("OVERVIEW_CACHE_TTL_SECONDS", "300"))
_overview_cache: dict[tuple[str, str], tuple[float, Any, Any, dict[str, Any]]] = {}


def _schedule_valkey(coro_factory) -> None:
    """Fire-and-forget a Valkey L2 coroutine without blocking the caller.

    Used from SYNC call sites (prime_overview_cache, invalidate_overview_cache)
    so their signatures stay unchanged. ``coro_factory`` is a zero-arg callable
    returning a coroutine; it is only invoked when the layer is enabled AND an
    event loop is running, so no coroutine is created (and left un-awaited) when
    Valkey is disabled. Otherwise we drop it (best-effort, never fatal). The L1
    in-process cache remains authoritative regardless.
    """
    if not overview_cache.enabled():
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    try:
        loop.create_task(coro_factory())
    except Exception as exc:  # pragma: no cover - scheduling edge
        logger.debug("overview_cache scheduling degraded (%s)", exc)


def invalidate_overview_cache(project_key: str | None = None, window_label: str | None = None) -> None:
    """Drop cached overview payloads so the next read reflects fresh snapshots.

    Called after every snapshot recompute. With no args, clears everything.
    """
    if project_key is None:
        _overview_cache.clear()
        return
    if window_label is None:
        for key in [k for k in _overview_cache if k[0] == project_key]:
            _overview_cache.pop(key, None)
    else:
        _overview_cache.pop((project_key, window_label), None)
        # Best-effort L2 drop (non-blocking); recompute_snapshot also awaits an
        # explicit invalidate so the DEL is deterministic there.
        _schedule_valkey(lambda: overview_cache.invalidate(project_key, window_label))


def prime_overview_cache(
    project_key: str,
    window_label: str,
    payload: dict[str, Any],
    computed_at: Any = None,
    source_watermark: Any = None,
) -> None:
    """Populate the in-process overview cache with a freshly computed payload.

    Called at the end of a refresh cycle (Phase 0.3 pre-warm) so the first
    dashboard read after a sync is served from memory (~ms) instead of paying a
    Postgres round-trip to reload the snapshot we just wrote. Mirrors the tuple
    shape stored by get_or_compute_overview.
    """
    fresh = payload.get("freshness", {}) or {}
    resolved_at = computed_at or _to_dt(fresh.get("computed_at")) or utc_now()
    resolved_wm = source_watermark if source_watermark is not None else _to_dt(fresh.get("source_watermark"))
    _overview_cache[(project_key, window_label)] = (
        time.monotonic() + OVERVIEW_CACHE_TTL_SECONDS,
        resolved_at,
        resolved_wm,
        payload,
    )
    # Best-effort L2 write-through so peer workers share the pre-warmed snapshot.
    _schedule_valkey(
        lambda: overview_cache.set(project_key, window_label, payload, resolved_at, resolved_wm)
    )


SAFE_SPEND_COLUMNS = {
    "id",
    "request_id",
    "spend",
    "total_tokens",
    "prompt_tokens",
    "completion_tokens",
    "startTime",
    "endTime",
    "model",
    "model_group",
    "custom_llm_provider",
    "metadata",
    "request_tags",
    "cache_hit",
    "cache_key",
    "status",
    "request_duration_ms",
    "session_id",
    "agent_id",
}

SAFE_METADATA_PREFIXES = ("ae.", "aep_", "aep.")
SAFE_METADATA_KEYS = {
    "project",
    "feature",
    "team",
    "agent_name",
    "environment",
    "task_id",
    "iterations",
    "cache_hit",
    "cache_key",
    "usecase",
    "user_segment",
}

# Project keys that are sandbox/demo traffic and must NEVER enter the read-model
# (excluded from every metric/attribution). Two guards drop these rows at
# ``normalize_spend_row``: (1) the reserved ``ae.playground`` marker tag on NEW
# runs (remapped to the "default" bucket rather than dropped — see below), and
# (2) this key denylist for HISTORICAL rows that predate the marker (they still
# live in LiteLLM_SpendLogs, so a full re-sync would otherwise re-ingest them).
# These are dashboard-Playground runs identified by the playground-only usecase
# signature (baseline-run/optimized-run/routing-classify):
#   - bfs-loan-origination     an uploaded ("Upload your agent") workflow
#   - abi                      an uploaded test workflow
# Plus demo/sandbox slugs kept out of the customer-facing dashboard:
#   - aep-assistant, support-copilot,
#     Vehicle-diagnostic, vehicle-diagnostics-peragent
#   - deploy-verify                  (deploy smoke-test traffic)
#   - travel-planning (retired/unrelated internal demo)
#   - claims-processing (dashboard's PLAYGROUND_PROJECT_KEY, see
#     apps/dashboard/lib/register-project.ts -- keep this list in sync with
#     that file's PLAYGROUND_EXCLUDED_PROJECT_KEYS; they drifted once already
#     when the reserved key was renamed and this list wasn't updated to match,
#     which is why insurance-claims-agent's real demo data was collateral
#     damage under the old "insurance-claims" name before this comment. Its
#     project key is now claims-intake -- not reserved by either list. That
#     agent now runs in the scheduled example-agent timer again (see
#     deploy/vm/run-example-agents.sh) since the key collision is resolved.)
# NOTE: "default" is intentionally NOT denylisted — it is the shared bucket for
# genuinely-untagged spend AND internal AEP system-agent traffic (LLMLingua
# compressor fallback, eval-judge, agent-discovery classifier, playground), so
# that cost is visible in cost/projects/optimization views under its own
# agent_name instead of silently disappearing.
# Override/extend via AEP_EXCLUDED_PROJECT_KEYS (comma-separated).
EXCLUDED_PROJECT_KEYS = frozenset(
    k.strip()
    for k in os.environ.get(
        "AEP_EXCLUDED_PROJECT_KEYS",
        "bfs-loan-origination,abi,"
        "aep-assistant,support-copilot,"
        "Vehicle-diagnostic,vehicle-diagnostics-peragent,"
        "deploy-verify,"
        "travel-planning,claims-processing",
    ).split(",")
    if k.strip()
)


@dataclass(frozen=True)
class SyncWatermark:
    start_time: datetime | None
    request_id: str | None


@dataclass(frozen=True)
class NormalizedFact:
    source: str
    source_request_id: str
    project_key: str
    start_time: datetime
    spend_usd: Decimal
    input_tokens: int
    output_tokens: int
    total_tokens: int
    end_time: datetime | None = None
    tenant_id: str | None = None
    project_id: str | None = None
    feature: str | None = None
    team: str | None = None
    agent_name: str | None = None
    environment: str | None = None
    session_id: str | None = None
    task_id: str | None = None
    model: str | None = None
    model_group: str | None = None
    provider: str | None = None
    status: str | None = None
    duration_ms: int | None = None
    cache_hit: bool | None = None
    cache_key: str | None = None
    usecase: str | None = None
    user_segment: str | None = None
    metadata: dict[str, Any] | None = None
    request_tags: dict[str, Any] | None = None


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


# Default: alarm when the newest source spend-log row is older than this. The
# live gateway emits continuously, so a multi-hour gap means we are almost
# certainly reading the wrong / a dead database (the exact failure that froze the
# read-model for 4 days while the sync kept reporting success).
SOURCE_STALE_THRESHOLD_SECONDS = int(os.environ.get("SOURCE_STALE_THRESHOLD_SECONDS", str(6 * 3600)))


def evaluate_source_freshness(
    source_watermark: datetime | None,
    now: datetime | None = None,
    threshold_seconds: int = SOURCE_STALE_THRESHOLD_SECONDS,
) -> dict[str, Any]:
    """Classify how fresh the upstream spend-log source is.

    ``source_watermark`` is MAX("startTime") of the source ``LiteLLM_SpendLogs``
    table (the upstream truth), NOT the sync watermark. Comparing it to the wall
    clock detects a dead/wrong source even when the sync query itself succeeds.

    Returns a JSON-safe dict: source_watermark (iso|None), source_age_seconds
    (int|None), source_stale (bool). A ``None`` watermark (empty source) is
    treated as stale — an empty source is suspicious, not healthy.
    """
    now = now or utc_now()
    if source_watermark is None:
        return {"source_watermark": None, "source_age_seconds": None, "source_stale": True}
    wm = source_watermark if source_watermark.tzinfo else source_watermark.replace(tzinfo=timezone.utc)
    age = max(0, int((now - wm).total_seconds()))
    return {
        "source_watermark": wm.isoformat(),
        "source_age_seconds": age,
        "source_stale": age > threshold_seconds,
    }


def parse_window(window: str | None, from_ts: str | None = None, to_ts: str | None = None) -> tuple[str, datetime, datetime]:
    to_dt = _to_dt(to_ts) if to_ts else utc_now()
    if to_dt is None:
        to_dt = utc_now()
    if from_ts:
        from_dt = _to_dt(from_ts)
        if from_dt is None:
            from_dt = to_dt - timedelta(days=7)
        return window or "custom", from_dt, to_dt

    label = (window or "7d").lower()
    if label == "24h":
        return label, to_dt - timedelta(hours=24), to_dt
    if label == "30d":
        return label, to_dt - timedelta(days=30), to_dt
    if label == "mtd":
        return label, to_dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0), to_dt
    if label == "qtd":
        quarter_start_month = ((to_dt.month - 1) // 3) * 3 + 1
        return label, to_dt.replace(
            month=quarter_start_month, day=1, hour=0, minute=0, second=0, microsecond=0
        ), to_dt
    if label == "ytd":
        return label, to_dt.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0), to_dt
    return "7d", to_dt - timedelta(days=7), to_dt


def _as_dict(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        # parsed may itself be a list of "key:value" tags — recurse.
        return _as_dict(parsed)
    if isinstance(value, list):
        # LiteLLM stores request_tags as a LIST of "key:value" strings
        # (e.g. "ae.project:sdk-agent", "ae.team:solutions"). Parse into a dict,
        # splitting on the first colon so values that contain colons stay intact.
        # Without this the SDK's ae.* attribution tags are silently dropped and
        # every fact falls back to project_key="default".
        out: dict[str, Any] = {}
        for item in value:
            if isinstance(item, str) and ":" in item:
                key, _, val = item.partition(":")
                key = key.strip()
                if key:
                    out.setdefault(key, val.strip())
        return out
    return {}


def _safe_metadata(value: Any) -> dict[str, Any]:
    data = _as_dict(value)
    safe: dict[str, Any] = {}
    for raw_key, item in data.items():
        key = str(raw_key)
        if key not in SAFE_METADATA_KEYS and not key.startswith(SAFE_METADATA_PREFIXES):
            continue
        if isinstance(item, (str, int, float, bool)) or item is None:
            safe[key] = item
        elif isinstance(item, list) and all(isinstance(v, (str, int, float, bool)) or v is None for v in item):
            safe[key] = item
    return safe


def _pick(*values: Any) -> Any:
    for value in values:
        if value not in (None, ""):
            return value
    return None


def _tag(metadata: dict[str, Any], request_tags: dict[str, Any], *names: str) -> Any:
    for name in names:
        for prefix in ("ae.", "aep.", "aep_", ""):
            key = f"{prefix}{name}" if prefix else name
            value = _pick(metadata.get(key), request_tags.get(key))
            if value not in (None, ""):
                return value
    return None


def _to_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return None


def _to_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _to_decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value or "0"))
    except Exception:
        return Decimal("0")


def _to_bool(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        lowered = value.lower()
        if lowered in {"true", "1", "yes"}:
            return True
        if lowered in {"false", "0", "no"}:
            return False
    return None


async def spend_table_columns(session: AsyncSession) -> list[str]:
    result = await session.execute(
        sa.text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = 'LiteLLM_SpendLogs'"
        )
    )
    return [row[0] for row in result.fetchall() if row[0] in SAFE_SPEND_COLUMNS]


async def get_sync_state(session: AsyncSession, source: str = SOURCE) -> SyncWatermark:
    result = await session.execute(
        sa.text(
            "SELECT last_seen_start_time, last_seen_request_id "
            "FROM metrics_sync_state WHERE source = :source"
        ),
        {"source": source},
    )
    row = result.fetchone()
    return SyncWatermark(row[0], row[1]) if row else SyncWatermark(None, None)


async def fetch_litellm_spend_batch(
    session: AsyncSession,
    watermark: SyncWatermark,
    limit: int = 1000,
    cutoff: datetime | None = None,
) -> list[dict[str, Any]]:
    columns = await spend_table_columns(session)
    if "request_id" not in columns or "startTime" not in columns:
        logger.warning("LiteLLM_SpendLogs missing request_id/startTime; sync skipped")
        return []

    # LiteLLM_SpendLogs."startTime" is `timestamp` (naive). Our watermark/cutoff are
    # timezone-aware, so bind naive-UTC values to avoid "can't subtract offset-naive
    # and offset-aware datetimes". The WHERE is assembled from up to two clauses:
    # the keyset cursor (watermark) and the ingestion floor (cutoff).
    params: dict[str, Any] = {"limit": limit}
    clauses: list[str] = []
    if watermark.start_time is not None:
        last_start = watermark.start_time
        if last_start.tzinfo is not None:
            last_start = last_start.astimezone(timezone.utc).replace(tzinfo=None)
        clauses.append(
            "(\"startTime\" > :last_start OR (\"startTime\" = :last_start AND \"request_id\" > :last_request))"
        )
        params["last_start"] = last_start
        params["last_request"] = watermark.request_id or ""
    if cutoff is not None:
        # Ingestion floor: never re-ingest spend older than the consistency
        # checkpoint. This closes the no-watermark FULL-TABLE re-scan after a clear.
        c = cutoff.astimezone(timezone.utc).replace(tzinfo=None) if cutoff.tzinfo is not None else cutoff
        clauses.append("\"startTime\" >= :cutoff")
        params["cutoff"] = c
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""

    select_cols = ", ".join(f'"{column}"' for column in columns)
    result = await session.execute(
        sa.text(
            f'SELECT {select_cols} FROM "LiteLLM_SpendLogs" '
            f'{where} ORDER BY "startTime", "request_id" LIMIT :limit'
        ),
        params,
    )
    return [dict(row) for row in result.mappings().all()]


def normalize_spend_row(row: dict[str, Any]) -> NormalizedFact | None:
    metadata = _safe_metadata(row.get("metadata"))
    request_tags = _safe_metadata(row.get("request_tags"))
    request_id = str(_pick(row.get("request_id"), row.get("id")) or "")
    start_time = _to_dt(row.get("startTime"))
    if not request_id or start_time is None:
        return None

    # Playground/sandbox: dashboard playground runs (built-in demo AND uploaded
    # "Upload your agent" workflows) carry the reserved ``ae.playground`` marker
    # tag. They are NOT customer/tenant traffic, so never let them land under a
    # real project's attribution regardless of the ae.project the run carried —
    # but their spend is still real cost, so remap it into the shared "default"
    # bucket (same bucket as untagged spend and internal system agents) instead
    # of discarding it, so it stays visible under its own agent_name. Marker is
    # set by the dashboard (lib/register-project.ts::PLAYGROUND_MARKER_TAG).
    is_playground = _tag(metadata, request_tags, "playground") not in (None, "")
    is_platform_optimizer = _is_platform_context_optimizer(metadata, request_tags)

    input_tokens = _to_int(row.get("prompt_tokens"))
    output_tokens = _to_int(row.get("completion_tokens"))
    total_tokens = _to_int(row.get("total_tokens")) or input_tokens + output_tokens
    source_project_key = str(_tag(metadata, request_tags, "project") or "default")
    project_key = "default" if (is_playground or is_platform_optimizer) else _PROJECT_KEY_ALIASES.get(source_project_key, source_project_key)

    # Historical playground rows predate the marker above (they still live in
    # LiteLLM_SpendLogs, so a full re-sync would re-ingest them). Drop any row
    # whose project resolves to a denylisted sandbox key so cleaned data stays
    # cleaned. See EXCLUDED_PROJECT_KEYS.
    if not is_playground and project_key in EXCLUDED_PROJECT_KEYS:
        return None

    return NormalizedFact(
        source=SOURCE,
        source_request_id=request_id,
        project_key=project_key,
        start_time=start_time,
        end_time=_to_dt(row.get("endTime")),
        spend_usd=_to_decimal(row.get("spend")),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        feature=_tag(metadata, request_tags, "feature"),
        team="aep-platform" if is_platform_optimizer else _tag(metadata, request_tags, "team"),
        agent_name=_tag(metadata, request_tags, "agent_name", "agent"),
        environment="system" if is_platform_optimizer else _tag(metadata, request_tags, "environment", "env"),
        session_id=_pick(row.get("session_id"), _tag(metadata, request_tags, "session_id")),
        task_id=_tag(metadata, request_tags, "task_id"),
        model=_pick(row.get("model"), metadata.get("ae.model")),
        model_group=row.get("model_group"),
        provider=row.get("custom_llm_provider"),
        status=row.get("status"),
        duration_ms=_to_int(row.get("request_duration_ms")) or None,
        cache_hit=_to_bool(_pick(row.get("cache_hit"), _tag(metadata, request_tags, "cache_hit"))),
        cache_key=_pick(row.get("cache_key"), _tag(metadata, request_tags, "cache_key")),
        usecase=_tag(metadata, request_tags, "usecase"),
        user_segment=_tag(metadata, request_tags, "user_segment"),
        metadata=metadata,
        request_tags=request_tags,
    )


async def resolve_project_ids(session: AsyncSession, project_keys: set[str]) -> dict[str, str]:
    if not project_keys:
        return {}
    result = await session.execute(
        sa.text("SELECT id::text, key FROM projects WHERE key IN :keys").bindparams(
            sa.bindparam("keys", expanding=True)
        ),
        {"keys": sorted(project_keys)},
    )
    return {row[1]: row[0] for row in result.fetchall()}


async def upsert_llm_call_facts(session: AsyncSession, facts: list[NormalizedFact]) -> int:
    if not facts:
        return 0
    project_ids = await resolve_project_ids(session, {fact.project_key for fact in facts})
    rows = []
    for fact in facts:
        data = fact.__dict__.copy()
        data["project_id"] = project_ids.get(fact.project_key)
        data["metadata"] = json.dumps(fact.metadata or {})
        data["request_tags"] = json.dumps(fact.request_tags or {})
        rows.append(data)

    await session.execute(
        sa.text(
            """
            INSERT INTO llm_call_facts (
                source, source_request_id, tenant_id, project_id, project_key,
                feature, team, agent_name, environment, session_id, task_id,
                model, model_group, provider, status, start_time, end_time,
                duration_ms, spend_usd, input_tokens, output_tokens, total_tokens,
                cache_hit, cache_key, usecase, user_segment, metadata, request_tags, ingested_at
            ) VALUES (
                :source, :source_request_id, CAST(:tenant_id AS uuid), CAST(:project_id AS uuid), :project_key,
                :feature, :team, :agent_name, :environment, :session_id, :task_id,
                :model, :model_group, :provider, :status, :start_time, :end_time,
                :duration_ms, :spend_usd, :input_tokens, :output_tokens, :total_tokens,
                :cache_hit, :cache_key, :usecase, :user_segment, CAST(:metadata AS jsonb), CAST(:request_tags AS jsonb), now()
            )
            ON CONFLICT (source, source_request_id) DO UPDATE SET
                project_id = EXCLUDED.project_id,
                project_key = EXCLUDED.project_key,
                feature = EXCLUDED.feature,
                team = EXCLUDED.team,
                agent_name = EXCLUDED.agent_name,
                environment = EXCLUDED.environment,
                session_id = EXCLUDED.session_id,
                task_id = EXCLUDED.task_id,
                model = EXCLUDED.model,
                model_group = EXCLUDED.model_group,
                provider = EXCLUDED.provider,
                status = EXCLUDED.status,
                start_time = EXCLUDED.start_time,
                end_time = EXCLUDED.end_time,
                duration_ms = EXCLUDED.duration_ms,
                spend_usd = EXCLUDED.spend_usd,
                input_tokens = EXCLUDED.input_tokens,
                output_tokens = EXCLUDED.output_tokens,
                total_tokens = EXCLUDED.total_tokens,
                cache_hit = EXCLUDED.cache_hit,
                cache_key = EXCLUDED.cache_key,
                usecase = EXCLUDED.usecase,
                user_segment = EXCLUDED.user_segment,
                metadata = EXCLUDED.metadata,
                request_tags = EXCLUDED.request_tags,
                ingested_at = now()
            """
        ),
        rows,
    )
    return len(rows)


async def update_sync_state(
    session: AsyncSession,
    rows: list[dict[str, Any]],
    rows_processed: int,
    error: str | None = None,
    source: str = SOURCE,
) -> None:
    last_start = None
    last_request = None
    if rows:
        last = rows[-1]
        last_start = _to_dt(last.get("startTime"))
        last_request = str(last.get("request_id") or last.get("id") or "")
    await session.execute(
        sa.text(
            """
            INSERT INTO metrics_sync_state (
                source, last_seen_start_time, last_seen_request_id,
                last_success_at, last_error, rows_processed, updated_at
            ) VALUES (
                :source, :last_seen_start_time, :last_seen_request_id,
                :last_success_at, :last_error, :rows_processed, now()
            )
            ON CONFLICT (source) DO UPDATE SET
                last_seen_start_time = COALESCE(EXCLUDED.last_seen_start_time, metrics_sync_state.last_seen_start_time),
                last_seen_request_id = COALESCE(EXCLUDED.last_seen_request_id, metrics_sync_state.last_seen_request_id),
                last_success_at = COALESCE(EXCLUDED.last_success_at, metrics_sync_state.last_success_at),
                last_error = EXCLUDED.last_error,
                rows_processed = metrics_sync_state.rows_processed + EXCLUDED.rows_processed,
                updated_at = now()
            """
        ),
        {
            "source": source,
            "last_seen_start_time": last_start,
            "last_seen_request_id": last_request,
            "last_success_at": utc_now() if error is None else None,
            "last_error": error,
            "rows_processed": rows_processed,
        },
    )


async def sync_once(session: AsyncSession, limit: int = 1000) -> int:
    import ingest_checkpoint
    cutoff = await ingest_checkpoint.get_ingest_cutoff(session)
    watermark = await get_sync_state(session)
    raw_rows = await fetch_litellm_spend_batch(session, watermark, limit=limit, cutoff=cutoff)
    facts = [fact for row in raw_rows if (fact := normalize_spend_row(row)) is not None]
    count = await upsert_llm_call_facts(session, facts)
    await update_sync_state(session, raw_rows, count)
    await session.commit()
    if facts:
        min_date = min(fact.start_time.date() for fact in facts)
        max_date = max(fact.start_time.date() for fact in facts)
        await recompute_daily_rollups(session, min_date, max_date)
        await session.commit()
    return count


async def recompute_daily_rollups(
    session: AsyncSession,
    from_date: date,
    to_date: date,
    project_key: str | None = None,
) -> None:
    params = {"from_date": from_date, "to_date": to_date, "project_key": project_key}
    project_filter = "AND project_key = :project_key" if project_key else ""
    await session.execute(
        sa.text(
            f"DELETE FROM llm_call_rollups_daily WHERE bucket_date BETWEEN :from_date AND :to_date {project_filter}"
        ),
        params,
    )
    await session.execute(
        sa.text(
            f"""
            INSERT INTO llm_call_rollups_daily (
                bucket_date, project_key, feature, team, agent_name, environment,
                model, provider, call_count, error_count, total_spend_usd,
                input_tokens, output_tokens, total_tokens, cache_hit_count,
                p50_duration_ms, p95_duration_ms, p99_duration_ms, computed_at
            )
            SELECT
                start_time::date AS bucket_date,
                project_key,
                COALESCE(feature, ''),
                COALESCE(team, ''),
                COALESCE(agent_name, ''),
                COALESCE(environment, ''),
                COALESCE(model, ''),
                COALESCE(provider, ''),
                COUNT(*) AS call_count,
                COUNT(*) FILTER (WHERE status ILIKE '%%error%%' OR status ILIKE '%%fail%%') AS error_count,
                COALESCE(SUM(spend_usd), 0) AS total_spend_usd,
                COALESCE(SUM(input_tokens), 0) AS input_tokens,
                COALESCE(SUM(output_tokens), 0) AS output_tokens,
                COALESCE(SUM(total_tokens), 0) AS total_tokens,
                COUNT(*) FILTER (WHERE cache_hit IS TRUE) AS cache_hit_count,
                percentile_cont(0.50) WITHIN GROUP (ORDER BY duration_ms) FILTER (WHERE duration_ms IS NOT NULL)::int,
                percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) FILTER (WHERE duration_ms IS NOT NULL)::int,
                percentile_cont(0.99) WITHIN GROUP (ORDER BY duration_ms) FILTER (WHERE duration_ms IS NOT NULL)::int,
                now()
            FROM llm_call_facts
            WHERE start_time::date BETWEEN :from_date AND :to_date {project_filter}
            GROUP BY 1,2,3,4,5,6,7,8
            """
        ),
        params,
    )


def _money(value: Any) -> float:
    return float(value or 0)


def _pct(part: float, total: float) -> float:
    return (part / total * 100) if total else 0.0


def _empty_overview(project_key: str, window_label: str, from_dt: datetime, to_dt: datetime) -> dict[str, Any]:
    from_iso = from_dt.isoformat()
    to_iso = to_dt.isoformat()
    return {
        "project": project_key,
        "window": window_label,
        "cost_per_task": {
            "project": project_key,
            "feature": "all",
            "window_from": from_iso,
            "window_to": to_iso,
            "cost_per_task_usd": None,
            "total_cost_usd": 0,
            "task_count": 0,
            "truncated": False,
        },
        "trend_series": {"project": project_key, "window_from": from_iso, "window_to": to_iso, "series": []},
        "unit_trend": {
            "project": project_key,
            "feature": "all",
            "window_from": from_iso,
            "window_to": to_iso,
            "classification": "INSUFFICIENT_DATA",
            "cost_per_task_current": None,
            "cost_per_task_previous": None,
            "cost_growth_pct": None,
            "token_usage_current": None,
            "token_usage_previous": None,
            "usage_growth_pct": None,
            "truncated": False,
            "note": "read_model_comparison_not_available",
        },
        "tag_compliance": {
            "project": project_key,
            "window_from": from_iso,
            "window_to": to_iso,
            "total_task_count": 0,
            "tagged_task_count": 0,
            "untagged_task_count": 0,
            "tagged_pct": 0,
            "untagged_pct": 0,
            "total_cost_usd": 0,
            "tagged_cost_usd": 0,
            "dark_spend_usd": 0,
            "dark_spend_pct": 0,
            "by_team": [],
            "by_agent": [],
            "by_environment": [],
            "truncated": False,
        },
        "guardrail_coverage": {
            "project": project_key,
            "window_from": from_iso,
            "window_to": to_iso,
            "agents": [],
            "total_agents": 0,
            "agents_with_breaches": 0,
            "coverage_pct": 100,
            "truncated": False,
        },
        "model_distribution": {"project": project_key, "window_from": from_iso, "window_to": to_iso, "models": []},
        "model_usage_series": {
            "granularity": "day", "buckets": [], "models": [],
            "totals": {"cost": 0.0, "tokens": 0, "calls": 0, "latencyP95": 0.0},
        },
        "token_summary": {
            "project": project_key,
            "window_from": from_iso,
            "window_to": to_iso,
            "total_tokens": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "in_out_ratio": None,
            "truncated": False,
        },
        "tail_risk": {
            "project": project_key,
            "feature": "all",
            "window_from": from_iso,
            "window_to": to_iso,
            "p50_cost_usd": None,
            "p95_cost_usd": None,
            "p99_cost_usd": None,
            "max_cost_usd": None,
            "tail_ratio": None,
            "p99_iterations": None,
            "tail_alert": False,
            "guardrail_alert": False,
            "tail_ratio_threshold": 10,
            "task_count": 0,
            "guardrail_breach_count": 0,
            "truncated": False,
        },
        "compression_stats": {
            "project": project_key,
            "window_from": from_iso,
            "window_to": to_iso,
            "compression_stats": [],
            "total_calls": 0,
            "eligible_calls": 0,
            "compressed_calls": 0,
            "eligibility_pct": 0,
            "compression_coverage_pct": 0,
            "avg_compression_ratio_overall": 0,
            "total_tokens_saved": 0,
            "cache_hit_rate_overall": 0,
            "truncated": False,
            "note": "metadata_unavailable",
        },
        "budgets": [],
        "action_items": {"items": [], "total": 0},
        "tier_auto_distribution": {
            "project": project_key, "total_tier_auto_calls": 0,
            "quality_routed_calls": 0, "fallback_calls": 0, "tiers": [],
            "avg_router_score": None, "truncated": False, "note": None,
        },
        "freshness": {"computed_at": None, "source_watermark": None, "age_seconds": None, "is_stale": False},
    }


async def _overview_action_items(session: AsyncSession, project_key: str) -> dict[str, Any]:
    """Return the compact action-item projection needed by the Overview page.

    The Action Item Engine keeps large evidence, trace, and prompt-preview blobs
    in ``payload``.  Overview only needs a savings estimate and a few display
    fields, so construct the small payload in Postgres instead of transferring
    every source payload into the snapshot.
    """
    project_filter = "" if project_key == "all" else "AND p.key = :project_key"
    rows = (await session.execute(
        sa.text(
            f"""
            SELECT a.id, a.project_id, a.kind, a.est_savings_usd_yr,
                   a.quality_risk, a.status, a.created_at, a.resolved_at,
                   jsonb_build_object(
                     'savings_band', a.payload->'savings_band',
                     'observed_cost_usd', a.payload->'observed_cost_usd',
                     'observed_days', a.payload->'observed_days',
                     'current_model', a.payload->'current_model',
                     'candidate_model', a.payload->'candidate_model',
                     'mean_input_tokens', a.payload->'mean_input_tokens',
                     'mean_output_tokens', a.payload->'mean_output_tokens',
                     'calls_per_day', a.payload->'calls_per_day'
                   ) - 'savings_band' ||
                   CASE WHEN a.payload ? 'savings_band'
                        THEN jsonb_build_object('savings_band', a.payload->'savings_band')
                        ELSE '{{}}'::jsonb END AS payload
            FROM action_items a
            LEFT JOIN projects p ON p.id = a.project_id
            WHERE a.status = 'open' {project_filter}
            ORDER BY a.created_at DESC
            """
        ),
        {"project_key": project_key},
    )).mappings().all()
    items = []
    for row in rows:
        payload = row["payload"] if isinstance(row["payload"], dict) else json.loads(row["payload"] or "{}")
        items.append({
            "id": str(row["id"]),
            "project_id": str(row["project_id"]) if row["project_id"] else None,
            "kind": row["kind"],
            "scope": {},
            "est_savings_usd_yr": _money(row["est_savings_usd_yr"]) if row["est_savings_usd_yr"] is not None else None,
            "quality_risk": row["quality_risk"],
            "status": row["status"],
            "payload": {key: value for key, value in payload.items() if value is not None},
            "created_at": row["created_at"].isoformat() if row["created_at"] else None,
            "resolved_at": row["resolved_at"].isoformat() if row["resolved_at"] else None,
        })
    return {"items": items, "total": len(items)}


async def _tier_auto_distribution_from_facts(
    session: AsyncSession, project_key: str, from_dt: datetime, to_dt: datetime,
) -> dict[str, Any]:
    """Aggregate tier-auto routing from mirrored gateway breadcrumbs.

    This replaces the Overview panel's N-project Langfuse trace scans.  The
    gateway stamps these fields into metadata/request tags before LiteLLM spend
    ingestion, so ``llm_call_facts`` is both complete and cheap to group.
    """
    pf = "" if project_key == "all" else "AND project_key = :project_key"
    rows = (await session.execute(
        sa.text(
            f"""
            WITH calls AS (
              SELECT
                COALESCE(request_tags->>'ae.route_origin', metadata->>'ae_route_origin') AS origin,
                COALESCE(request_tags->>'ae.routed_model', metadata->>'ae_routed_model') AS routed_model,
                COALESCE(request_tags->>'ae.model', metadata->>'ae_model', model) AS resolved_model,
                COALESCE(request_tags->>'ae.router_score', metadata->>'ae_router_score') AS router_score
              FROM llm_call_facts
              WHERE start_time >= :from_dt AND start_time < :to_dt {pf}
                AND COALESCE(status, 'success') <> 'failure'
            ), classified AS (
              SELECT
                CASE
                  WHEN COALESCE(routed_model, '') <> '' THEN routed_model
                  WHEN resolved_model ILIKE '%%gpt-5.6-sol%%' OR resolved_model ILIKE '%%tier-high%%' THEN 'tier-high'
                  WHEN resolved_model ILIKE '%%gpt-5.6-terra%%' OR resolved_model ILIKE '%%tier-mid%%' THEN 'tier-mid'
                  WHEN resolved_model ILIKE '%%gpt-5.6-luna%%' OR resolved_model ILIKE '%%tier-low%%' THEN 'tier-low'
                  ELSE 'fallback'
                END AS tier,
                COALESCE(routed_model, '') <> '' AS quality_routed,
                CASE WHEN router_score ~ '^-?[0-9]+(\\.[0-9]+)?$' THEN router_score::double precision END AS score
              FROM calls WHERE origin = 'tier-auto'
            )
            SELECT tier, COUNT(*) AS call_count,
                   COUNT(*) FILTER (WHERE quality_routed) AS quality_routed_count,
                   AVG(score) FILTER (WHERE quality_routed) AS avg_router_score
            FROM classified GROUP BY tier
            """
        ),
        {"project_key": project_key, "from_dt": from_dt, "to_dt": to_dt},
    )).mappings().all()
    total = sum(int(row["call_count"] or 0) for row in rows)
    quality = sum(int(row["quality_routed_count"] or 0) for row in rows)
    order = {"tier-high": 0, "tier-mid": 1, "tier-low": 2, "fallback": 3}
    tiers = []
    weighted_score = 0.0
    scored = 0
    for row in sorted(rows, key=lambda r: order.get(str(r["tier"]), 99)):
        count = int(row["call_count"] or 0)
        avg = float(row["avg_router_score"] or 0)
        # A tier's average is over routed calls; only those calls contribute to
        # the global average as well.
        routed = int(row["quality_routed_count"] or 0)
        if row["avg_router_score"] is not None:
            weighted_score += avg * routed
            scored += routed
        tiers.append({"tier": row["tier"], "call_count": count,
                      "pct_calls": (100 * count / total) if total else 0,
                      "avg_router_score": avg})
    return {
        "project": project_key, "total_tier_auto_calls": total,
        "quality_routed_calls": quality, "fallback_calls": total - quality,
        "tiers": tiers, "avg_router_score": weighted_score / scored if scored else None,
        "truncated": False,
        "note": "Read from the economics fact mirror; includes all routed calls in the window.",
    }


# Canonical task key -- identical to read_model_metrics._TASK_KEY and the
# attribution/session modules -- so overview-v2 counts TASKS (not LLM calls) and
# its numbers match the standalone cost-per-task / tag-compliance / tail-risk /
# attribution endpoints exactly.
_TASK_KEY_SQL = (
    "COALESCE(NULLIF(request_tags->>'ae.task_id',''), "
    "NULLIF(task_id,''), source_request_id)"
)

# Calls issued by the Action Item Engine to create an optimization suggestion
# are platform overhead. Older deployments inherited the project/team tags of
# the workload they were inspecting, making this cost look like tenant traffic.
# Keep the check deliberately narrow: the agent name alone is not sufficient.
_CONTEXT_OPTIMIZER_AGENT = "aep-context-optimizer"
_CONTEXT_SUGGESTION_OPERATION = "context-suggestion"

# ``claims-intake`` is the successor telemetry key for the existing registered
# insurance project, whose action items and history live under
# ``insurance-claims``. Keep source tags unchanged but report it canonically.
_PROJECT_KEY_ALIASES = {
    "claims-intake": "insurance-claims",
}


def _is_platform_context_optimizer(metadata: dict[str, Any], request_tags: dict[str, Any]) -> bool:
    return (
        _tag(metadata, request_tags, "agent_name", "agent") == _CONTEXT_OPTIMIZER_AGENT
        and _tag(metadata, request_tags, "operation") == _CONTEXT_SUGGESTION_OPERATION
    )

# A LiteLLM failure log records routing metadata but no completed model work.
# Exclude those rows from spend/task/usage analytics; failed-attempt reporting is
# intentionally separate from completed-work KPIs.
_COMPLETED_CALL_SQL = "COALESCE(status, 'success') <> 'failure'"


async def _per_task_facts_summary(
    session: AsyncSession, project_key: str, from_ts: datetime, to_ts: datetime,
) -> dict[str, Any]:
    """Facts-direct per-TASK scalar summary for the overview: distinct task count,
    tagged-task count/cost, and per-TASK cost percentiles (p50/p95/p99/max) + the
    per-task p99 iteration count. Used by both overview compute paths so their
    task-level KPIs are byte-consistent with the standalone endpoints (daily
    rollups store only call_count, which is not a distinct-task count)."""
    pf = "" if project_key == "all" else "AND project_key = :project_key"
    params = {"from_ts": from_ts, "to_ts": to_ts, "project_key": project_key}
    row = (await session.execute(sa.text(
        f"""
        WITH per_task AS (
            SELECT {_TASK_KEY_SQL} AS tk,
                   SUM(spend_usd) AS task_cost,
                   MAX(NULLIF(feature, '')) AS feature,
                   MAX(CASE WHEN (request_tags->>'ae.iterations') ~ '^[0-9]+$'
                            THEN (request_tags->>'ae.iterations')::int END) AS max_iter
            FROM llm_call_facts
            WHERE start_time >= :from_ts AND start_time < :to_ts {pf}
              AND {_COMPLETED_CALL_SQL}
            GROUP BY 1
        )
        SELECT COUNT(*) AS task_count,
               COUNT(*) FILTER (WHERE feature IS NOT NULL) AS tagged_task_count,
               COALESCE(SUM(task_cost), 0) AS total_cost_usd,
               COALESCE(SUM(task_cost) FILTER (WHERE feature IS NOT NULL), 0) AS tagged_cost_usd,
               percentile_cont(0.50) WITHIN GROUP (ORDER BY task_cost) AS p50_cost_usd,
               percentile_cont(0.95) WITHIN GROUP (ORDER BY task_cost) AS p95_cost_usd,
               percentile_cont(0.99) WITHIN GROUP (ORDER BY task_cost) AS p99_cost_usd,
               MAX(task_cost) AS max_cost_usd,
               percentile_cont(0.99) WITHIN GROUP (ORDER BY max_iter)
                   FILTER (WHERE max_iter IS NOT NULL) AS p99_iterations
        FROM per_task
        """
    ), params)).mappings().one()
    return dict(row)


async def compute_overview_payload(
    session: AsyncSession,
    project_key: str,
    window_label: str,
    from_dt: datetime,
    to_dt: datetime,
) -> dict[str, Any]:
    payload = _empty_overview(project_key, window_label, from_dt, to_dt)
    params = {"from_dt": from_dt, "to_dt": to_dt, "project_key": project_key}
    project_filter = "" if project_key == "all" else "AND project_key = :project_key"

    summary = (await session.execute(
        sa.text(
            f"""
            WITH per_task AS (
                SELECT {_TASK_KEY_SQL} AS tk,
                       SUM(spend_usd) AS task_cost,
                       MAX(NULLIF(feature, '')) AS feature
                FROM llm_call_facts
                WHERE start_time >= :from_dt AND start_time < :to_dt {project_filter}
                  AND {_COMPLETED_CALL_SQL}
                GROUP BY 1
            )
            SELECT
                (SELECT COUNT(*) FROM per_task) AS task_count,
                (SELECT COUNT(*) FROM per_task WHERE feature IS NOT NULL) AS tagged_task_count,
                (SELECT COALESCE(SUM(task_cost), 0) FROM per_task) AS total_cost_usd,
                (SELECT COALESCE(SUM(task_cost) FILTER (WHERE feature IS NOT NULL), 0) FROM per_task) AS tagged_cost_usd,
                (SELECT percentile_cont(0.50) WITHIN GROUP (ORDER BY task_cost) FROM per_task) AS p50_cost_usd,
                (SELECT percentile_cont(0.95) WITHIN GROUP (ORDER BY task_cost) FROM per_task) AS p95_cost_usd,
                (SELECT percentile_cont(0.99) WITHIN GROUP (ORDER BY task_cost) FROM per_task) AS p99_cost_usd,
                (SELECT MAX(task_cost) FROM per_task) AS max_cost_usd,
                COUNT(*) AS call_count,
                COALESCE(SUM(input_tokens), 0) AS input_tokens,
                COALESCE(SUM(output_tokens), 0) AS output_tokens,
                COALESCE(SUM(total_tokens), 0) AS total_tokens,
                COUNT(*) FILTER (WHERE cache_hit IS TRUE) AS cache_hit_count,
                MAX(start_time) AS source_watermark
            FROM llm_call_facts
            WHERE start_time >= :from_dt AND start_time < :to_dt {project_filter}
              AND {_COMPLETED_CALL_SQL}
            """
        ),
        params,
    )).mappings().one()

    task_count = int(summary["task_count"] or 0)
    call_count = int(summary["call_count"] or 0)
    total_cost = _money(summary["total_cost_usd"])
    tagged_count = int(summary["tagged_task_count"] or 0)
    tagged_cost = _money(summary["tagged_cost_usd"])
    input_tokens = int(summary["input_tokens"] or 0)
    output_tokens = int(summary["output_tokens"] or 0)
    total_tokens = int(summary["total_tokens"] or 0)
    cache_hit_count = int(summary["cache_hit_count"] or 0)
    p50 = _money(summary["p50_cost_usd"]) if summary["p50_cost_usd"] is not None else None
    p95 = _money(summary["p95_cost_usd"]) if summary["p95_cost_usd"] is not None else None
    p99 = _money(summary["p99_cost_usd"]) if summary["p99_cost_usd"] is not None else None
    max_cost = _money(summary["max_cost_usd"]) if summary["max_cost_usd"] is not None else None
    tail_ratio = (p99 / p50) if p50 and p99 is not None else None
    source_watermark = summary["source_watermark"]

    payload["cost_per_task"].update({
        "cost_per_task_usd": total_cost / task_count if task_count else None,
        "total_cost_usd": total_cost,
        "task_count": task_count,
    })
    payload["token_summary"].update({
        "total_tokens": total_tokens,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "in_out_ratio": (input_tokens / output_tokens) if output_tokens else None,
    })
    payload["tag_compliance"].update({
        "total_task_count": task_count,
        "tagged_task_count": tagged_count,
        "untagged_task_count": task_count - tagged_count,
        "tagged_pct": _pct(tagged_count, task_count),
        "untagged_pct": _pct(task_count - tagged_count, task_count),
        "total_cost_usd": total_cost,
        "tagged_cost_usd": tagged_cost,
        "dark_spend_usd": total_cost - tagged_cost,
        "dark_spend_pct": _pct(total_cost - tagged_cost, total_cost),
    })
    payload["tail_risk"].update({
        "p50_cost_usd": p50,
        "p95_cost_usd": p95,
        "p99_cost_usd": p99,
        "max_cost_usd": max_cost,
        "tail_ratio": tail_ratio,
        "tail_alert": bool(tail_ratio and tail_ratio > 10),
        "task_count": task_count,
    })
    payload["compression_stats"].update({
        "total_calls": call_count,
        "cache_hit_rate_overall": _pct(cache_hit_count, call_count),
    })

    compression_rows = (await session.execute(
        sa.text(
            f"""
            SELECT COALESCE(NULLIF(feature, ''), 'all') AS feature,
                   COUNT(*) AS call_count,
                   -- Compression signal = presence of the tokens-saved metadata key
                   -- (the same keys summed below). Replaces a full-row
                   -- metadata::text/request_tags::text ILIKE '%compression%' seq-scan;
                   -- the request_tags cast was belt-and-braces for the same metadata
                   -- signal and is dropped. Uses ->> IS NOT NULL so the partial index
                   -- predicate (control-plane migration 0016) matches exactly.
                   COUNT(*) FILTER (
                       WHERE metadata->>'aep_compression_tokens_saved' IS NOT NULL
                          OR metadata->>'aep_sys_compression_tokens_saved' IS NOT NULL
                   ) AS compressed_calls,
                   COALESCE(SUM(
                       CASE
                           WHEN (metadata->>'aep_compression_tokens_saved') ~ '^[0-9]+$'
                               THEN (metadata->>'aep_compression_tokens_saved')::bigint
                           WHEN (metadata->>'aep_sys_compression_tokens_saved') ~ '^[0-9]+$'
                               THEN (metadata->>'aep_sys_compression_tokens_saved')::bigint
                           ELSE 0
                       END
                   ), 0) AS tokens_saved,
                   COUNT(*) FILTER (WHERE cache_hit IS TRUE) AS cache_hit_count
            FROM llm_call_facts
            WHERE start_time >= :from_dt AND start_time < :to_dt {project_filter}
              AND {_COMPLETED_CALL_SQL}
            GROUP BY 1 ORDER BY call_count DESC LIMIT 20
            """
        ),
        params,
    )).mappings().all()
    total_compressed = sum(int(row["compressed_calls"] or 0) for row in compression_rows)
    total_tokens_saved = sum(int(row["tokens_saved"] or 0) for row in compression_rows)
    payload["compression_stats"].update({
        "compression_stats": [
            {
                "feature": row["feature"],
                "call_count": int(row["compressed_calls"] or 0),
                "avg_compression_ratio": 0,
                "tokens_saved_total": int(row["tokens_saved"] or 0),
                "avg_latency_ms": 0,
                "cache_hit_rate": _pct(int(row["cache_hit_count"] or 0), int(row["call_count"] or 0)),
            }
            for row in compression_rows
            if int(row["compressed_calls"] or 0) > 0 or int(row["cache_hit_count"] or 0) > 0
        ],
        "eligible_calls": call_count,
        "compressed_calls": total_compressed,
        "eligibility_pct": _pct(call_count, call_count),
        "compression_coverage_pct": _pct(total_compressed, call_count),
        "total_tokens_saved": total_tokens_saved,
        "note": None if total_compressed or total_tokens_saved else "metadata_unavailable",
    })

    trend_rows = (await session.execute(
        sa.text(
            f"""
            SELECT ts::date AS bucket, COUNT(*) AS task_count,
                   COALESCE(SUM(task_cost), 0) AS cost_usd,
                   COALESCE(SUM(task_tokens), 0) AS token_count
            FROM (
                SELECT {_TASK_KEY_SQL} AS tk,
                       SUM(spend_usd) AS task_cost,
                       SUM(total_tokens) AS task_tokens,
                       MIN(start_time) AS ts
                FROM llm_call_facts
                WHERE start_time >= :from_dt AND start_time < :to_dt {project_filter}
                  AND {_COMPLETED_CALL_SQL}
                GROUP BY 1
            ) t
            GROUP BY 1 ORDER BY 1
            """
        ),
        params,
    )).mappings().all()
    payload["trend_series"]["series"] = [
        {
            "date": row["bucket"].isoformat(),
            "cost_usd": _money(row["cost_usd"]),
            "task_count": int(row["task_count"] or 0),
            "token_count": int(row["token_count"] or 0),
        }
        for row in trend_rows
    ]

    model_rows = (await session.execute(
        sa.text(
            f"""
            SELECT COALESCE(NULLIF(model, ''), model_group, provider, 'unknown') AS model,
                   COUNT(*) AS call_count,
                   COALESCE(SUM(spend_usd), 0) AS cost_usd
            FROM llm_call_facts
            WHERE start_time >= :from_dt AND start_time < :to_dt {project_filter}
              AND {_COMPLETED_CALL_SQL}
            GROUP BY 1 ORDER BY cost_usd DESC, call_count DESC LIMIT 20
            """
        ),
        params,
    )).mappings().all()
    payload["model_distribution"]["models"] = [
        {
            "model": row["model"],
            "call_count": int(row["call_count"] or 0),
            "cost_usd": _money(row["cost_usd"]),
            "pct_calls": _pct(int(row["call_count"] or 0), call_count),
        }
        for row in model_rows
    ]

    for dimension, response_key, name_key in [
        ("team", "by_team", "team"),
        ("agent_name", "by_agent", "agent_name"),
        ("environment", "by_environment", "environment"),
    ]:
        rows = (await session.execute(
            sa.text(
                f"""
                WITH per_task AS (
                    SELECT {_TASK_KEY_SQL} AS tk,
                           SUM(spend_usd) AS task_cost,
                           MAX(NULLIF({dimension}, '')) AS dim,
                           MAX(NULLIF(feature, '')) AS feature
                    FROM llm_call_facts
                    WHERE start_time >= :from_dt AND start_time < :to_dt {project_filter}
                      AND {_COMPLETED_CALL_SQL}
                    GROUP BY 1
                )
                SELECT COALESCE(dim, 'unknown') AS value,
                       COUNT(*) AS task_count,
                       COALESCE(SUM(task_cost), 0) AS cost_usd,
                       COUNT(*) FILTER (WHERE feature IS NOT NULL) AS tagged_count
                FROM per_task
                GROUP BY 1 ORDER BY cost_usd DESC LIMIT 20
                """
            ),
            params,
        )).mappings().all()
        items = []
        for row in rows:
            item = {
                name_key: row["value"],
                "cost_usd": _money(row["cost_usd"]),
                "task_count": int(row["task_count"] or 0),
                "pct_of_total": _pct(_money(row["cost_usd"]), total_cost),
            }
            if response_key in {"by_team", "by_agent"}:
                item["tagged_pct"] = _pct(int(row["tagged_count"] or 0), int(row["task_count"] or 0))
            items.append(item)
        payload["tag_compliance"][response_key] = items

    agent_rows = (await session.execute(
        sa.text(
            f"""
            WITH per_task AS (
                SELECT {_TASK_KEY_SQL} AS tk,
                       SUM(spend_usd) AS task_cost,
                       MAX(NULLIF(agent_name, '')) AS agent_name
                FROM llm_call_facts
                WHERE start_time >= :from_dt AND start_time < :to_dt {project_filter}
                  AND {_COMPLETED_CALL_SQL}
                GROUP BY 1
            )
            SELECT COALESCE(agent_name, 'unknown') AS agent_name,
                   COUNT(*) AS task_count,
                   COALESCE(SUM(task_cost), 0) AS cost_usd
            FROM per_task
            GROUP BY 1 ORDER BY cost_usd DESC LIMIT 20
            """
        ),
        params,
    )).mappings().all()
    payload["guardrail_coverage"].update({
        "agents": [
            {
                "agent_name": row["agent_name"],
                "task_count": int(row["task_count"] or 0),
                "cost_usd": _money(row["cost_usd"]),
                "guardrail_breach_count": 0,
                "breach_rate_pct": 0,
                "risk_level": "LOW",
            }
            for row in agent_rows
        ],
        "total_agents": len(agent_rows),
        "agents_with_breaches": 0,
        "coverage_pct": 100,
    })

    computed_at = utc_now()
    payload["freshness"] = {
        "computed_at": computed_at.isoformat(),
        "source_watermark": source_watermark.isoformat() if source_watermark else None,
        "age_seconds": 0,
        "is_stale": False,
    }
    payload["action_items"] = await _overview_action_items(session, project_key)
    payload["tier_auto_distribution"] = await _tier_auto_distribution_from_facts(
        session, project_key, from_dt, to_dt,
    )
    return payload


async def _tail_and_meta_from_facts(
    session: AsyncSession,
    project_key: str,
    from_date: date,
    to_date: date,
) -> dict[str, Any]:
    """The ONLY raw-facts query on the rollup-backed path.

    Daily rollups cannot reproduce per-call spend percentiles, so tail-risk
    (p50/p95/p99/max), the source watermark, and compression token savings
    (which live in per-call metadata) come from a single facts scan.

    The predicate uses a half-open timestamp range (``start_time >= from_ts AND
    start_time < to_ts``) rather than ``start_time::date BETWEEN ...`` so it is
    sargable: the covering indexes from migration 0005 ((start_time) and
    (project_key, start_time) INCLUDE spend_usd) can do a range scan and limit
    heap fetches to just the window instead of scanning the whole table.
    """
    # Half-open [from_ts, to_ts) covering the inclusive calendar-day range.
    from_ts = datetime(from_date.year, from_date.month, from_date.day)
    to_ts = datetime(to_date.year, to_date.month, to_date.day) + timedelta(days=1)
    params = {"from_ts": from_ts, "to_ts": to_ts, "project_key": project_key}
    pf = "" if project_key == "all" else "AND project_key = :project_key"
    row = (await session.execute(
        sa.text(
            f"""
            WITH task_iters AS (
                SELECT
                    COALESCE(request_tags->>'ae.task_id', task_id) AS task_key,
                    MAX(
                        CASE WHEN (request_tags->>'ae.iterations') ~ '^[0-9]+$'
                             THEN (request_tags->>'ae.iterations')::int
                             ELSE NULL END
                    ) AS max_iter
                FROM llm_call_facts
                WHERE start_time >= :from_ts AND start_time < :to_ts {pf}
                  AND COALESCE(request_tags->>'ae.task_id', task_id) IS NOT NULL
                GROUP BY 1
            )
            SELECT
                (SELECT percentile_cont(0.50) WITHIN GROUP (ORDER BY spend_usd)
                 FROM llm_call_facts
                 WHERE start_time >= :from_ts AND start_time < :to_ts {pf}) AS p50_cost_usd,
                (SELECT percentile_cont(0.95) WITHIN GROUP (ORDER BY spend_usd)
                 FROM llm_call_facts
                 WHERE start_time >= :from_ts AND start_time < :to_ts {pf}) AS p95_cost_usd,
                (SELECT percentile_cont(0.99) WITHIN GROUP (ORDER BY spend_usd)
                 FROM llm_call_facts
                 WHERE start_time >= :from_ts AND start_time < :to_ts {pf}) AS p99_cost_usd,
                (SELECT MAX(spend_usd) FROM llm_call_facts
                 WHERE start_time >= :from_ts AND start_time < :to_ts {pf}) AS max_cost_usd,
                (SELECT MAX(start_time) FROM llm_call_facts
                 WHERE start_time >= :from_ts AND start_time < :to_ts {pf}) AS source_watermark,
                (SELECT COALESCE(SUM(
                    CASE
                        WHEN (metadata->>'aep_compression_tokens_saved') ~ '^[0-9]+$'
                            THEN (metadata->>'aep_compression_tokens_saved')::bigint
                        WHEN (metadata->>'aep_sys_compression_tokens_saved') ~ '^[0-9]+$'
                            THEN (metadata->>'aep_sys_compression_tokens_saved')::bigint
                        ELSE 0
                    END
                ), 0) FROM llm_call_facts
                WHERE start_time >= :from_ts AND start_time < :to_ts {pf}) AS tokens_saved,
                (SELECT COUNT(*) FILTER (
                    WHERE metadata::text ILIKE '%%compression%%'
                       OR request_tags::text ILIKE '%%compression%%'
                ) FROM llm_call_facts
                WHERE start_time >= :from_ts AND start_time < :to_ts {pf}) AS compressed_calls,
                (SELECT percentile_cont(0.99) WITHIN GROUP (ORDER BY max_iter)
                 FILTER (WHERE max_iter IS NOT NULL)
                 FROM task_iters) AS p99_iterations
            FROM (SELECT 1) AS _dummy
            """
        ),
        params,
    )).mappings().one()
    return dict(row)


async def compute_overview_from_rollups(
    session: AsyncSession,
    project_key: str,
    window_label: str,
    from_dt: datetime,
    to_dt: datetime,
) -> dict[str, Any]:
    """Build the overview payload from ``llm_call_rollups_daily`` (pre-aggregated).

    Reads daily rollups for counts, spend, tokens, cache, trend, model
    distribution, and team/agent/environment breakdowns. The only raw-facts
    access is one bounded percentile/metadata query (_tail_and_meta_from_facts).
    Windows are day-granular (the dashboard means "last N days").
    """
    payload = _empty_overview(project_key, window_label, from_dt, to_dt)
    from_date = from_dt.date()
    to_date = to_dt.date()
    params = {"from_date": from_date, "to_date": to_date, "project_key": project_key}
    pf = "" if project_key == "all" else "AND project_key = :project_key"

    # 1. Summary totals from rollups.
    summary = (await session.execute(
        sa.text(
            f"""
            SELECT
                COALESCE(SUM(call_count), 0) AS task_count,
                COALESCE(SUM(total_spend_usd), 0) AS total_cost_usd,
                COALESCE(SUM(input_tokens), 0) AS input_tokens,
                COALESCE(SUM(output_tokens), 0) AS output_tokens,
                COALESCE(SUM(total_tokens), 0) AS total_tokens,
                COALESCE(SUM(cache_hit_count), 0) AS cache_hit_count,
                COALESCE(SUM(call_count) FILTER (WHERE feature <> ''), 0) AS tagged_task_count,
                COALESCE(SUM(total_spend_usd) FILTER (WHERE feature <> ''), 0) AS tagged_cost_usd
            FROM llm_call_rollups_daily
            WHERE bucket_date BETWEEN :from_date AND :to_date {pf}
            """
        ),
        params,
    )).mappings().one()

    tagged_cost = _money(summary["tagged_cost_usd"])
    input_tokens = int(summary["input_tokens"] or 0)
    output_tokens = int(summary["output_tokens"] or 0)
    total_tokens = int(summary["total_tokens"] or 0)
    cache_hit_count = int(summary["cache_hit_count"] or 0)
    _ft, _tt = from_dt, to_dt

    # Model distribution AND the time-bucketed Model Usage chart series both come
    # from this ONE query, grouped by (bucket, model). Two separate SELECTs against
    # llm_call_facts with the identical WHERE clause but no shared snapshot could
    # observe different rows if a Sync inserts data between them (READ COMMITTED
    # has no cross-statement consistency) -- collapsing the flat model_distribution
    # totals out of this same result set instead of re-querying makes the KPI total
    # and the Model Usage chart total the same row set by construction, not by luck.
    _gran = "hour" if (to_dt - from_dt).total_seconds() / 3600.0 <= 48 else "day"
    _bucket_rows = (await session.execute(
        sa.text(
            f"""
            SELECT date_trunc(:gran, start_time) AS bucket,
                   COALESCE(NULLIF(model, ''), NULLIF(model_group, ''), NULLIF(provider, ''), 'unknown') AS model,
                   SUM(spend_usd) AS cost,
                   SUM(total_tokens) AS tokens,
                   COUNT(*) AS calls,
                   percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms)
                       FILTER (WHERE duration_ms IS NOT NULL) AS p95
            FROM llm_call_facts
            WHERE start_time >= :from_ts AND start_time < :to_ts {pf}
              AND {_COMPLETED_CALL_SQL}
            GROUP BY 1, 2
            """
        ),
        {"from_ts": _ft, "to_ts": _tt, "project_key": project_key, "gran": _gran},
    )).mappings().all()

    _flat_by_model: dict[str, dict[str, float]] = {}
    for _row in _bucket_rows:
        _m = str(_row["model"])
        _e = _flat_by_model.setdefault(_m, {"call_count": 0, "cost_usd": 0.0})
        _e["call_count"] += int(_row["calls"] or 0)
        _e["cost_usd"] += _money(_row["cost"] or 0)
    model_rows = sorted(
        ({"model": m, **v} for m, v in _flat_by_model.items()),
        key=lambda r: (-r["cost_usd"], -r["call_count"]),
    )
    call_count = sum(int(row["call_count"] or 0) for row in model_rows)
    total_cost = sum(_money(row["cost_usd"]) for row in model_rows)
    _MODEL_DIST_TOP_N = 20
    _model_top = model_rows[:_MODEL_DIST_TOP_N]
    _model_tail = model_rows[_MODEL_DIST_TOP_N:]
    _models = [
        {
            "model": row["model"],
            "call_count": int(row["call_count"] or 0),
            "cost_usd": _money(row["cost_usd"]),
            "pct_calls": _pct(int(row["call_count"] or 0), call_count),
        }
        for row in _model_top
    ]
    if _model_tail:
        _other_call_count = sum(int(row["call_count"] or 0) for row in _model_tail)
        _other_cost = sum(_money(row["cost_usd"]) for row in _model_tail)
        _models.append({
            "model": "Other",
            "call_count": _other_call_count,
            "cost_usd": _other_cost,
            "pct_calls": _pct(_other_call_count, call_count),
        })
    payload["model_distribution"]["models"] = _models

    # Distinct-TASK counts + per-task cost percentiles from a facts-direct per-task
    # summary (daily rollups store only call_count, never a distinct-task count), so
    # overview-v2 counts TASKS -- consistent with the standalone / attribution endpoints.
    # total_cost/call_count are NOT taken from here -- they come from the model
    # distribution query above so the KPI total and the Model Usage total are
    # always the exact same number by construction.
    tsum = await _per_task_facts_summary(session, project_key, from_dt, to_dt)
    task_count = int(tsum["task_count"] or 0)
    tagged_count = int(tsum["tagged_task_count"] or 0)
    p50 = _money(tsum["p50_cost_usd"]) if tsum["p50_cost_usd"] is not None else None
    p95 = _money(tsum["p95_cost_usd"]) if tsum["p95_cost_usd"] is not None else None
    p99 = _money(tsum["p99_cost_usd"]) if tsum["p99_cost_usd"] is not None else None
    max_cost = _money(tsum["max_cost_usd"]) if tsum["max_cost_usd"] is not None else None
    tail_ratio = (p99 / p50) if p50 and p99 is not None else None
    p99_iter_raw = tsum.get("p99_iterations")
    p99_iterations = int(p99_iter_raw) if p99_iter_raw is not None else None

    # Watermark + compression metadata (tokens-saved / compressed-calls) still come
    # from the single facts meta query.
    meta = await _tail_and_meta_from_facts(session, project_key, from_date, to_date)
    source_watermark = meta["source_watermark"]
    total_tokens_saved = int(meta["tokens_saved"] or 0)
    total_compressed = int(meta["compressed_calls"] or 0)

    payload["cost_per_task"].update({
        "cost_per_task_usd": total_cost / task_count if task_count else None,
        "total_cost_usd": total_cost,
        "task_count": task_count,
    })
    payload["token_summary"].update({
        "total_tokens": total_tokens,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "in_out_ratio": (input_tokens / output_tokens) if output_tokens else None,
    })
    payload["tag_compliance"].update({
        "total_task_count": task_count,
        "tagged_task_count": tagged_count,
        "untagged_task_count": task_count - tagged_count,
        "tagged_pct": _pct(tagged_count, task_count),
        "untagged_pct": _pct(task_count - tagged_count, task_count),
        "total_cost_usd": total_cost,
        "tagged_cost_usd": tagged_cost,
        "dark_spend_usd": total_cost - tagged_cost,
        "dark_spend_pct": _pct(total_cost - tagged_cost, total_cost),
    })
    payload["tail_risk"].update({
        "p50_cost_usd": p50,
        "p95_cost_usd": p95,
        "p99_cost_usd": p99,
        "max_cost_usd": max_cost,
        "tail_ratio": tail_ratio,
        "tail_alert": bool(tail_ratio and tail_ratio > 10),
        "task_count": task_count,
        "p99_iterations": p99_iterations,
    })
    payload["compression_stats"].update({
        "total_calls": call_count,
        "cache_hit_rate_overall": _pct(cache_hit_count, call_count),
        "eligible_calls": call_count,
        "compressed_calls": total_compressed,
        "eligibility_pct": _pct(call_count, call_count),
        "compression_coverage_pct": _pct(total_compressed, call_count),
        "total_tokens_saved": total_tokens_saved,
        "note": None if total_compressed or total_tokens_saved else "metadata_unavailable",
    })

    # 3. Compression per-feature breakdown from rollups (cache rate).
    comp_rows = (await session.execute(
        sa.text(
            f"""
            SELECT COALESCE(NULLIF(feature, ''), 'all') AS feature,
                   COALESCE(SUM(call_count), 0) AS call_count,
                   COALESCE(SUM(cache_hit_count), 0) AS cache_hit_count
            FROM llm_call_rollups_daily
            WHERE bucket_date BETWEEN :from_date AND :to_date {pf}
            GROUP BY 1 ORDER BY call_count DESC LIMIT 20
            """
        ),
        params,
    )).mappings().all()
    payload["compression_stats"]["compression_stats"] = [
        {
            "feature": row["feature"],
            "call_count": int(row["call_count"] or 0),
            "avg_compression_ratio": 0,
            "tokens_saved_total": 0,
            "avg_latency_ms": 0,
            "cache_hit_rate": _pct(int(row["cache_hit_count"] or 0), int(row["call_count"] or 0)),
        }
        for row in comp_rows
        if int(row["cache_hit_count"] or 0) > 0
    ]

    # 4. Trend series from rollups (per day).
    trend_rows = (await session.execute(
        sa.text(
            f"""
            SELECT ts::date AS bucket, COUNT(*) AS task_count,
                   COALESCE(SUM(task_cost), 0) AS cost_usd,
                   COALESCE(SUM(task_tokens), 0) AS token_count
            FROM (
                SELECT {_TASK_KEY_SQL} AS tk, SUM(spend_usd) AS task_cost,
                       SUM(total_tokens) AS task_tokens, MIN(start_time) AS ts
                FROM llm_call_facts
                WHERE start_time >= :from_ts AND start_time < :to_ts {pf}
                GROUP BY 1
            ) t
            GROUP BY 1 ORDER BY 1
            """
        ),
        {"from_ts": _ft, "to_ts": _tt, "project_key": project_key},
    )).mappings().all()
    payload["trend_series"]["series"] = [
        {
            "date": row["bucket"].isoformat(),
            "cost_usd": _money(row["cost_usd"]),
            "task_count": int(row["task_count"] or 0),
            "token_count": int(row["token_count"] or 0),
        }
        for row in trend_rows
    ]

    # 5b. Time-bucketed per-model series for the Model Usage chart, reusing the
    # _bucket_rows already fetched above (same query that fed model_distribution).
    _pm_rows = (await session.execute(
        sa.text(
            f"""
            SELECT COALESCE(NULLIF(model, ''), NULLIF(model_group, ''), NULLIF(provider, ''), 'unknown') AS model,
                   percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) AS p95
            FROM llm_call_facts
            WHERE start_time >= :from_ts AND start_time < :to_ts {pf} AND duration_ms IS NOT NULL
            GROUP BY 1
            """
        ),
        {"from_ts": _ft, "to_ts": _tt, "project_key": project_key},
    )).mappings().all()
    _grand_p95_row = (await session.execute(
        sa.text(
            f"""
            SELECT percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) AS p95
            FROM llm_call_facts
            WHERE start_time >= :from_ts AND start_time < :to_ts {pf} AND duration_ms IS NOT NULL
            """
        ),
        {"from_ts": _ft, "to_ts": _tt, "project_key": project_key},
    )).mappings().first()

    _p95_by_model = {r["model"]: float(r["p95"]) for r in _pm_rows if r["p95"] is not None}
    _grand_p95 = float(_grand_p95_row["p95"]) if _grand_p95_row and _grand_p95_row["p95"] is not None else 0.0

    _by_model_series: dict[str, dict] = {}
    _bucket_labels: set = set()
    for row in _bucket_rows:
        _bucket = row["bucket"]
        _label = _bucket.date().isoformat() if _gran == "day" else _bucket.isoformat()
        _bucket_labels.add(_label)
        _model_name = str(row["model"])
        _cost = float(row["cost"] or 0)
        _tokens = float(row["tokens"] or 0)
        _calls = float(row["calls"] or 0)
        _lat = float(row["p95"]) if row["p95"] is not None else 0.0
        _entry = _by_model_series.setdefault(
            _model_name, {"model": _model_name, "cost": 0.0, "tokens": 0.0, "calls": 0.0, "series": {}},
        )
        _entry["cost"] += _cost
        _entry["tokens"] += _tokens
        _entry["calls"] += _calls
        _entry["series"][_label] = {"ts": _label, "cost": _cost, "tokens": _tokens, "calls": _calls, "latencyP95": _lat}

    _ordered_buckets = sorted(_bucket_labels)
    _usage_models = []
    for _entry in sorted(_by_model_series.values(), key=lambda x: x["cost"], reverse=True):
        _empty_pt = {"ts": "", "cost": 0.0, "tokens": 0.0, "calls": 0.0, "latencyP95": 0.0}
        _usage_models.append({
            "model": _entry["model"],
            # Keep source precision in the payload.  The UI owns presentation
            # rounding; rounding here made the chart's canonical total diverge
            # from the Total Spend KPI for sub-cent windows.
            "cost": _entry["cost"],
            "tokens": int(_entry["tokens"]),
            "calls": int(_entry["calls"]),
            "latencyP95": round(float(_p95_by_model.get(_entry["model"], 0.0)), 2),
            "series": [_entry["series"].get(b, {**_empty_pt, "ts": b}) for b in _ordered_buckets],
        })
    payload["model_usage_series"] = {
        "granularity": _gran,
        "buckets": _ordered_buckets,
        "models": _usage_models,
        # cost/calls pinned to total_cost/call_count, which are themselves derived
        # from this same _bucket_rows result set (see model_distribution above) --
        # one query feeds both numbers, so they can't drift apart.
        "totals": {
            "cost": total_cost,
            "tokens": int(sum(m["tokens"] for m in _usage_models)),
            "calls": call_count,
            "latencyP95": round(_grand_p95, 2),
        },
    }

    # Embed the compact Action Item Engine projection in the overview snapshot.
    # Full evidence stays on the detail endpoint and is never shipped on page load.
    payload["action_items"] = await _overview_action_items(session, project_key)
    payload["tier_auto_distribution"] = await _tier_auto_distribution_from_facts(
        session, project_key, from_dt, to_dt,
    )

    # 6. Team / agent / environment breakdowns -- facts-direct per-TASK counts
    #    (rollups only hold call_count), rollup-consistent cost via SUM(task_cost).
    for dimension, response_key, name_key in [
        ("team", "by_team", "team"),
        ("agent_name", "by_agent", "agent_name"),
        ("environment", "by_environment", "environment"),
    ]:
        rows = (await session.execute(
            sa.text(
                f"""
                WITH per_task AS (
                    SELECT {_TASK_KEY_SQL} AS tk, SUM(spend_usd) AS task_cost,
                           MAX(NULLIF({dimension}, '')) AS dim,
                           MAX(NULLIF(feature, '')) AS feature
                    FROM llm_call_facts
                    WHERE start_time >= :from_ts AND start_time < :to_ts {pf}
                      AND {_COMPLETED_CALL_SQL}
                    GROUP BY 1
                )
                SELECT COALESCE(dim, 'unknown') AS value,
                       COUNT(*) AS task_count,
                       COALESCE(SUM(task_cost), 0) AS cost_usd,
                       COUNT(*) FILTER (WHERE feature IS NOT NULL) AS tagged_count
                FROM per_task
                GROUP BY 1 ORDER BY cost_usd DESC
                """
            ),
            {"from_ts": _ft, "to_ts": _tt, "project_key": project_key},
        )).mappings().all()
        top_rows, tail_rows = rows[:_MODEL_DIST_TOP_N], rows[_MODEL_DIST_TOP_N:]
        items = []
        for row in top_rows:
            item = {
                name_key: row["value"],
                "cost_usd": _money(row["cost_usd"]),
                "task_count": int(row["task_count"] or 0),
                "pct_of_total": _pct(_money(row["cost_usd"]), total_cost),
            }
            if response_key in {"by_team", "by_agent"}:
                item["tagged_pct"] = _pct(int(row["tagged_count"] or 0), int(row["task_count"] or 0))
            items.append(item)
        if tail_rows:
            other_task_count = sum(int(row["task_count"] or 0) for row in tail_rows)
            other_cost = sum(_money(row["cost_usd"]) for row in tail_rows)
            other_tagged = sum(int(row["tagged_count"] or 0) for row in tail_rows)
            other_item = {
                name_key: "Other",
                "cost_usd": other_cost,
                "task_count": other_task_count,
                "pct_of_total": _pct(other_cost, total_cost),
            }
            if response_key in {"by_team", "by_agent"}:
                other_item["tagged_pct"] = _pct(other_tagged, other_task_count)
            items.append(other_item)
        payload["tag_compliance"][response_key] = items

    # 7. Guardrail coverage agent list -- facts-direct per-TASK counts.
    agent_rows = (await session.execute(
        sa.text(
            f"""
            WITH per_task AS (
                SELECT {_TASK_KEY_SQL} AS tk, SUM(spend_usd) AS task_cost,
                       MAX(NULLIF(agent_name, '')) AS agent_name
                FROM llm_call_facts
                WHERE start_time >= :from_ts AND start_time < :to_ts {pf}
                  AND {_COMPLETED_CALL_SQL}
                GROUP BY 1
            )
            SELECT COALESCE(agent_name, 'unknown') AS agent_name,
                   COUNT(*) AS task_count,
                   COALESCE(SUM(task_cost), 0) AS cost_usd
            FROM per_task
            GROUP BY 1 ORDER BY cost_usd DESC
            """
        ),
        {"from_ts": _ft, "to_ts": _tt, "project_key": project_key},
    )).mappings().all()
    _agent_top, _agent_tail = agent_rows[:_MODEL_DIST_TOP_N], agent_rows[_MODEL_DIST_TOP_N:]
    if _agent_tail:
        _agent_top = [
            *_agent_top,
            {
                "agent_name": "Other",
                "task_count": sum(int(row["task_count"] or 0) for row in _agent_tail),
                "cost_usd": sum(_money(row["cost_usd"]) for row in _agent_tail),
            },
        ]
    agent_rows = _agent_top
    payload["guardrail_coverage"].update({
        "agents": [
            {
                "agent_name": row["agent_name"],
                "task_count": int(row["task_count"] or 0),
                "cost_usd": _money(row["cost_usd"]),
                "guardrail_breach_count": 0,
                "breach_rate_pct": 0,
                "risk_level": "LOW",
            }
            for row in agent_rows
        ],
        "total_agents": len(agent_rows),
        "agents_with_breaches": 0,
        "coverage_pct": 100,
    })

    payload["freshness"] = {
        "computed_at": utc_now().isoformat(),
        "source_watermark": source_watermark.isoformat() if source_watermark else None,
        "age_seconds": 0,
        "is_stale": False,
    }
    return payload


async def _compute_overview(
    session: AsyncSession,
    project_key: str,
    window_label: str,
    from_dt: datetime,
    to_dt: datetime,
) -> dict[str, Any]:
    """Dispatch overview compute by OVERVIEW_COMPUTE_SOURCE.

    'rollups' (default): fast, reads pre-aggregated daily rollups + one facts
        percentile query.
    'facts': legacy path that scans raw facts for everything (kept one release
        for parity comparison).
    """
    source = os.environ.get("OVERVIEW_COMPUTE_SOURCE", "rollups").strip().lower()
    if source == "facts":
        return await compute_overview_payload(session, project_key, window_label, from_dt, to_dt)
    return await compute_overview_from_rollups(session, project_key, window_label, from_dt, to_dt)


async def recompute_snapshot(
    session: AsyncSession,
    project_key: str,
    window_label: str,
    from_dt: datetime,
    to_dt: datetime,
) -> dict[str, Any]:
    """Always compute the overview payload and upsert the snapshot row.

    Used by the daily refresh job, the manual Sync endpoint, and the on-miss
    path of get_or_compute_overview(). Commits the snapshot.
    """
    payload = await _compute_overview(session, project_key, window_label, from_dt, to_dt)
    source_watermark = payload.get("freshness", {}).get("source_watermark")
    await session.execute(
        sa.text(
            """
            INSERT INTO overview_metric_snapshots (
                project_key, "window", window_from, window_to, payload,
                computed_at, source_watermark, is_stale
            ) VALUES (
                :project_key, :window, :window_from, :window_to, CAST(:payload AS jsonb),
                now(), :source_watermark, false
            )
            ON CONFLICT (project_key, "window") DO UPDATE SET
                window_from = EXCLUDED.window_from,
                window_to = EXCLUDED.window_to,
                payload = EXCLUDED.payload,
                computed_at = now(),
                source_watermark = EXCLUDED.source_watermark,
                is_stale = false
            """
        ),
        {
            "project_key": project_key,
            "window": window_label,
            "window_from": from_dt,
            "window_to": to_dt,
            "payload": json.dumps(payload),
            "source_watermark": _to_dt(source_watermark),
        },
    )
    await session.commit()
    # New snapshot persisted — drop the cached copy so the next read reflects it.
    invalidate_overview_cache(project_key, window_label)
    # Deterministic L2 drop: recompute runs inside an event loop, so await the
    # Valkey invalidate directly (in addition to the best-effort schedule above).
    await overview_cache.invalidate(project_key, window_label)
    return payload


async def get_or_compute_overview(
    session: AsyncSession,
    project_key: str,
    window_label: str,
    from_dt: datetime,
    to_dt: datetime,
) -> dict[str, Any]:
    """Serve the existing snapshot as-is (any age). Compute once only on a true miss.

    Freshness is governed by the daily refresh job + manual Sync button, not by
    reads. `is_stale` flags old data for the UI (age > OVERVIEW_TTL_SECONDS) but
    never triggers a recompute on the read path — that keeps reads a pure,
    fast primary-key lookup and gives every viewer the same numbers between syncs.
    """
    # Fast path: serve from the in-process cache (skips the Azure PG round-trip).
    import ingest_checkpoint
    _cutoff = await ingest_checkpoint.get_ingest_cutoff(session)

    def _servable(computed_at: Any) -> bool:
        """A snapshot computed BEFORE the ingestion cutoff was derived from
        pre-clear facts; never serve it (recompute instead) so overview-v2 stays
        consistent with a cleared mirror. Applies to all three cache layers."""
        if _cutoff is None:
            return True
        if computed_at is None:
            return False
        ca = computed_at if computed_at.tzinfo else computed_at.replace(tzinfo=timezone.utc)
        return ca >= _cutoff

    def _bounds_match(payload: dict[str, Any]) -> bool:
        """Named rolling windows (7d/30d/mtd/...) are keyed by window_label alone
        and recomputed wall-clock-relative on every call, so a byte-exact
        from_dt/to_dt match would fail on virtually every request (the
        snapshot's bounds are always a few seconds/minutes older than the
        request's) and this endpoint would never serve real data. Only
        'custom' windows (explicit from_ts/to_ts query params) need an exact
        bounds check, since two different custom ranges could otherwise
        collide on the same cache slot.
        """
        if window_label != "custom":
            return True
        cpt = payload.get("cost_per_task") or {}
        return (
            cpt.get("window_from") == from_dt.isoformat()
            and cpt.get("window_to") == to_dt.isoformat()
        )

    cache_key = (project_key, window_label)
    cached = _overview_cache.get(cache_key)
    if (
        cached is not None
        and cached[0] > time.monotonic()
        and _servable(cached[1])
        and _bounds_match(cached[3])
    ):
        _, computed_at, source_watermark, payload = cached
        return _with_freshness(payload, computed_at, source_watermark)

    # L2 read-through: shared Valkey may hold a warm snapshot even when this
    # worker's L1 is cold. On hit, seed L1 (same tuple/TTL) and short-circuit
    # the Postgres round-trip entirely.
    l2 = await overview_cache.get(project_key, window_label)
    if l2 is not None and _servable(l2[1]) and _bounds_match(l2[0]):
        payload, computed_at, source_watermark = l2
        _overview_cache[cache_key] = (
            time.monotonic() + OVERVIEW_CACHE_TTL_SECONDS,
            computed_at,
            source_watermark,
            payload,
        )
        return _with_freshness(payload, computed_at, source_watermark)

    result = await session.execute(
        sa.text(
            """
            SELECT payload, computed_at, source_watermark,
                   EXTRACT(EPOCH FROM (now() - computed_at)) AS age_seconds
            FROM overview_metric_snapshots
            WHERE project_key = :project_key AND "window" = :window
            """
        ),
        {"project_key": project_key, "window": window_label},
    )
    row = result.fetchone()
    if row and _servable(row[1]) and _bounds_match(row[0]):
        payload = row[0]
        computed_at = row[1]
        source_watermark = row[2]
        _overview_cache[cache_key] = (
            time.monotonic() + OVERVIEW_CACHE_TTL_SECONDS,
            computed_at,
            source_watermark,
            payload,
        )
        # L2 write-through so peer workers can serve this snapshot from Valkey.
        await overview_cache.set(project_key, window_label, payload, computed_at, source_watermark)
        return _with_freshness(payload, computed_at, source_watermark)

    # Reads must never synchronously rebuild a snapshot. Refresh/Sync owns the
    # expensive computation; rebuilding here can exceed the dashboard proxy
    # timeout and blocks the serving pool. A missing snapshot is represented as
    # an empty, explicitly stale payload until the next refresh completes.
    payload = _empty_overview(project_key, window_label, from_dt, to_dt)
    payload["freshness"].update({
        "computed_at": None,
        "source_watermark": None,
        "age_seconds": None,
        "is_stale": True,
        "note": "snapshot_pending_refresh",
    })
    return payload


def _with_freshness(payload: dict[str, Any], computed_at: Any, source_watermark: Any) -> dict[str, Any]:
    """Return the payload with a freshly-derived freshness block.

    Age is recomputed against the wall clock on every serve so the cached
    payload never reports a frozen "age_seconds".
    """
    if computed_at is not None:
        now = datetime.now(timezone.utc)
        ca = computed_at if computed_at.tzinfo else computed_at.replace(tzinfo=timezone.utc)
        age = max(0.0, (now - ca).total_seconds())
    else:
        age = 0.0
    payload["freshness"] = {
        "computed_at": computed_at.isoformat() if computed_at else None,
        "source_watermark": source_watermark.isoformat() if source_watermark else None,
        "age_seconds": age,
        "is_stale": age > OVERVIEW_TTL_SECONDS,
    }
    return payload


async def run_sync_once(limit: int = 1000) -> int:
    database.create_engine()
    maker = database.get_bg_session_maker()
    if maker is None:
        raise RuntimeError("DATABASE_URL is required for metrics sync")
    async with maker() as session:
        return await sync_once(session, limit=limit)


def _build_langfuse_client():
    """Construct an AsyncLangfuseAPI client from env, or None if creds absent.

    Mirrors the construction in main.py's lifespan, INCLUDING the truststore SSL
    context so outbound HTTPS to Langfuse verifies against the OS/corporate trust
    store (a plain httpx client fails cert verification behind a corporate proxy).
    Returns None (rather than raising) when LANGFUSE_PUBLIC_KEY/SECRET_KEY are
    unset so the scores sync can degrade gracefully.
    """
    public_key = os.environ.get("LANGFUSE_PUBLIC_KEY")
    secret_key = os.environ.get("LANGFUSE_SECRET_KEY")
    if not public_key or not secret_key:
        return None
    import httpx
    from langfuse.api import AsyncLangfuseAPI

    # Same SSL setup as main.py: prefer a truststore-backed context (OS trust
    # store), fall back to httpx default verification if truststore is absent.
    try:
        import ssl as _ssl
        import truststore
        _verify: Any = truststore.SSLContext(_ssl.PROTOCOL_TLS_CLIENT)
    except Exception:
        _verify = True

    return AsyncLangfuseAPI(
        base_url=os.environ.get("LANGFUSE_HOST", "https://cloud.langfuse.com"),
        username=public_key,
        password=secret_key,
        x_langfuse_public_key=public_key,
        httpx_client=httpx.AsyncClient(verify=_verify, timeout=30.0),
    )


async def sync_scores_once(session: AsyncSession, limit: int = 1000, client: Any = None) -> int:
    """Poll Langfuse scores into the langfuse_scores mirror (SSoT).

    Idempotent: re-scans a bounded lookback window on each call and upserts on
    (source, source_score_id), so score-ingestion lag is absorbed without
    double-writing. Returns the number of score rows upserted.
    """
    wm = await get_sync_state(session, source=SCORES_SOURCE)
    if wm.start_time is not None:
        from_ts = wm.start_time - timedelta(hours=SCORES_LOOKBACK_HOURS)
    else:
        from_ts = utc_now() - timedelta(days=SCORES_INITIAL_BACKFILL_DAYS)
    # Ingestion floor: never re-pull scores older than the consistency checkpoint,
    # so a DB clear's cutoff isn't undone by the lookback/backfill window. Normalize
    # both operands to aware UTC first — from_ts can be NAIVE (e.g. derived from a DB
    # watermark), and gating the floor on ``from_ts.tzinfo is not None`` silently
    # SKIPPED it, letting the 7-day backfill re-pull pre-clear scores.
    import ingest_checkpoint
    _cutoff = await ingest_checkpoint.get_ingest_cutoff(session, use_cache=False)
    if _cutoff is not None and from_ts is not None:
        _ft = from_ts if from_ts.tzinfo is not None else from_ts.replace(tzinfo=timezone.utc)
        from_ts = max(_ft, _cutoff)
    to_ts = utc_now()

    if client is None:
        client = _build_langfuse_client()
    if client is None:
        logger.info("sync_scores_once: no Langfuse client/creds available, skipping")
        return 0

    raw_scores = await fetchers.fetch_langfuse_scores(client, from_ts, to_ts)
    if not raw_scores:
        return 0

    # Keep only scores with the natural key + a timestamp we can watermark on.
    # When eviction is enabled, apply a retention FLOOR: drop scores older than the
    # retention window here rather than ingesting them only to evict them on the
    # next sweep. When disabled, _floor stays None and current behavior is preserved.
    import mirror_retention
    _floor: datetime | None = None
    if mirror_retention.eviction_enabled():
        _floor = utc_now() - timedelta(days=mirror_retention.retention_days())
    # Defense-in-depth ingestion-cutoff floor: NEVER store a score whose event-time
    # predates the consistency checkpoint, even if the fetch window or a watermark
    # race let one through. This durably enforces the invariant "the scores mirror
    # holds no pre-clear data" regardless of how from_ts was computed above.
    valid = [
        s for s in raw_scores
        if s.get("source_score_id")
        and _to_dt(s.get("timestamp")) is not None
        and (_floor is None or _to_dt(s.get("timestamp")) >= _floor)
        and (_cutoff is None or _to_dt(s.get("timestamp")) >= _cutoff)
    ]
    if not valid:
        return 0

    # Resolve project_key per score via the trace -> facts join. KEY ASSUMPTION
    # (must be validated against live data): LiteLLM sets the Langfuse trace id
    # equal to its call id, which we persist as llm_call_facts.source_request_id.
    # So a score's trace_id joins to source_request_id. Traces with no matching
    # fact fall back to project_key='default'.
    trace_ids = sorted({s["trace_id"] for s in valid if s.get("trace_id")})
    trace_to_project: dict[str, str] = {}
    if trace_ids:
        result = await session.execute(
            sa.text(
                "SELECT source_request_id, project_key FROM llm_call_facts "
                "WHERE source_request_id = ANY(:tids)"
            ),
            {"tids": trace_ids},
        )
        for mrow in result.mappings().all():
            trace_to_project[mrow["source_request_id"]] = mrow["project_key"]

    project_keys = set(trace_to_project.values()) or set()
    for s in valid:
        pk = trace_to_project.get(s.get("trace_id")) if s.get("trace_id") else None
        project_keys.add(pk or "default")
    project_ids = await resolve_project_ids(session, project_keys)

    rows = []
    max_ts: datetime | None = None
    max_id: str | None = None
    for s in valid:
        ts = _to_dt(s.get("timestamp"))
        project_key = trace_to_project.get(s.get("trace_id")) if s.get("trace_id") else None
        project_key = project_key or "default"
        rows.append({
            "source": "langfuse",
            "source_score_id": s["source_score_id"],
            "trace_id": s.get("trace_id"),
            "name": s.get("name"),
            "value": s.get("value"),
            "project_key": project_key,
            "project_id": project_ids.get(project_key),
            "timestamp": ts,
        })
        if max_ts is None or ts > max_ts:
            max_ts = ts
            max_id = s["source_score_id"]

    await session.execute(
        sa.text(
            """
            INSERT INTO langfuse_scores (
                source, source_score_id, trace_id, name,
                value, project_key, project_id, timestamp, ingested_at
            ) VALUES (
                :source, :source_score_id, :trace_id, :name,
                :value, :project_key, CAST(:project_id AS uuid), :timestamp, now()
            )
            ON CONFLICT (source, source_score_id) DO UPDATE SET
                name = EXCLUDED.name,
                value = EXCLUDED.value,
                trace_id = EXCLUDED.trace_id,
                project_key = EXCLUDED.project_key,
                project_id = EXCLUDED.project_id,
                timestamp = EXCLUDED.timestamp,
                ingested_at = now()
            """
        ),
        rows,
    )

    if max_ts is not None:
        await update_sync_state(
            session,
            rows=[{"startTime": max_ts, "request_id": max_id}],
            rows_processed=len(rows),
            source=SCORES_SOURCE,
        )
    await session.commit()

    # make the mirror a bounded cache: evict scores older than the retention window
    # BEFORE the SWS rebuild, so the working set is rebuilt from the post-eviction
    # mirror. evict_once commits per batch internally and is best-effort.
    try:
        import mirror_retention
        if mirror_retention.eviction_enabled():
            _ev = await mirror_retention.evict_once(session)
            logger.warning("sync_scores_once: mirror eviction: %s", _ev)
    except Exception as exc:  # noqa: BLE001
        logger.warning("sync_scores_once: mirror eviction failed (non-fatal): %s", exc)

    # refresh the in-process scores working set + flush stale metric caches (best-effort)
    try:
        import scores_cache
        if scores_cache.enabled():
            gen = max_ts.isoformat() if max_ts is not None else None
            await scores_cache.rebuild_from_mirror(session, generation=gen)
    except Exception as exc:  # noqa: BLE001
        logger.warning("sync_scores_once: scores_cache rebuild failed (non-fatal): %s", exc)
    try:
        import cache as _cache
        _force = getattr(_cache, "force_stale_scores_endpoints", None)
        if _force is not None:
            await _force()
    except Exception as exc:  # noqa: BLE001
        logger.warning("sync_scores_once: L4 stale-stamp failed (non-fatal): %s", exc)

    return len(rows)


async def run_scores_sync_once(limit: int = 1000) -> int:
    return await database.run_with_session(
        lambda session: sync_scores_once(session, limit=limit), use_bg=True
    )
