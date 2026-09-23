"""Agent-discovery job (ADR-0014) — orchestrates the no-SDK attribution loop.

Runs on the AIE scheduler every ``AEP_AGENT_DISCOVERY_INTERVAL_MINUTES``
(default 60). Per run:

1. Fetch recent Langfuse traces (window ``AEP_AGENT_DISCOVERY_WINDOW_MINUTES``,
   page-capped ≈1000 traces — the ADR-0001 scan ceiling).
2. Keep only traces whose six-tag identity is missing/fallback ("unknown"/
   "default") and group them by system-prompt fingerprint.
3. Skip fingerprints already in ``discovered_agents`` (computed ONCE — the
   stored mapping is reused, only ``last_seen`` is touched) but still backfill
   their traces.
4. New fingerprints: heuristics first; LLM fallback (batched per tenant) for
   whatever heuristics left unresolved. A fingerprint is persisted only when
   ALL six tags resolve — otherwise it stays pending for the next run.
5. Backfill merged tags onto the matched Langfuse traces (ingestion upsert)
   and upsert the agent into Control Plane so it appears in the dashboard.

Fail-open everywhere: any error logs and returns — the scheduler never dies.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx

from discovery._backfill import backfill_trace_tags, merge_tags, replace_tags
from discovery._fingerprint import (
    extract_system_prompt_from_trace,
    fingerprint_system_prompt,
    first_user_message_from_trace,
)
from discovery._heuristics import classify_heuristic
from discovery._llm_classifier import classify_batch

logger = logging.getLogger(__name__)

_REQUIRED_KEYS = (
    "ae.project",
    "ae.environment",
    "ae.team",
    "ae.feature",
    "ae.usecase",
    "ae.agent_name",
)
# Values the gateway fallback layer stamps on no-SDK traffic — presence of
# these still counts as "untagged" for discovery purposes.
_FALLBACK_VALUES = ("", "unknown", "default")

_CAPTURE_KEYS = ("ae.client_host", "ae.client_ip", "ae.key_alias", "ae.user_agent")

_PAGE_SIZE = 100
_MAX_PAGES = 10  # ≈1000-trace ceiling per run (ADR-0001)


def discovery_enabled() -> bool:
    raw = os.environ.get("AEP_AGENT_DISCOVERY_ENABLED", "true")
    return raw.strip().lower() not in ("0", "false", "no", "")


def _window_minutes() -> int:
    try:
        return int(os.environ.get("AEP_AGENT_DISCOVERY_WINDOW_MINUTES", "90"))
    except ValueError:
        return 90


def _tags_dict(trace: Any) -> dict:
    raw = getattr(trace, "tags", None) or []
    tags: dict = {}
    for t in raw:
        if isinstance(t, str) and ":" in t:
            k, _, v = t.partition(":")
            tags[k] = v
    return tags


def _is_untagged(tags: dict) -> bool:
    """True when any required tag is absent or a gateway-fallback value.

    Tolerates the ae.env/ae.environment alias: a real value on either counts.
    """
    for key in _REQUIRED_KEYS:
        val = tags.get(key)
        if key == "ae.environment" and not val:
            val = tags.get("ae.env")
        if not val or val.strip().lower() in _FALLBACK_VALUES:
            return True
    return False


async def _fetch_recent_traces(langfuse: Any, from_ts: datetime, to_ts: datetime) -> list:
    """Unscoped paginated trace fetch (discovery can't tag-filter — the whole
    point is that these traces lack usable tags)."""
    traces: list = []
    for page in range(1, _MAX_PAGES + 1):
        result = await langfuse.trace.list(
            from_timestamp=from_ts,
            to_timestamp=to_ts,
            limit=_PAGE_SIZE,
            page=page,
        )
        batch = getattr(result, "data", None) or []
        traces.extend(batch)
        if len(batch) < _PAGE_SIZE:
            break
    return traces


def _group_untagged(traces: list) -> dict[str, dict]:
    """Group untagged traces by system-prompt fingerprint."""
    groups: dict[str, dict] = {}
    for trace in traces:
        tags = _tags_dict(trace)
        if not _is_untagged(tags):
            continue
        system_prompt = extract_system_prompt_from_trace(trace)
        if not system_prompt:
            continue
        fp = fingerprint_system_prompt(system_prompt)
        group = groups.setdefault(fp, {
            "system_prompt": system_prompt,
            "capture": {},
            "user_message": None,
            "traces": [],   # (trace_id, existing_tag_list)
            "model": None,
        })
        trace_id = getattr(trace, "id", None)
        if trace_id:
            group["traces"].append((trace_id, list(getattr(trace, "tags", None) or [])))
        for key in _CAPTURE_KEYS:
            if key not in group["capture"] and tags.get(key):
                group["capture"][key] = tags[key]
        # Pre-stamped project (gateway fallback derives it from the key alias):
        # a non-fallback value is a tenant signal for the project ladder.
        stamped_project = tags.get("ae.project", "")
        if (
            "ae.project" not in group["capture"]
            and stamped_project.strip().lower() not in _FALLBACK_VALUES
        ):
            group["capture"]["ae.project"] = stamped_project
        if group["user_message"] is None:
            group["user_message"] = first_user_message_from_trace(trace)
        if group["model"] is None:
            group["model"] = tags.get("ae.model")
    return groups


async def _load_known(pool: Any, fingerprints: list[str]) -> dict[str, dict]:
    """Load stored tag mappings for the given fingerprints (never recompute)."""
    if not fingerprints:
        return {}
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT fingerprint, tags FROM discovered_agents "
            "WHERE fingerprint = ANY($1::text[]) AND status = 'active'",
            fingerprints,
        )
    known: dict[str, dict] = {}
    for row in rows:
        tags = row["tags"]
        if isinstance(tags, str):
            try:
                tags = json.loads(tags)
            except (ValueError, TypeError):
                continue
        known[row["fingerprint"]] = tags
    return known


async def _persist(
    pool: Any,
    fingerprint: str,
    group: dict,
    tags: dict,
    provenance: dict,
    confidence: float,
    source: str,
) -> None:
    """Persist a fully-resolved fingerprint as status='active'.

    ON CONFLICT promotes a pending row to active (CASE WHEN status='pending' THEN
    EXCLUDED.x ELSE discovered_agents.x END) so that a pending row that finally
    resolves is upgraded.  An ACTIVE row (whether set by a prior job run or by
    a manual POST /discovery/register) is NEVER overwritten — manual/first-
    classification wins, the job only writes new knowledge, never reverts.
    last_seen and sample_trace_ids are always refreshed.
    """
    sample_ids = [tid for tid, _ in group["traces"]][:20]
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO discovered_agents
                (fingerprint, project_key, tags, environment, confidence,
                 tag_provenance, source, sample_trace_ids, sample_system_prompt,
                 status, first_seen, last_seen)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, 'active', now(), now())
            ON CONFLICT (fingerprint) DO UPDATE SET
                last_seen          = now(),
                sample_trace_ids   = EXCLUDED.sample_trace_ids,
                tags               = CASE WHEN discovered_agents.status = 'pending'
                                          THEN EXCLUDED.tags
                                          ELSE discovered_agents.tags END,
                environment        = CASE WHEN discovered_agents.status = 'pending'
                                          THEN EXCLUDED.environment
                                          ELSE discovered_agents.environment END,
                confidence         = CASE WHEN discovered_agents.status = 'pending'
                                          THEN EXCLUDED.confidence
                                          ELSE discovered_agents.confidence END,
                tag_provenance     = CASE WHEN discovered_agents.status = 'pending'
                                          THEN EXCLUDED.tag_provenance
                                          ELSE discovered_agents.tag_provenance END,
                source             = CASE WHEN discovered_agents.status = 'pending'
                                          THEN EXCLUDED.source
                                          ELSE discovered_agents.source END,
                status             = CASE WHEN discovered_agents.status = 'pending'
                                          THEN 'active'
                                          ELSE discovered_agents.status END
            """,
            fingerprint,
            tags.get("ae.project", "unknown"),
            json.dumps(tags),
            tags.get("ae.environment"),
            confidence,
            json.dumps(provenance),
            source,
            json.dumps(sample_ids),
            group["system_prompt"][:4000],
        )


