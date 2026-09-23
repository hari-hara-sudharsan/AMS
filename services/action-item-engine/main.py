"""AEP Action-Item Engine — FastAPI entry point.

Evaluates 7 v1 rules against Langfuse + LiteLLM data on schedule and
produces dollar-impact-estimated action items with quality-risk classification.

Port: 8002 (LiteLLM=4000, Economics=8001).

IMPORTANT: Uses AsyncLangfuseAPI(username=pk, password=sk) directly.
DO NOT call get_client() — it requires ae.init() in same process.

IMPORTANT: Dockerfile CMD must use --workers 1.
AsyncIOScheduler is process-local; multiple workers fire every rule N times.
"""
from __future__ import annotations

import asyncio
import logging
import os
import ssl
import sys
from contextlib import asynccontextmanager

# asyncpg SSL handshake intermittently deadlocks on the Windows ProactorEventLoop
# (OSError WinError 121 "semaphore timeout"). The SelectorEventLoop does not have
# this problem. Mirrors the workaround used in economics/main.py.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import asyncpg
import httpx
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse
from langfuse.api import AsyncLangfuseAPI

try:
    import truststore
    _verify: ssl.SSLContext | bool = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
except Exception:
    _verify = True

# Re-export dependency helpers from deps.py for backward compatibility.
# conftest.py and any code that does `from main import get_langfuse, get_pool`
# will get the canonical function objects — the same ones used in router Depends().
from deps import get_economics_client, get_langfuse, get_pool  # noqa: F401

