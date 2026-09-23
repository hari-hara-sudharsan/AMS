"""Multi-agent pattern agents for exercising 4 of the new optimization rules.

Each class is purpose-built to produce the exact Langfuse observation shape
that the corresponding AIE rule needs to detect. All rules require a minimum
sample size (lowered in run_workload.py via env vars) and ~20+ matching
observations, so run_workload calls these across every scenario × env.

Hierarchy linking: LiteLLM's Langfuse callback accepts ``generation_id`` and
``parent_observation_id`` in extra_body.metadata.  Since ae.instrument()'s
_prepare uses setdefault (caller wins), pre-populating these fields means AEP
tags are merged in WITHOUT overwriting the hierarchy fields — no SDK changes
needed.

Rule → agent mapping:
  multi_agent_context_optimization       → HopGrowthOrchestrator
  multi_agent_orchestration_optimization → ContextDuplicationOrchestrator
  swarm_duplicate_work_detection         → SwarmExtractionOrchestrator
  verbose_output_detection                → NarrativeAdvisoryAgent

NOTE: reasoning_effort_tuning is intentionally not implemented here — none of
the Azure deployments available (tier-low, tier-mid, tier-high) report
reasoning tokens, so the rule can never fire for this project.
"""
from __future__ import annotations

import logging
from typing import Any

import ae
import httpx
from openai import AsyncOpenAI
from uuid6 import uuid7

logger = logging.getLogger(__name__)

_HTTP_CLIENT = httpx.AsyncClient(verify=False)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _new_obs_id() -> str:
    """Pre-generate a stable observation ID we can pass as generation_id and
    later reference as parent_observation_id for child calls."""
    return str(uuid7())


def _hierarchy_meta(
    trace_id: str,
    obs_id: str | None = None,
    parent_obs_id: str | None = None,
) -> dict[str, Any]:
    """Build the extra_body.metadata fragment for hierarchy fields only.

    AEP's ae.instrument() merges in the six tags + trace bookkeeping via
    setdefault, so these fields are preserved as-is.
    """
    meta: dict[str, Any] = {"trace_id": trace_id}
    if obs_id:
        meta["generation_id"] = obs_id
    if parent_obs_id:
        meta["parent_observation_id"] = parent_obs_id
    return meta


# ---------------------------------------------------------------------------
# Rule: multi_agent_context_optimization
# TRIGGER: mean hop-over-hop input-token growth ratio > 1.5 across ≥2-hop chains.
#
# Pattern: a 3-hop sequential chain where each hop carries the full prior
# output as new context, causing input tokens to roughly double each hop.
#   hop-1 (triage-hop)     — short input: just the raw incident description
#   hop-2 (diagnostic-hop) — hop-1 output + original incident + SOP context
#   hop-3 (recovery-hop)   — hop-2 output + all prior + escalation guidance
# All three share one trace_id; hop-2 is a child of hop-1, hop-3 of hop-2.
# ---------------------------------------------------------------------------

_HOP1_SYS = (
    "You are a plant incident triage parser. Extract key facts from the "
    "incident description as compact JSON: {work_order_id, asset_id, "
    "incident_type, severity_hint}."
)

_HOP2_SYS = (
    "You are a reliability diagnostic analyst. Given the raw triage JSON plus "
    "the original incident description and the additional maintenance SOP "
    "context below, produce a diagnostic JSON record adding: "
    "{suspected_failure_modes, isolation_steps, spare_parts_needed, "
    "diagnostic_confidence}. Return JSON only, no prose."
)

_HOP3_SYS = (
    "You are a senior production recovery analyst. Given the full diagnostic "
    "record, the raw triage, the original incident, the maintenance SOP "
    "context, and the escalation guidance reference below, produce a final "
    "recovery JSON: {estimated_downtime_minutes, restart_checks, "
    "escalation_required, next_actions, follow_up_metrics}. Return JSON "
    "only, no prose."
)

