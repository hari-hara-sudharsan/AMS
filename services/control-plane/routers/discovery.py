"""Discovery endpoints — serve the fingerprint→tags mapping (ADR-0014).

GET  /discovery/fingerprints  — full active mapping for the gateway
    discovery-stamp hook (polled every AEP_DISCOVERY_SYNC_SECONDS).
    Requires X-AEP-Master-Key (the gateway already holds LITELLM_MASTER_KEY).
GET  /discovery/agents        — listing for the dashboard / debugging,
    optionally filtered by project_key (RLS is INERT — explicit filter).
POST /discovery/register      — UI-driven manual agent registration (phase 2,
    ADR-0014). Upserts discovered_agents + agents tables; fingerprints are
    computed here from system_prompt using the same parity contract as the AIE
    job and gateway stamp hook. Requires X-AEP-Master-Key.
GET  /discovery/pending       — rows needing operator attention: status='pending'
    (unresolved by the AIE job) PLUS active auto-classified rows not yet
    reviewed (review gating, migration 0023). Newest activity first. No auth.
POST /discovery/review        — accept or rename an auto-classified identity.
    Accept: marks reviewed. Rename: overwrites tags (source='manual',
    confidence 1.0), marks reviewed, sets needs_backfill so the AIE job
    force-replaces tags on already-ingested traces. Requires X-AEP-Master-Key.

discovered_agents rows are written by the AIE agent-discovery job AND by the
register endpoint. Not gateway config — no LiteLLM push, no eval gate.
"""
from __future__ import annotations

import logging
import json
import os
import re
import uuid as _uuid
from datetime import datetime, timezone
from typing import List, Literal, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from deps import get_litellm_client, get_session, require_master_key
from fingerprint import fingerprint_system_prompt
from models.orm import Agent, DiscoveredAgent, Project

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/discovery", tags=["discovery"])

# ---------------------------------------------------------------------------
# Slug helpers (shared by register endpoint)
# ---------------------------------------------------------------------------
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(value: str) -> str:
    """Lowercase, replace non-alphanumeric runs with '-', strip leading/trailing '-'."""
    slug = _SLUG_RE.sub("-", (value or "").strip().lower()).strip("-")
    return slug


def _resolve_tag(value: Optional[str], fallback: str) -> str:
    slug = _slugify(value or "")
    return slug or fallback


# ---------------------------------------------------------------------------
# Response models — GET /fingerprints and GET /agents
# ---------------------------------------------------------------------------
class FingerprintEntry(BaseModel):
    fingerprint: str
    project_key: str
    tags: dict
    confidence: Optional[float] = None


class DiscoveredAgentItem(BaseModel):
    fingerprint: str
    project_key: str
    tags: dict
    environment: Optional[str] = None
    confidence: Optional[float] = None
    tag_provenance: Optional[dict] = None
    source: str
    sample_trace_ids: Optional[list] = None
    sample_system_prompt: Optional[str] = None
    status: str
    first_seen: Optional[datetime] = None
    last_seen: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Request / response models — POST /discovery/register
# ---------------------------------------------------------------------------
class RegisterAgent(BaseModel):
    name: str
    system_prompt: Optional[str] = None
    feature: Optional[str] = None
    usecase: Optional[str] = None
    team: Optional[str] = None
    environment: Optional[str] = None
    model: Optional[str] = None


class RegisterRequest(BaseModel):
    project_key: str
    environment: Optional[str] = None
    team: Optional[str] = None
    agents: List[RegisterAgent] = Field(..., min_length=1)


class RegisterResult(BaseModel):
    name: str
    fingerprint: Optional[str] = None
    status: Literal["registered", "updated", "no_prompt"]
    tags: dict


class RegisterResponse(BaseModel):
    project_key: str
    results: List[RegisterResult]
    warnings: List[str]


