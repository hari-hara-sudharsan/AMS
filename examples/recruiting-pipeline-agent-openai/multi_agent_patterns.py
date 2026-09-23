"""Multi-agent pattern agents for exercising 4 optimization rules.

Each class is purpose-built to produce the exact Langfuse observation shape
that the corresponding AIE rule needs to detect. All rules require a minimum
sample size (lowered in run_demo.py via env vars) and multiple matching
observations, so run_demo calls these across scenarios × repetitions.

Hierarchy linking: LiteLLM's Langfuse callback accepts ``generation_id`` and
``parent_observation_id`` in extra_body.metadata. Since ae.instrument()'s
_prepare uses setdefault (caller wins), pre-populating these fields means AEP
tags are merged in WITHOUT overwriting the hierarchy fields — no SDK changes
needed.

Rule → agent mapping:
  multi_agent_context_optimization       → HopGrowthOrchestrator
  multi_agent_orchestration_optimization → ContextDuplicationOrchestrator
  swarm_duplicate_work_detection         → SwarmExtractionOrchestrator
  verbose_output_detection (renamed)     → NarrativeWrappedOutputAgent

NOTE: reasoning_effort_tuning is intentionally skipped — none of the deployed
Azure models (tier-low, tier-mid, tier-high) report reasoning tokens, so
that rule cannot trigger and has no agent here.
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
#   hop-1 (intake-hop)   — short input: just the candidate resume summary
#   hop-2 (screen-hop)   — hop-1 output + original summary + rubric context
#   hop-3 (decision-hop) — hop-2 output + all prior + comp/leveling guidance
# All three share one trace_id; hop-2 is a child of hop-1, hop-3 of hop-2.
# ---------------------------------------------------------------------------

_HOP1_SYS = (
    "You are a candidate intake parser. Extract key facts from the resume "
    "summary as compact JSON: {candidate_name, role, level, top_skills}."
)

_HOP2_SYS = (
    "You are a candidate screening analyst. Given the raw intake JSON plus "
    "the original resume summary and the additional rubric context below, "
    "produce an enriched JSON record adding: {technical_fit_notes, "
    "experience_fit_notes, red_flags, positive_signals}. Return JSON only, "
    "no prose."
)

_HOP3_SYS = (
    "You are a senior hiring committee analyst. Given the full enriched "
    "screening record, the raw intake, the original resume summary, the "
    "rubric context, and the leveling/comp guidance reference below, produce "
    "a final decision JSON: {recommendation, level_adjustment, "
    "interview_focus_areas, comp_band_notes, next_actions}. Return JSON "
    "only, no prose."
)

# Deliberately verbose rubric context injected at hop-2 and hop-3 to drive
# the input-token growth ratio well above the 1.5x threshold.
_RUBRIC_CONTEXT = (
    "SCORING RUBRIC CONTEXT: Technical fit scored 0-100 against role "
    "requirements. L3 signals: coursework projects, internship deliverables, "
    "hackathon wins, merged open-source PRs. L4 signals: shipped production "
    "features, end-to-end ownership, 18+ month tenures. L5 signals: "
    "cross-team influence, authored RFCs, mentorship with named outcomes. "
    "L6 signals: org-wide technical direction, external publications, "
    "open-source maintainer status. Red flags: unexplained employment gaps "
    "over 6 months, three or more short tenures in 5 years, vague impact "
    "language without quantified outcomes, skills listed without project "
    "evidence, credential timeline inconsistencies. Positive signals: "
    "quantified impact tied to business outcomes, progressive scope "
    "increase across roles, cross-functional ownership with named "
    "outcomes, open-source maintainer credibility, technical writing cited "
    "by others. EEOC-safe evaluation: score only job-related criteria, "
    "never reference name, school prestige, or graduation year as an age "
    "proxy. Document rationale with specific resume evidence for every "
    "score assigned."
)
_RUBRIC_CONTEXT = "\n\n".join([_RUBRIC_CONTEXT] * 20)

_LEVELING_GUIDANCE = (
    "LEVELING & COMP GUIDANCE: Level adjustment options are as-leveled, "
    "level-up, or level-down. Level-up requires additional interview signal "
    "and compensation-committee sign-off. Level-down should include an "
    "explicit 6-month promotion path documented in the offer letter. Offer "
    "approval workflow: L3-L4 hiring-manager approval only; L5 requires "
    "hiring-manager plus engineering-VP approval; L6 requires engineering-VP "
    "plus people-VP approval; L7+ requires C-suite sign-off. Compensation "
    "bands must be checked against salary-transparency requirements for the "
    "candidate's location before finalizing the offer recommendation."
)


class HopGrowthOrchestrator:
    """Three-hop sequential chain. TRIGGER → multi_agent_context_optimization."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        resume_summary = scenario["resume_summary"]
        candidate_name = scenario["candidate_name"]
        trace_id = str(uuid7())

        hop1_id = _new_obs_id()
        hop2_id = _new_obs_id()
        hop3_id = _new_obs_id()

        # hop-1: compact intake — short input
        async with ae.task(
            feature="candidate-chain-analysis",
            usecase="chain-intake-hop",
            agent="chain-intake-agent",
        ):
            r1 = await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _HOP1_SYS},
                    {"role": "user", "content": f"Candidate {candidate_name}: {resume_summary}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=hop1_id)},
            )
        hop1_out = r1.choices[0].message.content or ""

        # hop-2: screening — input ≈ hop-1 input + hop-1 output + rubric context (~2×+)
        async with ae.task(
            feature="candidate-chain-analysis",
            usecase="chain-screen-hop",
            agent="chain-screening-agent",
        ):
            r2 = await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _HOP2_SYS},
                    {
                        "role": "user",
                        "content": (
                            f"ORIGINAL RESUME SUMMARY:\n{resume_summary}\n\n"
                            f"HOP-1 INTAKE JSON:\n{hop1_out}\n\n"
                            f"{_RUBRIC_CONTEXT}"
                        ),
                    },
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=hop2_id, parent_obs_id=hop1_id)},
            )
        hop2_out = r2.choices[0].message.content or ""

        # hop-3: decision — input ≈ all prior + leveling guidance (~2×+ over hop-2)
        async with ae.task(
            feature="candidate-chain-analysis",
            usecase="chain-decision-hop",
            agent="chain-decision-agent",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _HOP3_SYS},
                    {
                        "role": "user",
                        "content": (
                            f"ORIGINAL RESUME SUMMARY:\n{resume_summary}\n\n"
                            f"HOP-1 INTAKE JSON:\n{hop1_out}\n\n"
                            f"HOP-2 SCREENING JSON:\n{hop2_out}\n\n"
                            f"{_RUBRIC_CONTEXT}\n\n"
                            f"{_LEVELING_GUIDANCE}"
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
# full candidate context. Three specialist sub-agents are then spawned and each
# receives that same full system prompt verbatim (plus their narrow sub-task),
# causing >50% word overlap with the orchestrator's input.
# ---------------------------------------------------------------------------

_ORCH_SHARED_CONTEXT = (
    "RECRUITING ORCHESTRATION CONTEXT: You are a senior recruiting orchestrator "
    "responsible for routing candidates to the correct specialist. You have "
    "full access to the candidate file including: resume summary, target role, "
    "target level, location, prior screening notes, skill assessment history, "
    "and compensation constraints. Your routing decisions directly affect "
    "time-to-fill, candidate experience scores, and pipeline conversion "
    "outcomes. Every specialist you invoke receives this full context so they "
    "can act without re-reading the original candidate file. Maintain "
    "audit-trail discipline: each specialist response must include their "
    "agent ID and timestamp. Do not truncate the context when forwarding to "
    "specialists — completeness is required."
)
_ORCH_SHARED_CONTEXT = "\n\n".join([_ORCH_SHARED_CONTEXT] * 20)


class ContextDuplicationOrchestrator:
    """Orchestrator that forwards its full context verbatim to each specialist.
    TRIGGER → multi_agent_orchestration_optimization."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        candidate_name = scenario["candidate_name"]
        resume_summary = scenario["resume_summary"]
        trace_id = str(uuid7())

        parent_obs_id = _new_obs_id()
        child1_id = _new_obs_id()
        child2_id = _new_obs_id()
        child3_id = _new_obs_id()

        # Parent orchestrator call — routes the candidate with full shared context
        async with ae.task(
            feature="candidate-multi-specialist",
            usecase="orchestrator-routing",
            agent="recruiting-orchestrator",
        ):
            r_parent = await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _ORCH_SHARED_CONTEXT},
                    {
                        "role": "user",
                        "content": (
                            f"Candidate {candidate_name}. Resume: {resume_summary}. "
                            "Route this candidate to: skills-specialist, "
                            "leveling-specialist, and compensation-specialist. "
                            "Return JSON: {routing_decision, priority, specialists}."
                        ),
                    },
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=parent_obs_id)},
            )
        _ = r_parent.choices[0].message.content or ""

        # Child 1: skills specialist — receives full orchestrator system prompt verbatim
        async with ae.task(
            feature="candidate-multi-specialist",
            usecase="skills-specialist-analysis",
            agent="skills-specialist",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            _ORCH_SHARED_CONTEXT  # verbatim — creates the overlap
                            + " SPECIALIST ROLE: You are the skills specialist. "
                            "Analyze matched skills, adjacent skills, and skill gaps."
                        ),
                    },
                    {"role": "user", "content": f"Candidate {candidate_name}: {resume_summary}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=child1_id, parent_obs_id=parent_obs_id)},
            )

        # Child 2: leveling specialist — same full context forwarded verbatim
        async with ae.task(
            feature="candidate-multi-specialist",
            usecase="leveling-specialist-analysis",
            agent="leveling-specialist",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            _ORCH_SHARED_CONTEXT  # verbatim — creates the overlap
                            + " SPECIALIST ROLE: You are the leveling specialist. "
                            "Assess demonstrated scope against target level and recommend adjustment."
                        ),
                    },
                    {"role": "user", "content": f"Candidate {candidate_name}: {resume_summary}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=child2_id, parent_obs_id=parent_obs_id)},
            )

        # Child 3: compensation specialist — same full context forwarded verbatim
        async with ae.task(
            feature="candidate-multi-specialist",
            usecase="compensation-specialist-analysis",
            agent="compensation-specialist",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            _ORCH_SHARED_CONTEXT  # verbatim — creates the overlap
                            + " SPECIALIST ROLE: You are the compensation specialist. "
                            "Recommend comp band, bonus target, and equity range."
                        ),
                    },
                    {"role": "user", "content": f"Candidate {candidate_name}: {resume_summary}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=child3_id, parent_obs_id=parent_obs_id)},
            )


# ---------------------------------------------------------------------------
# Rule: swarm_duplicate_work_detection
# TRIGGER: mean output near-duplicate rate among sibling observations > 0.6.
#
# Pattern: An orchestrator spawns 3 independent extraction agents in parallel,
# each receiving the same candidate file and asked to extract the same
# structured facts (candidate name, role, level, skills). They produce
# near-identical JSON outputs — the inefficiency the rule detects.
# ---------------------------------------------------------------------------

_SWARM_SYS = (
    "You are a candidate data extraction agent. Extract exactly these fields "
    "from the candidate file and return them as JSON only, no preamble: "
    "{candidate_name, target_role, target_level, location, top_skills, "
    "years_experience, current_title}. Use null for any field not present "
    "in the document."
)


class SwarmExtractionOrchestrator:
    """Spawns 3 sibling extraction agents on the same candidate file.
    TRIGGER → swarm_duplicate_work_detection."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        candidate_doc = (
            f"Candidate: {scenario['candidate_name']}. "
            f"Target role: {scenario['role']}. "
            f"Level: {scenario['level']}. "
            f"Location: {scenario['location']}. "
            f"Resume: {scenario['resume_summary']}\n\n"
            f"{_RUBRIC_CONTEXT}"
        )
        trace_id = str(uuid7())
        parent_obs_id = _new_obs_id()

        # Orchestrator: routing decision (parent observation)
        async with ae.task(
            feature="candidate-swarm-extraction",
            usecase="swarm-routing",
            agent="swarm-coordinator",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": "You are a candidate-file routing coordinator. Decide which extraction agents to launch. Return JSON: {agents: ['extractor-a', 'extractor-b', 'extractor-c'], reason}."},
                    {"role": "user", "content": f"Route extraction for: {scenario['candidate_name']}"},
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
                feature="candidate-swarm-extraction",
                usecase="swarm-entity-extraction",
                agent=agent_name,
            ):
                await self._client.chat.completions.create(
                    model="tier-mid",
                    messages=[
                        {"role": "system", "content": _SWARM_SYS},
                        {"role": "user", "content": candidate_doc},
                    ],
                    extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=obs_id, parent_obs_id=parent_obs_id)},
                )