# Deliberately bulky SOP context injected at hop-2 and hop-3 to drive
# the input-token growth ratio well above the 1.5x threshold.
_SOP_CONTEXT = (
    "MAINTENANCE SOP CONTEXT: Planned maintenance uses condition data, time "
    "intervals, and failure history. CNC spindles require daily warmup "
    "observation, weekly drawbar force checks, monthly vibration trend "
    "review, quarterly coolant concentration review, and annual ball-screw "
    "backlash validation. Hydraulic presses require daily leak inspections, "
    "weekly filter differential pressure review, monthly pressure transducer "
    "calibration checks, quarterly oil analysis, and annual hose replacement "
    "planning. Conveyors require daily belt tracking checks, weekly pulley "
    "and idler inspection, monthly motor current trend review, quarterly "
    "gearbox oil review, and annual guarding audit. LOTO requires isolating "
    "electrical, pneumatic, hydraulic, thermal, gravity, and stored-energy "
    "sources before verifying zero energy. Spares are classified A "
    "critical line-stop, B controlled lead time, C consumable, and kitted to "
    "the work order before technicians arrive."
)
_SOP_CONTEXT = "\n\n".join([_SOP_CONTEXT] * 20)

_ESCALATION_GUIDANCE = (
    "ESCALATION GUIDANCE: Priority matrix — P1 immediate safety or "
    "environmental risk, P2 active line stop or quality escape, P3 degraded "
    "asset that threatens schedule, P4 planned reliability improvement, P5 "
    "administrative cleanup. Consider safety severity, production loss per "
    "hour, customer impact, defect containment, spare availability, "
    "technician skill, and permit requirements. Document the rationale in "
    "the work order log before committing to a restart decision."
)