async def _predict_roi_baseline(client: httpx.AsyncClient, agent: RegisterAgent, project_key: str) -> dict:
    """Ask the configured LLM for a structured human-task baseline."""
    prompt = {
        "project": project_key,
        "agent_name": agent.name,
        "task_description": agent.usecase or agent.feature or agent.name,
        "team": agent.team,
        "environment": agent.environment,
        "system_prompt": (agent.system_prompt or "")[:12000],
        "instruction": "Estimate the human role, market hourly pay, geography, and hands-on minutes needed to complete one equivalent task. Return JSON only.",
    }
    response = await client.post(
        "/chat/completions",
        json={
            "model": os.environ.get("AEP_ROI_MODEL", "tier-auto"),
            "messages": [
                {"role": "system", "content": "You estimate human economics. Return JSON with human_minutes_per_task, market_hourly_rate, market_currency, human_role, geography, confidence, evidence. Use null when evidence is insufficient."},
                {"role": "user", "content": json.dumps(prompt)},
            ],
            "response_format": {"type": "json_object"},
            # no "temperature" -- gpt-5.6-* Azure deployments reject non-default temperature.
        },
        timeout=30.0,
    )
    response.raise_for_status()
    body = response.json()
    content = body.get("choices", [{}])[0].get("message", {}).get("content", "{}")
    result = json.loads(content)
    required = ("human_minutes_per_task", "market_hourly_rate", "market_currency", "human_role", "geography")
    if any(result.get(key) in (None, "") for key in required):
        result["roi_status"] = "insufficient_evidence"
    else:
        result["roi_status"] = "ready"
    return result


# ---------------------------------------------------------------------------
# Response model — GET /discovery/pending
# ---------------------------------------------------------------------------
class PendingAgentItem(BaseModel):
    fingerprint: str
    project_key: str
    tags: dict
    sample_system_prompt: Optional[str] = None
    sample_trace_ids: Optional[list] = None
    first_seen: Optional[datetime] = None
    last_seen: Optional[datetime] = None
    # 'pending' → unresolved (needs details); 'active' → auto-classified,
    # awaiting review (suggested tags prefilled in the UI).
    status: str = "pending"
    confidence: Optional[float] = None
    source: Optional[str] = None
    # Per-tag provenance so the UI can distinguish tags actually present on the
    # traffic (capture/alias/stamped) from inferred ones (heuristic/llm).
    tag_provenance: Optional[dict] = None


# ---------------------------------------------------------------------------
# Request / response models — POST /discovery/review
# ---------------------------------------------------------------------------
class ReviewItem(BaseModel):
    fingerprint: str
    # action 'accept' keeps the suggested tags; 'rename' overwrites with `tags`.
    action: Literal["accept", "rename"]
    tags: Optional[dict] = None  # required for 'rename' (partial ok — merged over existing)


class ReviewRequest(BaseModel):
    items: List[ReviewItem] = Field(..., min_length=1)


class ReviewResult(BaseModel):
    fingerprint: str
    status: Literal["accepted", "renamed", "not_found", "invalid"]
    tags: Optional[dict] = None


class ReviewResponse(BaseModel):
    results: List[ReviewResult]


@router.get("/fingerprints", response_model=list[FingerprintEntry])
async def list_fingerprints(
    session: AsyncSession = Depends(get_session),
    _master: None = Depends(require_master_key),
) -> list[FingerprintEntry]:
    """Full active fingerprint→tags mapping for the gateway stamp hook.

    Deliberately compact (no samples/prompts) — the gateway holds this whole
    payload in memory and refreshes it on an interval.
    Only status='active' rows are included (pending rows are excluded).
    """
    result = await session.execute(
        select(
            DiscoveredAgent.fingerprint,
            DiscoveredAgent.project_key,
            DiscoveredAgent.tags,
            DiscoveredAgent.confidence,
        ).where(DiscoveredAgent.status == "active")
    )
    return [
        FingerprintEntry(
            fingerprint=row.fingerprint,
            project_key=row.project_key,
            tags=row.tags,
            confidence=row.confidence,
        )
        for row in result.all()
    ]


@router.get("/agents", response_model=list[DiscoveredAgentItem])
async def list_discovered_agents(
    project_key: Optional[str] = Query(default=None),
    include_retired: bool = Query(default=False),
    session: AsyncSession = Depends(get_session),
) -> list[DiscoveredAgentItem]:
    """List discovered agents (dashboard/debug), newest activity first."""
    stmt = select(DiscoveredAgent).order_by(DiscoveredAgent.last_seen.desc())
    if project_key:
        stmt = stmt.where(DiscoveredAgent.project_key == project_key)
    if not include_retired:
        stmt = stmt.where(DiscoveredAgent.status == "active")
    result = await session.execute(stmt)
    rows = result.scalars().all()
    return [
        DiscoveredAgentItem(
            fingerprint=row.fingerprint,
            project_key=row.project_key,
            tags=row.tags,
            environment=row.environment,
            confidence=row.confidence,
            tag_provenance=row.tag_provenance,
            source=row.source,
            sample_trace_ids=row.sample_trace_ids,
            sample_system_prompt=row.sample_system_prompt,
            status=row.status,
            first_seen=row.first_seen,
            last_seen=row.last_seen,
        )
        for row in rows
    ]