# Shared DSN normalization (also used by the scheduler advisory-lock connection).
# Re-exported here so `from main import normalize_asyncpg_pool_url` keeps working.
from _dsn import normalize_asyncpg_pool_url  # noqa: F401

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize four resources: Langfuse, Postgres pool, httpx economics client, APScheduler.

    Teardown order: scheduler first (stop new jobs), then pool and http client.
    """
    # 1. Langfuse client (identical to Economics Service pattern)
    public_key = os.environ["LANGFUSE_PUBLIC_KEY"]
    app.state.langfuse = AsyncLangfuseAPI(
        base_url=os.environ.get("LANGFUSE_HOST", "https://cloud.langfuse.com"),
        username=public_key,
        password=os.environ["LANGFUSE_SECRET_KEY"],
        x_langfuse_public_key=public_key,
        httpx_client=httpx.AsyncClient(verify=_verify, timeout=60.0),
    )
    logger.info("AsyncLangfuseAPI client initialized")

    # 2. Postgres connection pool (D-03)
    # Schema is managed by Control Plane Alembic migrations (Phase 4 D-05)
    #
    # Pooler-readiness: when DATABASE_POOLER_URL is set we connect the pool through
    # transaction-mode PgBouncer, which breaks server-side prepared statements — so
    # asyncpg must run with statement_cache_size=0. Otherwise use DATABASE_URL direct.
    # (The scheduler advisory-lock connection is separate and ALWAYS uses the direct
    # DATABASE_URL — session-level advisory locks are incompatible with PgBouncer
    # transaction pooling. See scheduler.acquire_scheduler_lock.)
    _pooler_url = os.environ.get("DATABASE_POOLER_URL", "").strip()
    _use_pooler = bool(_pooler_url)
    db_url, db_ssl = normalize_asyncpg_pool_url(_pooler_url if _use_pooler else os.environ["DATABASE_URL"])

    # Detect a transaction-mode pooler even when it arrives via a bare DATABASE_URL
    # already pointing at PgBouncer's port (conventionally :6432). Through the pooler the
    # statement_timeout startup param is rejected — asyncpg's connection is then
    # forcibly reset (WinError 10054) — and server-side prepared statements are
    # unsafe. Override the port with AEP_PGBOUNCER_PORT if needed.
    _pgbouncer_port = os.environ.get("AEP_PGBOUNCER_PORT", "6432")
    _is_pooler = _use_pooler or (
        f":{_pgbouncer_port}/" in db_url or db_url.rstrip("/").endswith(f":{_pgbouncer_port}")
    )

    # Server-side guardrails applied to every pool connection. statement_timeout
    # bounds any runaway query at the server (values MUST be strings for asyncpg),
    # but it is a startup parameter the transaction-mode pooler rejects — so it is
    # only sent on DIRECT connections.
    _pool_server_settings = {"application_name": "aep-aie"}
    _stmt_ms = os.environ.get("AIE_STATEMENT_TIMEOUT_MS", "30000")
    if not _is_pooler and _stmt_ms:
        _pool_server_settings["statement_timeout"] = _stmt_ms

    # Retry up to 5 times with backoff — handles the common case where the machine
    # has just woken from sleep and the network stack (DNS) is not yet ready.
    import asyncio
    app.state.pool = None
    for _attempt in range(1, 6):
        try:
            _create_pool_kwargs: dict = dict(
                ssl=db_ssl,
                min_size=int(os.environ.get("AIE_DB_POOL_MIN_SIZE", os.environ.get("AIE_DB_MIN_SIZE", "1"))),
                # Default 3: the scheduler advisory lock now runs on its own dedicated
                # direct connection (scheduler.acquire_scheduler_lock), NOT a pool slot,
                # so no +1 headroom is needed. Keep the global connection budget tight —
                # the shared PostgreSQL has ~50 slots under real pressure.
                max_size=int(os.environ.get("AIE_DB_POOL_MAX_SIZE", os.environ.get("AIE_DB_MAX_SIZE", "3"))),
                command_timeout=30,
                server_settings=_pool_server_settings,
            )
            if _is_pooler:
                # Transaction-mode PgBouncer cannot reuse prepared statements.
                _create_pool_kwargs["statement_cache_size"] = 0
            app.state.pool = await asyncpg.create_pool(db_url, **_create_pool_kwargs)
            logger.info(
                "asyncpg pool created (attempt %d, pooler=%s)", _attempt, _use_pooler
            )
            break
        except Exception as e:
            logger.warning("asyncpg pool attempt %d/5 failed: %s", _attempt, e)
            if _attempt < 5:
                await asyncio.sleep(2 ** _attempt)  # 2, 4, 8, 16 s
    if app.state.pool is None:
        logger.error("asyncpg pool could not be created after 5 attempts — endpoints will return 503")

    # 3. Economics Service HTTP client (D-05)
    app.state.economics_client = httpx.AsyncClient(
        base_url=os.environ.get("ECONOMICS_SERVICE_URL", "http://localhost:8001"),
        timeout=30.0,
    )
    logger.info("Economics Service HTTP client initialized")

    # 3b. LiteLLM HTTP client (used by untagged_spend rule)
    # Use LITELLM_ADMIN_URL for admin endpoints (/spend/logs etc.) which don't have /v1 prefix.
    # Falls back to LITELLM_URL with /v1 stripped if LITELLM_ADMIN_URL not set.
    _litellm_key = os.environ.get("LITELLM_MASTER_KEY", "")
    _litellm_admin_url = os.environ.get(
        "LITELLM_ADMIN_URL",
        os.environ.get("LITELLM_URL", "http://localhost:4000").rstrip("/").removesuffix("/v1"),
    )
    app.state.litellm_client = httpx.AsyncClient(
        base_url=_litellm_admin_url,
        headers={"Authorization": f"Bearer {_litellm_key}"} if _litellm_key else {},
        verify=_verify,
        timeout=30.0,
    )
    logger.info("LiteLLM admin HTTP client initialized (url=%s)", _litellm_admin_url)

    # 4. APScheduler AsyncIOScheduler (D-04)
    scheduler = AsyncIOScheduler()
    app.state.scheduler = scheduler
    # Scheduler run-state for /scheduler/status endpoint
    app.state.scheduler_last_run_at = None
    app.state.scheduler_next_run_at = None
    app.state.scheduler_last_item_count = None
    app.state.scheduler_last_error = None
    app.state.scheduler_last_duration_seconds = None
    app.state.scheduler_consecutive_failures = 0
    app.state.scheduler_running = False
    scheduler.start()

    # Import register_jobs here (inside lifespan) to avoid circular import at module level.
    # scheduler.py imports from db.py and rules/*.py — no circular dependency concern.
    from scheduler import (  # noqa: PLC0415
        acquire_scheduler_lock,
        ensure_project_features_table,
        register_jobs,
    )
    await ensure_project_features_table(app.state.pool)

    # Enforce a single active scheduler with a Postgres session-level advisory
    # lock held on a DEDICATED direct connection (NOT a pool slot) for the whole
    # process lifetime. This backstops the --workers 1 requirement against
    # accidental multi-instance deploys (AsyncIOScheduler is process-local; N
    # instances fire every rule N times). Kill switch: AIE_SCHEDULER_LOCK_ENABLED=false.
    from scheduler import _env_flag  # noqa: PLC0415
    app.state.scheduler_lock_conn = None
    if _env_flag("AIE_SCHEDULER_LOCK_ENABLED", True):
        lock_conn, should_register = await acquire_scheduler_lock(app.state.pool)
        app.state.scheduler_lock_conn = lock_conn
    else:
        logger.warning("scheduler: advisory lock disabled via AIE_SCHEDULER_LOCK_ENABLED")
        should_register = True

    app.state.scheduler_enabled = should_register
    app.state.scheduler_disabled_reason = (
        None if should_register else "another AIE instance holds the advisory lock"
    )

    if should_register:
        register_jobs(app, scheduler)
        logger.info("APScheduler AsyncIOScheduler started; run_all_rules job registered")
    else:
        logger.warning(
            "scheduler: jobs NOT registered — another AIE instance holds the advisory lock"
        )

    # 5. Warm the model registry (gateway /model/info) — best-effort, fail-open.
    # Logs a prominent warning when no tier_name metadata is found (tier-aware
    # rules would no-op); state is surfaced on /scheduler/status.
    try:
        from rules._model_registry import get_registry  # noqa: PLC0415
        registry = await get_registry()
        app.state.model_registry_source = registry.source
        app.state.model_registry_tier_ladder = list(registry.tier_ladder)
        logger.info(
            "model registry warmed: source=%s tiers=%s priced_models=%d",
            registry.source, registry.tier_ladder, len(registry.pricing),
        )
    except Exception as exc:  # noqa: BLE001 — never block boot on registry
        app.state.model_registry_source = "error"
        app.state.model_registry_tier_ladder = []
        logger.warning("model registry warm-up failed: %s", exc)

    yield

    # Teardown
    scheduler.shutdown(wait=False)
    lock_conn = getattr(app.state, "scheduler_lock_conn", None)
    if lock_conn is not None:
        # Dedicated direct connection (NOT a pool slot) — close it explicitly.
        from scheduler import release_scheduler_lock  # noqa: PLC0415
        await release_scheduler_lock(lock_conn)
    if app.state.pool:
        await app.state.pool.close()
    await app.state.economics_client.aclose()
    await app.state.litellm_client.aclose()
    logger.info("Action-Item Engine lifespan shutdown complete")


app = FastAPI(
    title="AEP Action-Item Engine",
    version="0.1.0",
    description="Schedule-driven rule evaluation; action item lifecycle with eval-gate enforcement",
    lifespan=lifespan,
)


@app.exception_handler(asyncpg.exceptions.TooManyConnectionsError)
async def _too_many_connections_handler(request: Request, exc: Exception) -> JSONResponse:
    """Shared PostgreSQL slot exhaustion is transient — surface it as a retryable
    503 (with Retry-After) instead of a raw 500 so proxies/clients can retry
    rather than rendering the failure as empty data."""
    logger.warning("postgres slot exhaustion on %s: %s", request.url.path, exc)
    return JSONResponse(
        status_code=503,
        content={"detail": "database connection slots exhausted — retry shortly"},
        headers={"Retry-After": "2"},
    )

# Register the action items router after app is created.
from routers.action_items import router as action_items_router  # noqa: E402, PLC0415
from routers.action_items import projects_router  # noqa: E402, PLC0415
app.include_router(action_items_router)
app.include_router(projects_router)


@app.get("/models/registry", tags=["models"])
async def get_models_registry() -> dict:
    """Expose the gateway-derived model/tier/pricing registry (BFF for the dashboard).

    The dashboard proxies this instead of holding gateway credentials itself.
    Prices are returned per-1M tokens (dashboard convention). Fail-open: when
    the gateway is unreachable this serves the static fallback tables.
    """
    from rules._model_registry import get_registry  # noqa: PLC0415

    registry = await get_registry()
    return {
        "source": registry.source,
        "tier_ladder": registry.tier_ladder,
        "model_to_tier": registry.model_to_tier,
        "tier_to_model": registry.tier_to_model,
        "pricing": {
            model: {
                "input_per_1m": round(costs[0] * 1_000_000, 6),
                "output_per_1m": round(costs[1] * 1_000_000, 6),
            }
            for model, costs in registry.pricing.items()
        },
    }


@app.post("/scheduler/trigger-all", tags=["scheduler"])
async def trigger_scheduler(request: Request) -> dict:
    """Manually fire a full rule evaluation cycle without waiting for the interval.

    Returns immediately; evaluation runs in the background.
    Useful for demo and debugging — no auth required (local-only service).
    """
    from scheduler import _run_all_rules_with_state_update  # noqa: PLC0415
    asyncio.create_task(_run_all_rules_with_state_update(request.app.state))
    return {"triggered": True}


@app.post("/scheduler/trigger", tags=["scheduler"])
async def trigger_rule_evaluation(
    request: Request,
    project: str,
    features: list[str] = Query(default=["trip-intake", "package-selection", "booking-summary"]),
    window_hours: int = 24,
    prompt_token_threshold: int | None = None,
    prompt_call_threshold: int | None = None,
) -> dict:
    """POST /scheduler/trigger — run prompt_compress rule immediately for a project+features.

    Bypasses ACTIVE_FEATURES env var and threshold defaults so demo runs work
    without env var changes. project is a project key (e.g. 'travel-booking-agent').
    features defaults to ['trip-intake', 'package-selection', 'booking-summary'].
    prompt_token_threshold defaults to PROMPT_TOKEN_THRESHOLD env var (1500).
    prompt_call_threshold defaults to 5 (demo-friendly override).
    """
    from db import dedup_check, insert_action_item
    from models.domain import compute_scope_hash
    from rules.prompt_compress import evaluate_prompt_compress
    from scheduler import _persist_candidates

    state = request.app.state
    pool = state.pool
    langfuse = state.langfuse
    economics_client = state.economics_client

    # Resolve project UUID from DB key
    project_uuid = None
    if pool is not None:
        try:
            async with pool.acquire() as conn:
                row = await conn.fetchrow("SELECT id FROM projects WHERE key=$1", project)
            if row:
                project_uuid = row["id"]
        except Exception as exc:
            logger.warning("trigger: could not resolve project key=%s: %s", project, exc)

    if project_uuid is None:
        return {
            "status": "error",
            "detail": f"Project key '{project}' not found in projects table. Register it first.",
        }

    # Use demo-friendly call threshold default of 5 when not provided
    effective_call_threshold = prompt_call_threshold if prompt_call_threshold is not None else 5

    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    from_ts = now - timedelta(hours=window_hours)

    results = []
    for feature in features:
        try:
            # Step 1: diagnostic — query Langfuse for scoped traces
            diag: dict = {}
            try:
                trace_result = await langfuse.trace.list(
                    tags=[f"ae.project:{project}", f"ae.feature:{feature}"],
                    from_timestamp=from_ts,
                    to_timestamp=now,
                    limit=100,
                    page=1,
                    fields="core",
                )
                scoped_ids = {
                    getattr(t, "id", None) for t in (trace_result.data or [])
                    if getattr(t, "id", None) is not None
                }
                diag["trace_count"] = len(scoped_ids)
            except Exception as exc:
                diag["trace_error"] = str(exc)
                scoped_ids = set()

            if not scoped_ids:
                results.append({
                    "feature": feature,
                    "candidates": 0,
                    "diag": diag,
                    "reason": "no_traces_in_langfuse",
                })
                continue

            # Step 2: fetch observations for scoped traces
            # langfuse 4.x: page param removed; fields="core,usage" required for usage_details.
            try:
                obs_result = await langfuse.observations.get_many(
                    type="GENERATION",
                    from_start_time=from_ts,
                    to_start_time=now,
                    fields="core,usage",
                    limit=200,
                )
                scoped_obs = [
                    o for o in (obs_result.data or [])
                    if getattr(o, "trace_id", None) in scoped_ids
                ]
            except Exception as exc:
                results.append({"feature": feature, "candidates": 0, "diag": diag, "obs_error": str(exc)})
                continue

            # langfuse 4.x: usage_details is Dict[str, int]; "input" = prompt token count.
            input_tokens = [
                (getattr(o, "usage_details", None) or {}).get("input")
                for o in scoped_obs
            ]
            input_tokens = [t for t in input_tokens if t is not None]
            mean_tokens = round(sum(input_tokens) / len(input_tokens), 1) if input_tokens else 0
            calls_per_day = round(len(scoped_obs) / max(window_hours, 1) * 24, 1)

            token_t = prompt_token_threshold or int(os.environ.get("PROMPT_TOKEN_THRESHOLD", "1500"))
            call_t = effective_call_threshold

            diag.update({
                "obs_count": len(scoped_obs),
                "obs_with_tokens": len(input_tokens),
                "mean_input_tokens": mean_tokens,
                "calls_per_day": calls_per_day,
                "token_threshold": token_t,
                "call_threshold": call_t,
                "token_ok": mean_tokens > token_t,
                "call_ok": calls_per_day > call_t,
            })

            # Step 3: run rule only if diagnostics pass
            candidates = await evaluate_prompt_compress(
                project_id=project,  # key string — matches ae.project:<key> tag in Langfuse
                feature=feature,
                window_hours=window_hours,
                economics_client=economics_client,
                langfuse=langfuse,
                prompt_token_threshold=prompt_token_threshold,
                call_threshold=effective_call_threshold,
            )
            for c in candidates:
                c.project_id = project_uuid
            await _persist_candidates(pool, candidates, langfuse)
            results.append({"feature": feature, "candidates": len(candidates), "diag": diag})
        except Exception as exc:
            logger.error("trigger: error for feature=%s: %s", feature, exc)
            results.append({"feature": feature, "candidates": 0, "error": str(exc)})

    total = sum(r["candidates"] for r in results)
    return {
        "status": "ok",
        "project": project,
        "project_uuid": str(project_uuid),
        "features_evaluated": len(features),
        "action_items_created": total,
        "results": results,
    }


@app.post("/scheduler/trigger-discovery", tags=["scheduler"])
async def trigger_agent_discovery(request: Request) -> dict:
    """Manually fire an agent-discovery run (ADR-0014) without waiting for the
    hourly interval. Returns immediately; the run executes in the background
    (fail-open — check AIE logs for 'discovery:' lines). Demo/debug helper,
    no auth (local-only service), same pattern as /scheduler/trigger-all.
    """
    from discovery.job import run_agent_discovery  # noqa: PLC0415
    asyncio.create_task(run_agent_discovery(request.app.state))
    return {"triggered": True}


@app.get("/scheduler/debug-features", tags=["scheduler"])
async def debug_features(request: Request, project: str) -> dict:
    """TEMP debug helper: read the project_features DB cache row(s) for a
    project key, plus whether ACTIVE_FEATURES/ACTIVE_PROJECT_IDS env
    overrides are set. Not for production use — remove after debugging.
    """
    import os as _os  # noqa: PLC0415
    pool = request.app.state.pool
    rows = []
    if pool is not None:
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT feature, synced_at FROM project_features WHERE project_key = $1 ORDER BY feature",
                project,
            )
    return {
        "project_key": project,
        "cached_features": [{"feature": r["feature"], "synced_at": str(r["synced_at"])} for r in rows],
        "ACTIVE_FEATURES_env": _os.environ.get("ACTIVE_FEATURES", ""),
        "ACTIVE_PROJECT_IDS_env": _os.environ.get("ACTIVE_PROJECT_IDS", ""),
    }


@app.post("/scheduler/trigger-untagged", tags=["scheduler"])
async def trigger_untagged_spend(
    request: Request,
    project: str,
    window_hours: int = 24,
    untagged_threshold: float | None = None,
) -> dict:
    """POST /scheduler/trigger-untagged — run untagged_spend rule immediately for a project.

    Returns diagnostic info including raw record counts, sample tag formats from
    /spend/logs, project-matching count, and whether a candidate was produced.
    Useful for verifying tag propagation from LiteLLM to SpendLogs.
    project is a project key (e.g. 'travel-planning').
    """
    import json as _json
    from rules.untagged_spend import _record_tags, _belongs_to_project, _parse_record_time
    from scheduler import _persist_candidates
    from datetime import datetime as _dt, timedelta, timezone as _tz

    state = request.app.state
    pool = state.pool
    litellm_client = getattr(state, "litellm_client", None)

    # Resolve project UUID from DB key
    project_uuid = None
    if pool is not None:
        try:
            async with pool.acquire() as conn:
                row = await conn.fetchrow("SELECT id FROM projects WHERE key=$1", project)
            if row:
                project_uuid = row["id"]
        except Exception as exc:
            logger.warning("trigger-untagged: could not resolve project key=%s: %s", project, exc)

    if project_uuid is None:
        return {
            "status": "error",
            "detail": f"Project key '{project}' not found in projects table. Register it first.",
        }

    if litellm_client is None:
        return {"status": "error", "detail": "litellm_client not configured — check LITELLM_ADMIN_URL/LITELLM_URL env vars"}

    # Fetch /spend/logs raw to show diagnostic info
    try:
        resp = await litellm_client.get("/spend/logs")
        resp.raise_for_status()
        raw = resp.json()
    except Exception as exc:
        return {"status": "error", "detail": f"/spend/logs request failed: {exc}"}

    records = raw.get("data") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    total_fetched = len(records)

    # Sample raw tag fields from first 5 records for diagnostics
    sample_raw = []
    for r in records[:5]:
        if isinstance(r, dict):
            sample_raw.append({
                "request_tags_type": type(r.get("request_tags")).__name__,
                "request_tags_value": str(r.get("request_tags"))[:120],
                "tags_type": type(r.get("tags")).__name__,
                "metadata_type": type(r.get("metadata")).__name__,
                "parsed_tags": _record_tags(r),
            })

    # Window filter
    window_from = _dt.now(_tz.utc) - timedelta(hours=window_hours)
    in_window = sum(
        1 for r in records if isinstance(r, dict) and (
            (ts := _parse_record_time(r)) is None or ts >= window_from
        )
    )

    # Project-matching count (no window filter — same as rule before window scoping)
    project_matching = sum(
        1 for r in records if isinstance(r, dict) and _belongs_to_project(r, project)
    )

    # In-window AND project-matching (what the rule actually sees)
    in_window_and_project = 0
    in_window_untagged = 0
    total_cost_diag = 0.0
    untagged_cost_diag = 0.0
    for r in records:
        if not isinstance(r, dict):
            continue
        ts = _parse_record_time(r)
        if ts is not None and ts < window_from:
            continue
        if not _belongs_to_project(r, project):
            continue
        in_window_and_project += 1
        cost = float(r.get("spend") or r.get("total_cost") or 0.0)
        total_cost_diag += cost
        tags = _record_tags(r)
        present = {t.split(":", 1)[0] for t in tags if isinstance(t, str) and ":" in t}
        required = ("ae.feature", "ae.team", "ae.usecase", "ae.agent_name")
        if any(p not in present for p in required):
            in_window_untagged += 1
            untagged_cost_diag += cost

    # Run the actual rule
    from rules.untagged_spend import evaluate_untagged_spend
    candidates = await evaluate_untagged_spend(
        project_id=project,
        window_hours=window_hours,
        langfuse=state.langfuse,
        litellm_client=litellm_client,
        untagged_threshold=untagged_threshold,
    )
    for c in candidates:
        c.project_id = project_uuid
    await _persist_candidates(pool, candidates, state.langfuse)

    cost_share_diag = (untagged_cost_diag / total_cost_diag) if total_cost_diag > 0 else 0.0
    count_share_diag = (in_window_untagged / in_window_and_project) if in_window_and_project > 0 else 0.0
    untagged_share_diag = max(cost_share_diag, count_share_diag)
    return {
        "status": "ok",
        "project": project,
        "project_uuid": str(project_uuid),
        "spend_logs_total_fetched": total_fetched,
        "records_in_window": in_window,
        "records_matching_project": project_matching,
        "records_in_window_and_project": in_window_and_project,
        "in_window_untagged_calls": in_window_untagged,
        "in_window_total_cost": round(total_cost_diag, 6),
        "in_window_untagged_cost": round(untagged_cost_diag, 6),
        "cost_share": round(cost_share_diag, 4),
        "count_share": round(count_share_diag, 4),
        "computed_untagged_share": round(untagged_share_diag, 4),
        "threshold": untagged_threshold or float(os.environ.get("UNTAGGED_SPEND_THRESHOLD", "0.1")),
        "candidates_produced": len(candidates),
        "sample_raw_tag_fields": sample_raw,
    }


@app.get("/scheduler/status", tags=["scheduler"])
async def get_scheduler_status(request: Request) -> dict:
    """Return last/next run timestamps and last item count for the dashboard.

    All fields are None if the scheduler has not run since startup.
    """
    state = request.app.state
    last_run = getattr(state, "scheduler_last_run_at", None)
    next_run = getattr(state, "scheduler_next_run_at", None)
    last_count = getattr(state, "scheduler_last_item_count", None)
    last_error = getattr(state, "scheduler_last_error", None)
    last_duration = getattr(state, "scheduler_last_duration_seconds", None)

    return {
        "last_run_at": last_run.isoformat() if last_run else None,
        "next_run_at": next_run.isoformat() if next_run else None,
        "last_item_count": last_count,
        "last_error": last_error,
        "last_duration_seconds": last_duration,
        "scheduler_enabled": getattr(state, "scheduler_enabled", True),
        "scheduler_disabled_reason": getattr(state, "scheduler_disabled_reason", None),
        "model_registry_source": getattr(state, "model_registry_source", None),
        "model_registry_tier_ladder": getattr(state, "model_registry_tier_ladder", None),
    }