async def _persist_pending(
    pool: Any,
    fingerprint: str,
    group: dict,
    tags: dict,
    provenance: dict,
) -> None:
    """Persist an unresolved fingerprint as status='pending'.

    Called when heuristics + LLM both fail to supply all six required tags so
    the job can retry on the next run (_load_known filters status='active' only,
    so pending rows ARE retried).  Partial tags and provenance are stored as-is.

    ON CONFLICT: only refresh last_seen and sample_trace_ids — never touch
    tags/status on conflict so that a concurrent manual POST /discovery/register
    (which sets status='active') is never clobbered back to pending.
    """
    sample_ids = [tid for tid, _ in group["traces"]][:20]
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO discovered_agents
                (fingerprint, project_key, tags, environment, confidence,
                 tag_provenance, source, sample_trace_ids, sample_system_prompt,
                 status, first_seen, last_seen)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, 'pending', now(), now())
            ON CONFLICT (fingerprint) DO UPDATE SET
                last_seen        = now(),
                sample_trace_ids = EXCLUDED.sample_trace_ids
            """,
            fingerprint,
            tags.get("ae.project", "unknown"),
            json.dumps(tags),
            tags.get("ae.environment"),
            None,  # confidence — NULL for unresolved
            json.dumps(provenance),
            "heuristic",
            json.dumps(sample_ids),
            group["system_prompt"][:4000],
        )


async def _force_backfill_renamed(pool: Any, traces: list) -> int:
    """Force-replace ae.* tags on window traces for renamed identities.

    The review/rename flow (CP POST /discovery/review, migration 0023) sets
    ``needs_backfill=true`` when an operator renames an identity that already
    has tagged traffic — merge semantics would never overwrite those real (but
    now wrong) values, so this pass force-replaces them via replace_tags.

    Scope limit: only traces inside the current discovery window are healed
    (Langfuse can't be queried by fingerprint). The flag is cleared after the
    run either way to avoid retrying forever; older traces keep the old name.
    """
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT fingerprint, tags FROM discovered_agents "
            "WHERE needs_backfill = true AND status = 'active'"
        )
    renamed: dict[str, dict] = {}
    for row in rows:
        tags = row["tags"]
        if isinstance(tags, str):
            try:
                tags = json.loads(tags)
            except (ValueError, TypeError):
                continue
        if isinstance(tags, dict):
            renamed[row["fingerprint"]] = tags
    if not renamed:
        return 0

    updates = []
    for trace in traces:
        system_prompt = extract_system_prompt_from_trace(trace)
        if not system_prompt:
            continue
        fp = fingerprint_system_prompt(system_prompt)
        new_tags = renamed.get(fp)
        trace_id = getattr(trace, "id", None)
        if not new_tags or not trace_id:
            continue
        existing = list(getattr(trace, "tags", None) or [])
        replaced = replace_tags(existing, new_tags)
        if sorted(replaced) != sorted(existing):
            updates.append({"trace_id": trace_id, "tags": replaced})

    backfilled = await backfill_trace_tags(updates)
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE discovered_agents SET needs_backfill = false "
            "WHERE fingerprint = ANY($1::text[])",
            list(renamed),
        )
    logger.info(
        "discovery: force-backfilled %d trace(s) for %d renamed identit(ies)",
        backfilled, len(renamed),
    )
    return backfilled


async def _touch_last_seen(pool: Any, fingerprints: list[str]) -> None:
    if not fingerprints:
        return
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE discovered_agents SET last_seen = now() "
            "WHERE fingerprint = ANY($1::text[])",
            fingerprints,
        )


async def _upsert_cp_agent(tags: dict, system_prompt: str, model: Optional[str]) -> None:
    """Best-effort registration in Control Plane so the dashboard lists the agent."""
    cp_url = os.environ.get("CONTROL_PLANE_URL", "http://localhost:8003")
    key = os.environ.get("AEP_CONTROL_PLANE_KEY") or os.environ.get("LITELLM_MASTER_KEY", "")
    try:
        async with httpx.AsyncClient(base_url=cp_url, timeout=5.0) as client:
            await client.post(
                "/agents/upsert",
                json={
                    "project_key": tags.get("ae.project", "unknown"),
                    "agent_key": tags.get("ae.feature", "unknown"),
                    "name": tags.get("ae.agent_name"),
                    "system_prompt": system_prompt[:4000],
                    "model": model,
                },
                headers={"X-AEP-Master-Key": key},
            )
    except Exception as exc:
        logger.debug("discovery: CP agent upsert failed (non-blocking): %s", exc)


async def run_agent_discovery(app_state: Any) -> None:
    """Scheduler entrypoint. Never raises."""
    try:
        if not discovery_enabled():
            return
        langfuse = getattr(app_state, "langfuse", None)
        pool = getattr(app_state, "pool", None)
        if langfuse is None or pool is None:
            logger.warning("discovery: langfuse/pool unavailable — skipping run")
            return

        to_ts = datetime.now(timezone.utc)
        from_ts = to_ts - timedelta(minutes=_window_minutes())
        traces = await _fetch_recent_traces(langfuse, from_ts, to_ts)

        # Rename healing runs on ALL window traces (tagged or not) — before the
        # untagged early-return below.
        await _force_backfill_renamed(pool, traces)

        groups = _group_untagged(traces)
        if not groups:
            logger.info("discovery: no untagged fingerprints in window (%d traces)", len(traces))
            return

        known = await _load_known(pool, list(groups))
        await _touch_last_seen(pool, list(known))
        new_fps = [fp for fp in groups if fp not in known]
        logger.info(
            "discovery: %d untagged fingerprints (%d known, %d new)",
            len(groups), len(known), len(new_fps),
        )

        resolved: dict[str, dict] = dict(known)

        # --- Heuristics first ------------------------------------------------
        heuristic_out: dict[str, tuple[dict, dict]] = {}
        llm_pending: dict[Optional[str], list[str]] = {}  # project_hint → [fp]
        for fp in new_fps:
            g = groups[fp]
            tags, prov = classify_heuristic(fp, g["system_prompt"], g["capture"], g["user_message"])
            heuristic_out[fp] = (tags, prov)
            if all(k in tags for k in _REQUIRED_KEYS):
                continue
            hint = (
                tags.get("ae.project")
                if (g["capture"].get("ae.key_alias") or g["capture"].get("ae.project"))
                else None
            )
            llm_pending.setdefault(hint, []).append(fp)

        # --- LLM fallback (one call per tenant batch) -------------------------
        llm_out: dict[str, dict] = {}
        for hint, fps in llm_pending.items():
            entries = [
                {"fingerprint": fp, "system_prompt": groups[fp]["system_prompt"]}
                for fp in fps
            ]
            llm_out.update(await classify_batch(entries, project_hint=hint))

        # --- Finalize + persist new fingerprints ------------------------------
        persisted = 0
        for fp in new_fps:
            tags, prov = heuristic_out[fp]
            llm_result = llm_out.get(fp)
            if llm_result:
                for k, v in llm_result["tags"].items():
                    if k not in tags and v:  # heuristic-first: only fill gaps
                        tags[k] = v
                        prov[k] = {"source": "llm", "confidence": llm_result["confidence"]}
            if not all(k in tags for k in _REQUIRED_KEYS):
                logger.info(
                    "discovery: fp=%s unresolved after heuristics+LLM — persisting as pending",
                    fp[:12],
                )
                await _persist_pending(pool, fp, groups[fp], tags, prov)
                continue
            confidences = [
                p.get("confidence", 0.0)
                for k, p in prov.items()
                if k in _REQUIRED_KEYS and isinstance(p, dict)
            ]
            confidence = round(min(confidences), 2) if confidences else 0.0
            sources = {p.get("source") for k, p in prov.items() if k in _REQUIRED_KEYS}
            source = sources.pop() if len(sources) == 1 else "mixed"
            await _persist(pool, fp, groups[fp], tags, prov, confidence, source)
            await _upsert_cp_agent(tags, groups[fp]["system_prompt"], groups[fp]["model"])
            resolved[fp] = tags
            persisted += 1

        # --- Backfill Langfuse traces for every resolved fingerprint ----------
        updates = []
        for fp, tags in resolved.items():
            for trace_id, existing in groups[fp]["traces"]:
                merged = merge_tags(existing, tags)
                if merged != existing:
                    updates.append({"trace_id": trace_id, "tags": merged})
        backfilled = await backfill_trace_tags(updates)

        logger.info(
            "discovery: run complete — %d new agents persisted, %d traces backfilled",
            persisted, backfilled,
        )
    except Exception as exc:
        logger.warning("discovery: run failed (fail-open): %r", exc)