@router.post("/register", response_model=RegisterResponse)
async def register_agents(
    req: RegisterRequest,
    session: AsyncSession = Depends(get_session),
    litellm_client: httpx.AsyncClient = Depends(get_litellm_client),
    _master: None = Depends(require_master_key),
) -> RegisterResponse:
    """POST /discovery/register — UI-driven manual agent registration (ADR-0014 phase 2).

    For each agent in the request:
    1. Build the six ae.* tags (slugified, with project/env/team fallbacks).
    2. If system_prompt is present: compute fingerprint and upsert discovered_agents
       with source='manual', confidence=1.0, status='active'. Manual always overwrites
       existing tags regardless of prior source (manual outranks heuristic/llm/pending).
    3. Always upsert the agents table row (project auto-created if absent).
    4. Returns 'registered' (new fingerprint row), 'updated' (existing overwritten),
       or 'no_prompt' (fingerprint skipped, agents table only).

    Requires X-AEP-Master-Key.
    """
    results: list[RegisterResult] = []
    warnings: list[str] = []

    # --- Pre-compute per-agent data (tags, fingerprints) before any DB I/O ---
    agent_data: list[dict] = []
    fps_with_prompt: list[str] = []

    for agent in req.agents:
        name_slug = _resolve_tag(agent.name, "unknown")
        env = _resolve_tag(agent.environment or req.environment, "production")
        team = _resolve_tag(agent.team or req.team, "unknown")
        feature = _resolve_tag(agent.feature or agent.name, name_slug or "unknown")
        usecase = _resolve_tag(agent.usecase, "qa")

        tags = {
            "ae.project": req.project_key,
            "ae.environment": env,
            "ae.team": team,
            "ae.feature": feature,
            "ae.usecase": usecase,
            "ae.agent_name": name_slug,
        }

        fp = None
        if agent.system_prompt:
            fp = fingerprint_system_prompt(agent.system_prompt)
            fps_with_prompt.append(fp)

        agent_data.append({
            "agent": agent,
            "tags": tags,
            "fingerprint": fp,
            "name_slug": name_slug,
            "feature": feature,
        })

    # --- SELECT existing fingerprints in a single query to detect registered vs updated ---
    existing_fps: set[str] = set()

    # --- Resolve project once (auto-create if absent) ---
    try:
        if fps_with_prompt:
            ex_result = await session.execute(
                select(DiscoveredAgent.fingerprint).where(
                    DiscoveredAgent.fingerprint.in_(fps_with_prompt)
                )
            )
            existing_fps = {row.fingerprint for row in ex_result.all()}

        proj_stmt = (
            pg_insert(Project)
            .values(id=_uuid.uuid4(), key=req.project_key, name=req.project_key)
            .on_conflict_do_nothing(index_elements=["key"])
        )
        await session.execute(proj_stmt)
        proj_result = await session.execute(
            select(Project).where(Project.key == req.project_key)
        )
        project = proj_result.scalar_one()

        # --- Per-agent upserts ---
        for ad in agent_data:
            agent = ad["agent"]
            tags = ad["tags"]
            fp: Optional[str] = ad["fingerprint"]
            feature = ad["feature"]
            name_slug = ad["name_slug"]

            if fp:
                # Upsert discovered_agents; manual source always overwrites all fields
                provenance = {k: {"source": "manual", "confidence": 1.0} for k in tags}
                disc_ins = pg_insert(DiscoveredAgent).values(
                    fingerprint=fp,
                    project_key=req.project_key,
                    tags=tags,
                    environment=tags.get("ae.environment"),
                    confidence=1.0,
                    tag_provenance=provenance,
                    source="manual",
                    sample_trace_ids=[],
                    sample_system_prompt=agent.system_prompt[:4000],
                    status="active",
                    reviewed=True,
                    needs_backfill=True,
                )
                disc_upsert = disc_ins.on_conflict_do_update(
                    index_elements=["fingerprint"],
                    set_={
                        "project_key": disc_ins.excluded.project_key,
                        "tags": disc_ins.excluded.tags,
                        "environment": disc_ins.excluded.environment,
                        "confidence": disc_ins.excluded.confidence,
                        "tag_provenance": disc_ins.excluded.tag_provenance,
                        "source": disc_ins.excluded.source,
                        "sample_system_prompt": disc_ins.excluded.sample_system_prompt,
                        "status": disc_ins.excluded.status,
                        "reviewed": disc_ins.excluded.reviewed,
                        "needs_backfill": disc_ins.excluded.needs_backfill,
                        "last_seen": datetime.now(timezone.utc),
                    },
                )
                await session.execute(disc_upsert)
                status: Literal["registered", "updated", "no_prompt"] = (
                    "updated" if fp in existing_fps else "registered"
                )
            else:
                status = "no_prompt"
                warnings.append(
                    f"Agent '{agent.name}': no system_prompt supplied — "
                    "fingerprint registration skipped; agents table upserted only."
                )

            # Upsert agent row (always, with or without fingerprint)
            agent_ins = pg_insert(Agent).values(
                id=_uuid.uuid4(),
                project_id=project.id,
                key=feature,
                name=name_slug,
                system_prompt=agent.system_prompt or None,
                model=agent.model or None,
            )
            agent_upsert = agent_ins.on_conflict_do_update(
                constraint="uq_agents_project_key",
                set_={
                    "name": func.coalesce(
                        func.nullif(agent_ins.excluded.name, ""), Agent.name
                    ),
                    "system_prompt": func.coalesce(
                        func.nullif(agent_ins.excluded.system_prompt, ""),
                        Agent.system_prompt,
                    ),
                    "model": func.coalesce(
                        func.nullif(agent_ins.excluded.model, ""), Agent.model
                    ),
                    "updated_at": datetime.now(timezone.utc),
                },
            )
            await session.execute(agent_upsert)

            # ROI is estimated at registration time and stored with the agent.
            # A failed estimate must not prevent the agent from being registered.
            try:
                if litellm_client is None:
                    raise RuntimeError("ROI evaluator unavailable")
                roi = await _predict_roi_baseline(litellm_client, agent, req.project_key)
                await session.execute(
                    Agent.__table__.update().where(
                        (Agent.project_id == project.id) & (Agent.key == feature)
                    ).values(
                        roi_status=roi.get("roi_status", "insufficient_evidence"),
                        roi_human_minutes_per_task=roi.get("human_minutes_per_task"),
                        roi_market_hourly_rate=roi.get("market_hourly_rate"),
                        roi_market_currency=roi.get("market_currency"),
                        roi_human_role=roi.get("human_role"),
                        roi_geography=roi.get("geography"),
                        roi_confidence=roi.get("confidence"),
                        roi_evidence=roi.get("evidence") if isinstance(roi.get("evidence"), (dict, list)) else {"summary": str(roi.get("evidence", ""))},
                        roi_error=None,
                        roi_evaluated_at=datetime.now(timezone.utc),
                    )
                )
            except Exception as exc:
                logger.warning("ROI baseline failed for %s/%s: %s", req.project_key, feature, exc)
                if litellm_client is not None:
                    warnings.append(f"Agent '{agent.name}': ROI estimate unavailable; retry registration after improving task context.")
                await session.execute(
                    Agent.__table__.update().where(
                        (Agent.project_id == project.id) & (Agent.key == feature)
                    ).values(roi_status="failed", roi_error=str(exc)[:500], roi_evaluated_at=datetime.now(timezone.utc))
                )

            results.append(
                RegisterResult(name=agent.name, fingerprint=fp, status=status, tags=tags)
            )

        await session.commit()
    except Exception as exc:
        await session.rollback()
        logger.error("register_agents: db error: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to register agents")

    logger.info(
        "register_agents: project=%s agents=%d warnings=%d",
        req.project_key, len(results), len(warnings),
    )
    return RegisterResponse(project_key=req.project_key, results=results, warnings=warnings)