# ---------------------------------------------------------------------------
# Rule: verbose_output_detection (renamed here as "narrative-wrapped output")
# TRIGGER: mean non-JSON preamble/postamble token share > 0.2 on observations
# whose output contains a JSON payload.
#
# Pattern: A conversational system prompt ("explain your reasoning, then
# provide the JSON") without response_format=json_object. The model reliably
# produces a prose explanation paragraph BEFORE the JSON block, pushing
# preamble share well above the 0.2 threshold.
# ---------------------------------------------------------------------------

_NARRATIVE_SYS = (
    "You are a knowledgeable recruiting advisor helping hiring managers "
    "understand candidate evaluations. Every response MUST follow this "
    "exact two-part structure, in order:\n"
    "1. A plain-language explanation of at least 6 full sentences covering "
    "the candidate's background, fit rationale, leveling considerations, "
    "and recommended next action — written for a hiring manager who has "
    "not yet reviewed the candidate file.\n"
    "2. After that explanation, and only after it, the structured JSON object.\n"
    "Never begin your reply with '{' or any JSON syntax. Do not use "
    "structured output mode. Do not compress or omit the explanation for "
    "brevity — the hiring manager relies on it to sanity-check your JSON "
    "before acting on it.\n\n"
    "Example shape (do not reuse this content, just the structure):\n"
    "\"This candidate has six years of backend engineering experience with "
    "a clear track record of shipping production systems at scale. Based "
    "on the resume summary, the technical depth aligns well with the "
    "target level, and the leadership signals suggest readiness for "
    "cross-team scope. The claimed impact metrics are consistent with "
    "typical outcomes for engineers at this seniority. Given the strength "
    "of the profile, this candidate should be fast-tracked to a full "
    "interview panel rather than an additional phone screen. I recommend "
    "confirming the quantified outcomes during the technical round before "
    "finalizing the leveling decision.\n\n"
    "{\"level_fit\": \"...\", \"recommendation\": \"...\", "
    "\"interview_track\": \"...\", \"next_action\": \"...\"}\""
)