class HopGrowthOrchestrator:
    """Three-hop sequential chain. TRIGGER → multi_agent_context_optimization."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        incident = scenario["incident_description"]
        work_order_id = scenario["work_order_id"]
        trace_id = str(uuid7())

        hop1_id = _new_obs_id()
        hop2_id = _new_obs_id()
        hop3_id = _new_obs_id()

        # hop-1: compact triage — short input
        async with ae.task(
            feature="incident-chain-analysis",
            usecase="chain-triage-hop",
            agent="chain-triage-agent",
        ):
            r1 = await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _HOP1_SYS},
                    {"role": "user", "content": f"Work order {work_order_id}: {incident}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=hop1_id)},
            )
        hop1_out = r1.choices[0].message.content or ""

        # hop-2: diagnosis — input ≈ hop-1 input + hop-1 output + SOP context (~2×+)
        async with ae.task(
            feature="incident-chain-analysis",
            usecase="chain-diagnostic-hop",
            agent="chain-diagnostic-agent",
        ):
            r2 = await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _HOP2_SYS},
                    {
                        "role": "user",
                        "content": (
                            f"ORIGINAL INCIDENT:\n{incident}\n\n"
                            f"HOP-1 TRIAGE JSON:\n{hop1_out}\n\n"
                            f"{_SOP_CONTEXT}"
                        ),
                    },
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=hop2_id, parent_obs_id=hop1_id)},
            )
        hop2_out = r2.choices[0].message.content or ""

        # hop-3: recovery — input ≈ all prior + escalation guidance (~2×+ over hop-2)
        async with ae.task(
            feature="incident-chain-analysis",
            usecase="chain-recovery-hop",
            agent="chain-recovery-agent",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _HOP3_SYS},
                    {
                        "role": "user",
                        "content": (
                            f"ORIGINAL INCIDENT:\n{incident}\n\n"
                            f"HOP-1 TRIAGE JSON:\n{hop1_out}\n\n"
                            f"HOP-2 DIAGNOSTIC JSON:\n{hop2_out}\n\n"
                            f"{_SOP_CONTEXT}\n\n"
                            f"{_ESCALATION_GUIDANCE}"
                        ),
                    },
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=hop3_id, parent_obs_id=hop2_id)},
            )


# ---------------------------------------------------------------------------
# Rule: multi_agent_orchestration_optimization
# TRIGGER: mean verbatim-overlap ratio between a parent observation's input and
# each child observation's input > 0.5.
#
# Pattern: An orchestrator makes one routing call with a large system prompt +
# full work order context. Three specialist sub-agents are then spawned and
# each receives that same full system prompt verbatim (plus their narrow
# sub-task), causing >50% word overlap with the orchestrator's input.
# ---------------------------------------------------------------------------

_ORCH_SHARED_CONTEXT = (
    "PLANT ORCHESTRATION CONTEXT: You are a senior operations orchestrator "
    "responsible for routing plant incidents to the correct specialist. "
    "You have full access to the work order file including: asset history, "
    "downtime facts, quality holds, safety posture, spare-parts availability, "
    "vibration signals, and schedule deadlines. Your routing decisions "
    "directly affect line throughput, safety compliance, and customer "
    "delivery commitments. Every specialist you invoke receives this full "
    "context so they can act without re-reading the original work order. "
    "Maintain audit-trail discipline: each specialist response must include "
    "their agent ID and timestamp. Do not truncate the context when "
    "forwarding to specialists — completeness is required."
)
_ORCH_SHARED_CONTEXT = "\n\n".join([_ORCH_SHARED_CONTEXT] * 20)


class ContextDuplicationOrchestrator:
    """Orchestrator that forwards its full context verbatim to each specialist.
    TRIGGER → multi_agent_orchestration_optimization."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        work_order_id = scenario["work_order_id"]
        incident = scenario["incident_description"]
        trace_id = str(uuid7())

        parent_obs_id = _new_obs_id()
        child1_id = _new_obs_id()
        child2_id = _new_obs_id()
        child3_id = _new_obs_id()

        # Parent orchestrator call — routes the work order with full shared context
        async with ae.task(
            feature="incident-multi-specialist",
            usecase="orchestrator-routing",
            agent="ops-orchestrator",
        ):
            r_parent = await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _ORCH_SHARED_CONTEXT},
                    {
                        "role": "user",
                        "content": (
                            f"Work order {work_order_id}. Incident: {incident}. "
                            "Route this incident to: quality-specialist, "
                            "reliability-specialist, and schedule-specialist. "
                            "Return JSON: {routing_decision, priority, specialists}."
                        ),
                    },
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=parent_obs_id)},
            )
        _ = r_parent.choices[0].message.content or ""

        # Child 1: quality specialist — receives full orchestrator system prompt verbatim
        async with ae.task(
            feature="incident-multi-specialist",
            usecase="quality-specialist-analysis",
            agent="quality-specialist",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            _ORCH_SHARED_CONTEXT  # verbatim — creates the overlap
                            + " SPECIALIST ROLE: You are the quality specialist. "
                            "Analyze defect patterns, containment scope, and hold decisions."
                        ),
                    },
                    {"role": "user", "content": f"Work order {work_order_id}: {incident}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=child1_id, parent_obs_id=parent_obs_id)},
            )

        # Child 2: reliability specialist — same full context forwarded verbatim
        async with ae.task(
            feature="incident-multi-specialist",
            usecase="reliability-specialist-analysis",
            agent="reliability-specialist",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            _ORCH_SHARED_CONTEXT  # verbatim — creates the overlap
                            + " SPECIALIST ROLE: You are the reliability specialist. "
                            "Assess failure modes, MTBF impact, and repair urgency."
                        ),
                    },
                    {"role": "user", "content": f"Work order {work_order_id}: {incident}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=child2_id, parent_obs_id=parent_obs_id)},
            )

        # Child 3: schedule specialist — same full context forwarded verbatim
        async with ae.task(
            feature="incident-multi-specialist",
            usecase="schedule-specialist-analysis",
            agent="schedule-specialist",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            _ORCH_SHARED_CONTEXT  # verbatim — creates the overlap
                            + " SPECIALIST ROLE: You are the schedule specialist. "
                            "Recommend recovery sequence, downtime estimate, and next actions."
                        ),
                    },
                    {"role": "user", "content": f"Work order {work_order_id}: {incident}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=child3_id, parent_obs_id=parent_obs_id)},
            )