@router.get("/pending", response_model=list[PendingAgentItem])
async def list_pending_agents(
    project_key: Optional[str] = Query(default=None),
    session: AsyncSession = Depends(get_session),
) -> list[PendingAgentItem]:
    """GET /discovery/pending — rows needing operator attention.

    Two kinds (distinguished by ``status`` in the response):
    - ``pending``: system prompts observed in traces whose six ae.* tags could
      not be determined by heuristics or LLM — the operator must supply details.
    - ``active`` (unreviewed): auto-classified identities awaiting review — the
      suggested tags are returned so the UI can prefill an accept/rename form.

    Ordered by last_seen descending. Optional ?project_key= filter (RLS is
    INERT — explicit filter enforced here). No auth (read-only listing).
    """
    from sqlalchemy import or_, and_

    stmt = (
        select(DiscoveredAgent)
        .where(
            or_(
                DiscoveredAgent.status == "pending",
                and_(
                    DiscoveredAgent.status == "active",
                    DiscoveredAgent.reviewed.is_(False),
                ),
            )
        )
        .order_by(DiscoveredAgent.last_seen.desc())
    )
    if project_key:
        stmt = stmt.where(DiscoveredAgent.project_key == project_key)
    result = await session.execute(stmt)
    rows = result.scalars().all()
    return [
        PendingAgentItem(
            fingerprint=row.fingerprint,
            project_key=row.project_key,
            tags=row.tags,
            sample_system_prompt=row.sample_system_prompt,
            sample_trace_ids=row.sample_trace_ids,
            first_seen=row.first_seen,
            last_seen=row.last_seen,
            status=row.status,
            confidence=row.confidence,
            source=row.source,
            tag_provenance=row.tag_provenance,
        )
        for row in rows
    ]