class NarrativeWrappedOutputAgent:
    """Produces JSON wrapped in prose preamble. TRIGGER → verbose_output_detection."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        async with ae.task(
            feature="candidate-narrative-assessment",
            usecase="hiring-manager-advisory",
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
                            f"Please analyze this candidate for me: {scenario['resume_summary']} "
                            f"Target role: {scenario['role']}, level: {scenario['level']}. "
                            "Provide your analysis and then give me a JSON with: "
                            "{level_fit, recommendation, interview_track, next_action}."
                        ),
                    },
                ],
            )


# ---------------------------------------------------------------------------
# Orchestrator that runs all 4 patterns for one candidate scenario
# ---------------------------------------------------------------------------

class MultiAgentPatternsOrchestrator:
    """Runs all four multi-agent inefficiency patterns for one candidate scenario.

    Called from run_demo.py after the existing RecruitingPipelineOrchestrator
    so the same project accumulates both the baseline rule signals and the
    new ones.
    """

    def __init__(self) -> None:
        client = ae.instrument(AsyncOpenAI(http_client=_HTTP_CLIENT))
        self.hop_growth = HopGrowthOrchestrator(client)
        self.ctx_dup = ContextDuplicationOrchestrator(client)
        self.swarm = SwarmExtractionOrchestrator(client)
        self.narrative = NarrativeWrappedOutputAgent(client)

    async def run(self, scenario: dict[str, Any]) -> None:
        candidate_name = scenario["candidate_name"]
        logger.info("multi-agent patterns: candidate=%s", candidate_name)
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
                    "multi-agent patterns: %s failed for candidate=%s (%s) — continuing with remaining patterns",
                    name, candidate_name, exc,
                )
        logger.info("multi-agent patterns complete: candidate=%s", candidate_name)