# ---------------------------------------------------------------------------
# Rule: swarm_duplicate_work_detection
# TRIGGER: mean output near-duplicate rate among sibling observations > 0.6.
#
# Pattern: An orchestrator spawns 3 independent extraction agents in parallel,
# each receiving the same work order document and asked to extract the same
# structured facts (asset ID, incident type, downtime flags). They produce
# near-identical JSON outputs — the inefficiency the rule detects.
# ---------------------------------------------------------------------------

_SWARM_SYS = (
    "You are a plant incident data extraction agent. Extract exactly these "
    "fields from the work order document and return them as JSON only, no "
    "preamble: {work_order_id, asset_id, line_id, incident_type, "
    "severity_tier, downtime_minutes, safety_flags, quality_hold_required}. "
    "Use null for any field not present in the document."
)


class SwarmExtractionOrchestrator:
    """Spawns 3 sibling extraction agents on the same document.
    TRIGGER → swarm_duplicate_work_detection."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        work_order_doc = (
            f"Work order: {scenario['work_order_id']}. "
            f"Line: {scenario['line_id']}. "
            f"Asset: {scenario['asset_id']}. "
            f"Incident: {scenario['incident_description']}\n\n"
            f"{_SOP_CONTEXT}"
        )
        trace_id = str(uuid7())
        parent_obs_id = _new_obs_id()

        # Orchestrator: routing decision (parent observation)
        async with ae.task(
            feature="incident-swarm-extraction",
            usecase="swarm-routing",
            agent="swarm-coordinator",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": "You are a plant incident routing coordinator. Decide which extraction agents to launch. Return JSON: {agents: ['extractor-a', 'extractor-b', 'extractor-c'], reason}."},
                    {"role": "user", "content": f"Route extraction for: {scenario['work_order_id']}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=parent_obs_id)},
            )

        # Sibling extractors A, B, C — same parent, same input, near-identical output
        for agent_name, obs_id in [
            ("extractor-agent-a", _new_obs_id()),
            ("extractor-agent-b", _new_obs_id()),
            ("extractor-agent-c", _new_obs_id()),
        ]:
            async with ae.task(
                feature="incident-swarm-extraction",
                usecase="swarm-entity-extraction",
                agent=agent_name,
            ):
                await self._client.chat.completions.create(
                    model="tier-mid",
                    messages=[
                        {"role": "system", "content": _SWARM_SYS},
                        {"role": "user", "content": work_order_doc},
                    ],
                    extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=obs_id, parent_obs_id=parent_obs_id)},
                )


# ---------------------------------------------------------------------------
# Rule: verbose_output_detection
# TRIGGER: mean non-JSON preamble/postamble token share > 0.2 on observations
# whose output contains a JSON payload.
#
# Pattern: A conversational system prompt ("explain your reasoning, then
# provide the JSON") without response_format=json_object. The model reliably
# produces a prose explanation paragraph BEFORE the JSON block, pushing
# preamble share well above the 0.2 threshold.
#
# Named "NarrativeAdvisoryAgent" here — it produces a narrative response
# wrapped around a structured JSON payload for a plant maintenance advisor
# persona.
# ---------------------------------------------------------------------------

_NARRATIVE_SYS = (
    "You are a knowledgeable plant maintenance advisor helping supervisors "
    "understand incident recovery decisions. Every response MUST follow this "
    "exact two-part structure, in order:\n"
    "1. A plain-language explanation of at least 6 full sentences covering "
    "the incident facts, likely failure mode, safety rationale, and "
    "recommended next action — written for a supervisor who has not read "
    "the work order yet.\n"
    "2. After that explanation, and only after it, the structured JSON object.\n"
    "Never begin your reply with '{' or any JSON syntax. Do not use structured "
    "output mode. Do not compress or omit the explanation for brevity — the "
    "supervisor relies on it to sanity-check your JSON before acting on it.\n\n"
    "Example shape (do not reuse this content, just the structure):\n"
    "\"This incident involves a conveyor tracking drift that intermittently "
    "misses photoeye triggers and causes label skew. Based on the incident "
    "description, the root cause appears to be a snub roller alignment issue "
    "that was disturbed during cleaning, and it has not yet been revalidated "
    "under load. The recommended severity is moderate since the line is "
    "still running but producing intermittent defects. Given the repeat "
    "jams, this should be escalated to a mechanic with tracking-adjustment "
    "experience rather than left to the next shift. I recommend a full "
    "belt-tracking revalidation under load before the next production run. "
    "Quality should continue holding any cartons produced during the drift "
    "window until the fix is verified.\n\n"
    "{\"severity_tier\": \"...\", \"estimated_downtime_minutes\": ..., "
    "\"escalation_required\": ..., \"next_action\": \"...\"}\""
)


class NarrativeAdvisoryAgent:
    """Produces JSON wrapped in prose preamble. TRIGGER → verbose_output_detection."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        async with ae.task(
            feature="incident-narrative-assessment",
            usecase="supervisor-incident-advisory",
            agent="narrative-advisory-agent",
        ):
            await self._client.chat.completions.create(
                model="tier-low",
                # Deliberately NOT using response_format={"type": "json_object"}
                messages=[
                    {"role": "system", "content": _NARRATIVE_SYS},
                    {
                        "role": "user",
                        "content": (
                            f"Please analyze this incident for me: {scenario['incident_description']} "
                            f"Downtime so far: {scenario['downtime_minutes']} minutes. "
                            "Provide your analysis and then give me a JSON with: "
                            "{severity_tier, estimated_downtime_minutes, "
                            "escalation_required, next_action}."
                        ),
                    },
                ],
            )


