"""Multi-agent pattern agents for exercising 4 optimization rules.

Each class is purpose-built to produce the exact Langfuse observation shape
that the corresponding AIE rule needs to detect. All rules require a minimum
sample size (lowered in run_workload.py via env vars) and enough matching
observations, so run_workload calls these across every scenario x env.

Hierarchy linking: LiteLLM's Langfuse callback accepts ``generation_id`` and
``parent_observation_id`` in extra_body.metadata. Since ae.instrument()'s
_prepare uses setdefault (caller wins), pre-populating these fields means AEP
tags are merged in WITHOUT overwriting the hierarchy fields -- no SDK changes
needed.

Rule -> agent mapping:
  multi_agent_context_optimization       -> HopGrowthOrchestrator
  multi_agent_orchestration_optimization -> ContextDuplicationOrchestrator
  swarm_duplicate_work_detection         -> SwarmExtractionOrchestrator
  verbose_output_detection               -> CarePlanNarrationAgent

NOTE: reasoning_effort_tuning is intentionally NOT implemented here. It
requires a reasoning-capable Azure deployment (o-series or a non-"-chat"
gpt-5 variant) that reports reasoning tokens; none of the three deployments
available (tier-low/tier-mid/tier-high) report that usage field, so the
rule can never fire against this workload. Skipped entirely per scope.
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
# TRIGGER: mean hop-over-hop input-token growth ratio > 1.5 across >=2-hop chains.
#
# Pattern: a 3-hop sequential chain where each hop carries the full prior
# output as new context, causing input tokens to roughly double each hop.
#   hop-1 (triage-hop)      -- short input: just the raw presentation snippet
#   hop-2 (history-hop)     -- hop-1 output + original snippet + reference material
#   hop-3 (care-plan-hop)   -- hop-2 output + all prior + escalation guidance
# All three share one trace_id; hop-2 is a child of hop-1, hop-3 of hop-2.
# ---------------------------------------------------------------------------

_HOP1_SYS = (
    "You are a clinical triage parser supporting a fictional training workflow. "
    "Extract key facts from the presentation snippet as compact JSON: "
    "{encounter_id, chief_concern, user_segment, acuity_hint}."
)

_HOP2_SYS = (
    "You are a clinical history analyst. Given the raw triage JSON plus the "
    "original presentation and the additional reference material below, produce "
    "an enriched JSON record adding: {relevant_history, medication_flags, "
    "allergy_flags, missing_info_list}. Return JSON only, no prose."
)

_HOP3_SYS = (
    "You are a senior care-plan analyst. Given the full enriched record, the "
    "raw triage output, the original presentation, the reference material, and "
    "the escalation-guidance reference below, produce a final care-plan JSON: "
    "{recommended_disposition, monitoring_plan, escalation_flag, "
    "follow_up_days, care_team_notes}. Return JSON only, no prose."
)

# Deliberately large reference material injected at hop-2 and hop-3 to drive
# the input-token growth ratio well above the 1.5x threshold.
_CLINICAL_REFERENCE = (
    "CLINICAL REFERENCE (fictional training material): Standard vital ranges for "
    "adults: heart rate 60-100, respiratory rate 12-20, systolic blood pressure "
    "90-140, oxygen saturation at least 95 percent on room air. Common home "
    "medication classes to review: anticoagulants, antiplatelets, insulin, "
    "sulfonylureas, opioids, benzodiazepines, antiepileptics, digoxin, "
    "antiarrhythmics. Common documentation gaps: missing dry weight for heart "
    "failure patients, missing inhaler technique assessment for asthma patients, "
    "missing adherence barriers for diabetes patients. Standard follow-up "
    "windows: cardiology 7 days post-discharge, endocrinology 30 days for "
    "medication titration, pulmonology 14 days for controller adjustment. "
    "Interpreter services must be offered whenever the preferred language is "
    "not English; document modality and interpreter identifier when used."
)
_CLINICAL_REFERENCE = "\n\n".join([_CLINICAL_REFERENCE] * 20)

_ESCALATION_GUIDANCE = (
    "ESCALATION GUIDANCE (fictional training material): Escalate to the "
    "attending or on-call specialist when any of the following are present: "
    "new altered mental status, oxygen saturation below 90 on room air, "
    "systolic blood pressure below 90, heart rate above 130 or below 45, "
    "respiratory rate above 30 or below 8, suicidal ideation with plan or "
    "intent, or a documented safety concern involving neglect or abuse. "
    "Otherwise route to the standard follow-up queue with the monitoring plan "
    "documented in the encounter note. Always record the rationale for the "
    "disposition decision before closing the encounter."
)


class HopGrowthOrchestrator:
    """Three-hop sequential chain. TRIGGER -> multi_agent_context_optimization."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        snippet = scenario["presentation"]
        encounter_id = scenario["encounter_id"]
        trace_id = str(uuid7())

        hop1_id = _new_obs_id()
        hop2_id = _new_obs_id()
        hop3_id = _new_obs_id()

        # hop-1: compact triage -- short input
        async with ae.task(
            feature="encounter-chain-analysis",
            usecase="chain-triage-hop",
            agent="chain-triage-agent",
        ):
            r1 = await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _HOP1_SYS},
                    {"role": "user", "content": f"Encounter {encounter_id}: {snippet}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=hop1_id)},
            )
        hop1_out = r1.choices[0].message.content or ""

        # hop-2: history -- input ~ hop-1 input + hop-1 output + reference (~2x+)
        async with ae.task(
            feature="encounter-chain-analysis",
            usecase="chain-history-hop",
            agent="chain-history-agent",
        ):
            r2 = await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _HOP2_SYS},
                    {
                        "role": "user",
                        "content": (
                            f"ORIGINAL PRESENTATION:\n{snippet}\n\n"
                            f"HOP-1 TRIAGE JSON:\n{hop1_out}\n\n"
                            f"{_CLINICAL_REFERENCE}"
                        ),
                    },
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=hop2_id, parent_obs_id=hop1_id)},
            )
        hop2_out = r2.choices[0].message.content or ""

        # hop-3: care-plan -- input ~ all prior + escalation guidance (~2x+ over hop-2)
        async with ae.task(
            feature="encounter-chain-analysis",
            usecase="chain-care-plan-hop",
            agent="chain-care-plan-agent",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _HOP3_SYS},
                    {
                        "role": "user",
                        "content": (
                            f"ORIGINAL PRESENTATION:\n{snippet}\n\n"
                            f"HOP-1 TRIAGE JSON:\n{hop1_out}\n\n"
                            f"HOP-2 HISTORY JSON:\n{hop2_out}\n\n"
                            f"{_CLINICAL_REFERENCE}\n\n"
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
# full encounter context. Three specialist sub-agents are then spawned and
# each receives that same full system prompt verbatim (plus their narrow
# sub-task), causing >50% word overlap with the orchestrator's input.
# ---------------------------------------------------------------------------

_ORCH_SHARED_CONTEXT = (
    "CARE COORDINATION CONTEXT (fictional training material): You are a senior "
    "care coordinator responsible for routing patient encounters to the "
    "correct specialist. You have full access to the encounter file including: "
    "presentation, vital signs, medication list, allergy history, lab results, "
    "safety-screen findings, and follow-up requirements. Your routing decisions "
    "directly affect care quality, readmission risk, and documentation "
    "completeness. Every specialist you invoke receives this full context so "
    "they can act without re-reading the original file. Maintain audit-trail "
    "discipline: each specialist response must include their agent ID and "
    "timestamp. Do not truncate the context when forwarding to specialists -- "
    "completeness is required."
)
_ORCH_SHARED_CONTEXT = "\n\n".join([_ORCH_SHARED_CONTEXT] * 20)


class ContextDuplicationOrchestrator:
    """Orchestrator that forwards its full context verbatim to each specialist.
    TRIGGER -> multi_agent_orchestration_optimization."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        encounter_id = scenario["encounter_id"]
        snippet = scenario["presentation"]
        trace_id = str(uuid7())

        parent_obs_id = _new_obs_id()
        child1_id = _new_obs_id()
        child2_id = _new_obs_id()
        child3_id = _new_obs_id()

        # Parent orchestrator call -- routes the encounter with full shared context
        async with ae.task(
            feature="encounter-multi-specialist",
            usecase="orchestrator-routing",
            agent="care-coordinator",
        ):
            r_parent = await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _ORCH_SHARED_CONTEXT},
                    {
                        "role": "user",
                        "content": (
                            f"Encounter {encounter_id}. Presentation: {snippet}. "
                            "Route this encounter to: medication-specialist, "
                            "monitoring-specialist, and follow-up-specialist. "
                            "Return JSON: {routing_decision, priority, specialists}."
                        ),
                    },
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=parent_obs_id)},
            )
        _ = r_parent.choices[0].message.content or ""

        # Child 1: medication specialist -- receives full orchestrator system prompt verbatim
        async with ae.task(
            feature="encounter-multi-specialist",
            usecase="medication-specialist-analysis",
            agent="medication-specialist",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            _ORCH_SHARED_CONTEXT  # verbatim -- creates the overlap
                            + " SPECIALIST ROLE: You are the medication specialist. "
                            "Review the medication list for interactions, duplicate "
                            "therapy, and renal-dosing concerns."
                        ),
                    },
                    {"role": "user", "content": f"Encounter {encounter_id}: {snippet}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=child1_id, parent_obs_id=parent_obs_id)},
            )

        # Child 2: monitoring specialist -- same full context forwarded verbatim
        async with ae.task(
            feature="encounter-multi-specialist",
            usecase="monitoring-specialist-analysis",
            agent="monitoring-specialist",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            _ORCH_SHARED_CONTEXT  # verbatim -- creates the overlap
                            + " SPECIALIST ROLE: You are the monitoring specialist. "
                            "Recommend vital-sign and lab monitoring cadence for the "
                            "remainder of the encounter."
                        ),
                    },
                    {"role": "user", "content": f"Encounter {encounter_id}: {snippet}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=child2_id, parent_obs_id=parent_obs_id)},
            )

        # Child 3: follow-up specialist -- same full context forwarded verbatim
        async with ae.task(
            feature="encounter-multi-specialist",
            usecase="follow-up-specialist-analysis",
            agent="follow-up-specialist",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            _ORCH_SHARED_CONTEXT  # verbatim -- creates the overlap
                            + " SPECIALIST ROLE: You are the follow-up specialist. "
                            "Recommend follow-up timing, referral needs, and return "
                            "precautions."
                        ),
                    },
                    {"role": "user", "content": f"Encounter {encounter_id}: {snippet}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=child3_id, parent_obs_id=parent_obs_id)},
            )


# ---------------------------------------------------------------------------
# Rule: swarm_duplicate_work_detection
# TRIGGER: mean output near-duplicate rate among sibling observations > 0.6.
#
# Pattern: An orchestrator spawns 3 independent extraction agents in parallel,
# each receiving the same encounter document and asked to extract the same
# structured facts (encounter ID, chief concern, disposition flags). They
# produce near-identical JSON outputs -- the inefficiency the rule detects.
# ---------------------------------------------------------------------------

_SWARM_SYS = (
    "You are a clinical data extraction agent supporting a fictional training "
    "workflow. Extract exactly these fields from the encounter document and "
    "return them as JSON only, no preamble: {encounter_id, mrn, user_segment, "
    "chief_concern, acuity_tier, abnormal_vitals_flag, medication_review_flag, "
    "safety_screen_flag}. Use null for any field not present in the document."
)


class SwarmExtractionOrchestrator:
    """Spawns 3 sibling extraction agents on the same document.
    TRIGGER -> swarm_duplicate_work_detection."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        encounter_doc = (
            f"Encounter ID: {scenario['encounter_id']}. "
            f"MRN: {scenario['mrn']}. "
            f"Segment: {scenario['user_segment']}. "
            f"Presentation: {scenario['presentation']}\n\n"
            f"{_CLINICAL_REFERENCE}"
        )
        trace_id = str(uuid7())
        parent_obs_id = _new_obs_id()

        # Orchestrator: routing decision (parent observation)
        async with ae.task(
            feature="encounter-swarm-extraction",
            usecase="swarm-routing",
            agent="swarm-coordinator",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": "You are a clinical extraction routing coordinator. Decide which extraction agents to launch. Return JSON: {agents: ['extractor-a', 'extractor-b', 'extractor-c'], reason}."},
                    {"role": "user", "content": f"Route extraction for: {scenario['encounter_id']}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=parent_obs_id)},
            )

        # Sibling extractors A, B, C -- same parent, same input, near-identical output
        for agent_name, obs_id in [
            ("extractor-agent-a", _new_obs_id()),
            ("extractor-agent-b", _new_obs_id()),
            ("extractor-agent-c", _new_obs_id()),
        ]:
            async with ae.task(
                feature="encounter-swarm-extraction",
                usecase="swarm-entity-extraction",
                agent=agent_name,
            ):
                await self._client.chat.completions.create(
                    model="tier-mid",
                    messages=[
                        {"role": "system", "content": _SWARM_SYS},
                        {"role": "user", "content": encounter_doc},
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
# Named CarePlanNarrationAgent here -- it narrates its clinical reasoning in
# prose before emitting the structured care-plan JSON.
# ---------------------------------------------------------------------------

_NARRATION_SYS = (
    "You are a knowledgeable clinical care-plan advisor supporting a fictional "
    "training workflow, helping care-team members understand encounter "
    "decisions. Every response MUST follow this exact two-part structure, in "
    "order:\n"
    "1. A plain-language explanation of at least 6 full sentences covering the "
    "presentation, relevant history, clinical reasoning, and recommended next "
    "action -- written for a care-team member who has not read the encounter "
    "file yet.\n"
    "2. After that explanation, and only after it, the structured JSON object.\n"
    "Never begin your reply with '{' or any JSON syntax. Do not use structured "
    "output mode. Do not compress or omit the explanation for brevity -- the "
    "care-team member relies on it to sanity-check your JSON before acting on "
    "it.\n\n"
    "Example shape (do not reuse this content, just the structure):\n"
    "\"This encounter involves a patient presenting with worsening shortness of "
    "breath and lower-extremity swelling consistent with a heart-failure "
    "exacerbation. Based on the presentation, the recent medication adherence "
    "gap appears to be a contributing factor, and the vital signs support a "
    "moderate-acuity disposition rather than an emergent one. The lab findings "
    "are broadly consistent with volume overload without acute kidney injury. "
    "Given the trend in weight gain and symptom onset, closer monitoring over "
    "the next 24 to 48 hours is reasonable before considering further "
    "escalation. I recommend confirming current diuretic dosing and scheduling "
    "a short-interval follow-up to reassess response to treatment.\n\n"
    "{\"acuity_tier\": \"...\", \"recommended_disposition\": \"...\", "
    "\"monitoring_required\": ..., \"follow_up_days\": ...}\""
)


class CarePlanNarrationAgent:
    """Produces JSON wrapped in prose preamble. TRIGGER -> verbose_output_detection."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        async with ae.task(
            feature="encounter-narrated-assessment",
            usecase="care-plan-advisory",
            agent="care-plan-narration-agent",
        ):
            await self._client.chat.completions.create(
                model="tier-low",
                # Deliberately NOT using response_format={"type": "json_object"}
                messages=[
                    {"role": "system", "content": _NARRATION_SYS},
                    {
                        "role": "user",
                        "content": (
                            f"Please review this encounter for me: {scenario['presentation']} "
                            f"Segment: {scenario['user_segment']}. "
                            "Provide your explanation and then give me a JSON with: "
                            "{acuity_tier, recommended_disposition, "
                            "monitoring_required, follow_up_days}."
                        ),
                    },
                ],
            )


# ---------------------------------------------------------------------------
# Orchestrator that runs all 4 patterns for one scenario
# ---------------------------------------------------------------------------

class MultiAgentPatternsOrchestrator:
    """Runs all four multi-agent inefficiency patterns for one encounter scenario.

    Called from run_workload.py after the existing PatientCareOrchestrator so
    the same project accumulates both the baseline rule signals and the new
    ones.
    """

    def __init__(self) -> None:
        client = ae.instrument(AsyncOpenAI(http_client=_HTTP_CLIENT))
        self.hop_growth = HopGrowthOrchestrator(client)
        self.ctx_dup = ContextDuplicationOrchestrator(client)
        self.swarm = SwarmExtractionOrchestrator(client)
        self.narration = CarePlanNarrationAgent(client)

    async def run(self, scenario: dict[str, Any]) -> None:
        encounter_id = scenario["encounter_id"]
        logger.info("multi-agent patterns: encounter=%s", encounter_id)
        # Each pattern runs independently -- a deployment or transient API error
        # must not abort the remaining patterns, the rest of the scenario loop,
        # or the final ae.flush() that ships already-recorded traces.
        patterns: list[tuple[str, Any]] = [
            ("hop_growth", self.hop_growth),
            ("ctx_dup", self.ctx_dup),
            ("swarm", self.swarm),
            ("narration", self.narration),
        ]
        for name, pattern in patterns:
            try:
                await pattern.run(scenario)
            except Exception as exc:  # noqa: BLE001 -- isolate per-pattern failures
                logger.warning(
                    "multi-agent patterns: %s failed for encounter=%s (%s) -- continuing with remaining patterns",
                    name, encounter_id, exc,
                )
        logger.info("multi-agent patterns complete: encounter=%s", encounter_id)