_REQUIRED_TAG_KEYS = (
    "ae.project",
    "ae.environment",
    "ae.team",
    "ae.feature",
    "ae.usecase",
    "ae.agent_name",
)


@router.post("/review", response_model=ReviewResponse)
async def review_agents(
    req: ReviewRequest,
    session: AsyncSession = Depends(get_session),
    _master: None = Depends(require_master_key),
) -> ReviewResponse:
    """POST /discovery/review — accept or rename auto-classified identities.

    - ``accept``: keeps the suggested tags, marks the row reviewed.
    - ``rename``: merges the supplied tags over the existing ones (slugified),
      marks reviewed, flips source to 'manual'/confidence 1.0, and sets
      ``needs_backfill`` so the AIE discovery job force-replaces the ae.* tags
      on already-ingested traces for this fingerprint.

    Rows with status='pending' can also be resolved here IF the rename supplies
    enough tags to complete all six — otherwise use POST /discovery/register.
    """
    results: list[ReviewResult] = []
    try:
        for item in req.items:
            row = (
                await session.execute(
                    select(DiscoveredAgent).where(
                        DiscoveredAgent.fingerprint == item.fingerprint
                    )
                )
            ).scalar_one_or_none()
            if row is None:
                results.append(ReviewResult(fingerprint=item.fingerprint, status="not_found"))
                continue

            if item.action == "accept":
                if row.status != "active":
                    # Nothing usable to accept on an unresolved row.
                    results.append(ReviewResult(fingerprint=item.fingerprint, status="invalid"))
                    continue
                row.reviewed = True
                results.append(
                    ReviewResult(fingerprint=item.fingerprint, status="accepted", tags=row.tags)
                )
                continue

            # --- rename ---
            supplied = {
                k: _slugify(str(v))
                for k, v in (item.tags or {}).items()
                if k in _REQUIRED_TAG_KEYS and v and _slugify(str(v))
            }
            if not supplied:
                results.append(ReviewResult(fingerprint=item.fingerprint, status="invalid"))
                continue
            merged = {**(row.tags or {}), **supplied}
            if not all(merged.get(k) for k in _REQUIRED_TAG_KEYS):
                results.append(ReviewResult(fingerprint=item.fingerprint, status="invalid"))
                continue
            provenance = dict(row.tag_provenance or {})
            for k in supplied:
                provenance[k] = {"source": "manual", "confidence": 1.0}
            row.tags = merged
            row.project_key = merged["ae.project"]
            row.environment = merged.get("ae.environment")
            row.tag_provenance = provenance
            row.source = "manual"
            row.confidence = 1.0
            row.status = "active"
            row.reviewed = True
            row.needs_backfill = True
            results.append(
                ReviewResult(fingerprint=item.fingerprint, status="renamed", tags=merged)
            )
        await session.commit()
    except Exception as exc:
        await session.rollback()
        logger.error("review_agents: db error: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to review agents")

    logger.info("review_agents: processed %d item(s)", len(results))
    return ReviewResponse(results=results)