# ---------------------------------------------------------------------------
# Orchestrator that runs all 4 patterns for one scenario
# ---------------------------------------------------------------------------

class MultiAgentPatternsOrchestrator:
    """Runs all four multi-agent inefficiency patterns for one work order scenario.

    Called from run_workload.py after the existing ManufacturingOpsAgent loop
    so the same project accumulates both the baseline rule signals and the
    new ones.
    """

    def __init__(self) -> None:
        client = ae.instrument(AsyncOpenAI(http_client=_HTTP_CLIENT))
        self.hop_growth = HopGrowthOrchestrator(client)
        self.ctx_dup = ContextDuplicationOrchestrator(client)
        self.swarm = SwarmExtractionOrchestrator(client)
        self.narrative = NarrativeAdvisoryAgent(client)

    async def run(self, scenario: dict[str, Any]) -> None:
        work_order_id = scenario["work_order_id"]
        logger.info("multi-agent patterns: work_order=%s", work_order_id)
        # Each pattern runs independently — a deployment or transient API error
        # must not abort the remaining patterns, the rest of the scenario loop,
        # or the final ae.flush() that ships already-recorded traces.
        patterns: list[tuple[str, Any]] = [
            ("hop_growth", self.hop_growth),
            ("ctx_dup", self.ctx_dup),
            ("swarm", self.swarm),
            ("narrative", self.narrative),
        ]
        for name, pattern in patterns:
            try:
                await pattern.run(scenario)
            except Exception as exc:  # noqa: BLE001 -- isolate per-pattern failures
                logger.warning(
                    "multi-agent patterns: %s failed for work_order=%s (%s) — continuing with remaining patterns",
                    name, work_order_id, exc,
                )
        logger.info("multi-agent patterns complete: work_order=%s", work_order_id)
