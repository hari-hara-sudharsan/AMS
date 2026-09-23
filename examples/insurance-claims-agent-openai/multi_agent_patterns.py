"""Multi-agent pattern agents for exercising the 5 new optimization rules.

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
  multi_agent_context_optimization     → HopGrowthOrchestrator
  multi_agent_orchestration_optimization → ContextDuplicationOrchestrator
  swarm_duplicate_work_detection       → SwarmExtractionOrchestrator
  reasoning_effort_tuning              → ReasoningEffortAgent
  verbose_output_detection             → VerboseOutputAgent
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
#   hop-1 (intake-hop)    — short input: just the raw claim snippet
#   hop-2 (enrich-hop)    — hop-1 output + original snippet + extra docs
#   hop-3 (decision-hop)  — hop-2 output + all prior + reserve guidance
# All three share one trace_id; hop-2 is a child of hop-1, hop-3 of hop-2.
# ---------------------------------------------------------------------------

_HOP1_SYS = (
    "You are a claims intake parser. Extract key facts from the claim snippet "
    "as compact JSON: {claim_id, loss_type, jurisdiction, severity_hint}."
)

_HOP2_SYS = (
    "You are a claims enrichment analyst. Given the raw intake JSON plus the "
    "original snippet and the additional policy context below, produce an "
    "enriched JSON record adding: {coverages_in_play, deductible_notes, "
    "subrogation_flag, missing_docs_list}. Return JSON only, no prose."
)

_HOP3_SYS = (
    "You are a senior claims decision analyst. Given the full enriched claim "
    "record, the raw intake, the original snippet, the policy context, and the "
    "reserve-setting methodology reference below, produce a final decision JSON: "
    "{reserve_recommendation_usd, assignment_queue, regulatory_deadline_days, "
    "next_actions, adjuster_notes}. Return JSON only, no prose."
)

# Deliberately verbose policy context injected at hop-2 and hop-3 to drive
# the input-token growth ratio well above the 1.5x threshold.
_POLICY_CONTEXT = (
    "POLICY CONTEXT: HO-3 special form, Coverage A $385,000, Coverage C $154,000, "
    "Coverage D $77,000. All-other-perils deductible $2,500. Named-storm deductible "
    "2% of Coverage A. Water-backup endorsement included, $10,000 sublimit. "
    "Mold sublimit $15,000. Replacement-cost contents elected. Mortgagee: First "
    "National Bank. Policy inception 2021-03-15, renewal 2026-03-15. No prior "
    "water claims in the past five years. Insured has direct-bill autopay active. "
    "ISO territory 0412. Dwelling construction: masonry veneer, 2004 build. "
    "Roof: architectural shingle, replaced 2019. Electrical: 200A main panel, "
    "no knob-and-tube. Plumbing: PVC supply lines throughout, updated 2018."
)
_POLICY_CONTEXT = "\n\n".join([_POLICY_CONTEXT] * 20)

_RESERVE_METHODOLOGY = (
    "RESERVE METHODOLOGY: Initial reserves must be realistic and documented. "
    "For homeowners water losses, estimate: mitigation vendor invoice (category "
    "2 water, class 3 drying), structural repairs (drywall, flooring, cabinet "
    "toe-kicks), ALE at actual reasonable hotel rate × estimated displacement "
    "days, contents replacement at RC less deductible, mold testing allowance "
    "$750, and a 15% contingency for supplement. Net reserve = sum of components "
    "less applicable deductible. Document rationale in the claim diary before "
    "setting the initial reserve."
)


class HopGrowthOrchestrator:
    """Three-hop sequential chain. TRIGGER → multi_agent_context_optimization."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        snippet = scenario["loss_description"]
        claim_id = scenario["claim_id"]
        trace_id = str(uuid7())

        hop1_id = _new_obs_id()
        hop2_id = _new_obs_id()
        hop3_id = _new_obs_id()

        # hop-1: compact intake — short input
        async with ae.task(
            feature="claim-chain-analysis",
            usecase="chain-intake-hop",
            agent="chain-intake-agent",
        ):
            r1 = await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _HOP1_SYS},
                    {"role": "user", "content": f"Claim {claim_id}: {snippet}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=hop1_id)},
            )
        hop1_out = r1.choices[0].message.content or ""

        # hop-2: enrichment — input ≈ hop-1 input + hop-1 output + policy context (~2×+)
        async with ae.task(
            feature="claim-chain-analysis",
            usecase="chain-enrich-hop",
            agent="chain-enrichment-agent",
        ):
            r2 = await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _HOP2_SYS},
                    {
                        "role": "user",
                        "content": (
                            f"ORIGINAL SNIPPET:\n{snippet}\n\n"
                            f"HOP-1 INTAKE JSON:\n{hop1_out}\n\n"
                            f"{_POLICY_CONTEXT}"
                        ),
                    },
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=hop2_id, parent_obs_id=hop1_id)},
            )
        hop2_out = r2.choices[0].message.content or ""

        # hop-3: decision — input ≈ all prior + reserve methodology (~2×+ over hop-2)
        async with ae.task(
            feature="claim-chain-analysis",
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
                            f"ORIGINAL SNIPPET:\n{snippet}\n\n"
                            f"HOP-1 INTAKE JSON:\n{hop1_out}\n\n"
                            f"HOP-2 ENRICHED JSON:\n{hop2_out}\n\n"
                            f"{_POLICY_CONTEXT}\n\n"
                            f"{_RESERVE_METHODOLOGY}"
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
# full claim context. Three specialist sub-agents are then spawned and each
# receives that same full system prompt verbatim (plus their narrow sub-task),
# causing >50% word overlap with the orchestrator's input.
# ---------------------------------------------------------------------------

_ORCH_SHARED_CONTEXT = (
    "CLAIMS ORCHESTRATION CONTEXT: You are a senior claims orchestrator "
    "responsible for routing insurance claims to the correct specialist. "
    "You have full access to the claim file including: policy details, "
    "loss facts, coverage analysis, liability posture, injury status, "
    "subrogation indicators, fraud signals, and regulatory deadlines. "
    "Your routing decisions directly affect indemnity spend, customer "
    "satisfaction scores, and compliance outcomes. Every specialist you "
    "invoke receives this full context so they can act without re-reading "
    "the original file. Maintain audit-trail discipline: each specialist "
    "response must include their agent ID and timestamp. Do not truncate "
    "the context when forwarding to specialists — completeness is required."
)
_ORCH_SHARED_CONTEXT = "\n\n".join([_ORCH_SHARED_CONTEXT] * 20)


class ContextDuplicationOrchestrator:
    """Orchestrator that forwards its full context verbatim to each specialist.
    TRIGGER → multi_agent_orchestration_optimization."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        claim_id = scenario["claim_id"]
        snippet = scenario["loss_description"]
        trace_id = str(uuid7())

        parent_obs_id = _new_obs_id()
        child1_id = _new_obs_id()
        child2_id = _new_obs_id()
        child3_id = _new_obs_id()

        # Parent orchestrator call — routes the claim with full shared context
        async with ae.task(
            feature="claim-multi-specialist",
            usecase="orchestrator-routing",
            agent="claims-orchestrator",
        ):
            r_parent = await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _ORCH_SHARED_CONTEXT},
                    {
                        "role": "user",
                        "content": (
                            f"Claim {claim_id}. Loss: {snippet}. "
                            "Route this claim to: coverage-specialist, "
                            "liability-specialist, and settlement-specialist. "
                            "Return JSON: {routing_decision, priority, specialists}."
                        ),
                    },
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=parent_obs_id)},
            )
        _ = r_parent.choices[0].message.content or ""

        # Child 1: coverage specialist — receives full orchestrator system prompt verbatim
        async with ae.task(
            feature="claim-multi-specialist",
            usecase="coverage-specialist-analysis",
            agent="coverage-specialist",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            _ORCH_SHARED_CONTEXT  # verbatim — creates the overlap
                            + " SPECIALIST ROLE: You are the coverage specialist. "
                            "Analyze applicable coverages, exclusions, and deductibles."
                        ),
                    },
                    {"role": "user", "content": f"Claim {claim_id}: {snippet}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=child1_id, parent_obs_id=parent_obs_id)},
            )

        # Child 2: liability specialist — same full context forwarded verbatim
        async with ae.task(
            feature="claim-multi-specialist",
            usecase="liability-specialist-analysis",
            agent="liability-specialist",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            _ORCH_SHARED_CONTEXT  # verbatim — creates the overlap
                            + " SPECIALIST ROLE: You are the liability specialist. "
                            "Assess fault allocation, comparative negligence, and exposure."
                        ),
                    },
                    {"role": "user", "content": f"Claim {claim_id}: {snippet}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=child2_id, parent_obs_id=parent_obs_id)},
            )

        # Child 3: settlement specialist — same full context forwarded verbatim
        async with ae.task(
            feature="claim-multi-specialist",
            usecase="settlement-specialist-analysis",
            agent="settlement-specialist",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            _ORCH_SHARED_CONTEXT  # verbatim — creates the overlap
                            + " SPECIALIST ROLE: You are the settlement specialist. "
                            "Recommend reserve amount, settlement range, and next actions."
                        ),
                    },
                    {"role": "user", "content": f"Claim {claim_id}: {snippet}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=child3_id, parent_obs_id=parent_obs_id)},
            )


# ---------------------------------------------------------------------------
# Rule: swarm_duplicate_work_detection
# TRIGGER: mean output near-duplicate rate among sibling observations > 0.6.
#
# Pattern: An orchestrator spawns 3 independent extraction agents in parallel,
# each receiving the same claim document and asked to extract the same structured
# facts (claim ID, loss type, coverage flags). They produce near-identical JSON
# outputs — the inefficiency the rule detects.
# ---------------------------------------------------------------------------

_SWARM_SYS = (
    "You are a claims data extraction agent. Extract exactly these fields from "
    "the claim document and return them as JSON only, no preamble: "
    "{claim_id, policy_number, line_of_business, loss_type, date_of_loss, "
    "jurisdiction, severity_tier, subrogation_potential, fraud_flags}. "
    "Use null for any field not present in the document."
)


class SwarmExtractionOrchestrator:
    """Spawns 3 sibling extraction agents on the same document.
    TRIGGER → swarm_duplicate_work_detection."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        claim_doc = (
            f"Claim ID: {scenario['claim_id']}. "
            f"Policy: {scenario['policy_number']}. "
            f"Line: {scenario['line_of_business']}. "
            f"Loss: {scenario['loss_description']}\n\n"
            f"{_POLICY_CONTEXT}"
        )
        trace_id = str(uuid7())
        parent_obs_id = _new_obs_id()

        # Orchestrator: routing decision (parent observation)
        async with ae.task(
            feature="claim-swarm-extraction",
            usecase="swarm-routing",
            agent="swarm-coordinator",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": "You are a claims routing coordinator. Decide which extraction agents to launch. Return JSON: {agents: ['extractor-a', 'extractor-b', 'extractor-c'], reason}."},
                    {"role": "user", "content": f"Route extraction for: {scenario['claim_id']}"},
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
                feature="claim-swarm-extraction",
                usecase="swarm-entity-extraction",
                agent=agent_name,
            ):
                await self._client.chat.completions.create(
                    model="tier-mid",
                    messages=[
                        {"role": "system", "content": _SWARM_SYS},
                        {"role": "user", "content": claim_doc},
                    ],
                    extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=obs_id, parent_obs_id=parent_obs_id)},
                )


# ---------------------------------------------------------------------------
# Rule: reasoning_effort_tuning
# TRIGGER: mean reasoning_tokens / (reasoning_tokens + output_tokens) > 0.5.
#
# Pattern: Uses the frontier model (tier-high) on a deliberately complex reasoning
# task. The model allocates heavy internal reasoning (thinking tokens) to a
# question that a cheaper model or lower effort level could answer correctly.
#
# KNOWN GAP: this cannot currently trigger. The only 3 Azure deployments we
# have (tier-low, tier-mid, tier-high) are plain chat models — none report
# a reasoning_tokens/completion_tokens_details usage field, which is the
# rule's only signal. LiteLLM's Langfuse callback populates usage_details
# solely from the real provider response (no metadata override hook exists
# for it), so this can't be faked from the client side either. Triggering it
# for real requires an actual reasoning-capable deployment (o-series or a
# non-"-chat" gpt-5 variant) provisioned in Azure. Until then the rule
# returns [] for this project; the workload still completes since this
# pattern is isolated.
# ---------------------------------------------------------------------------

_REASONING_SYS = (
    "You are an expert insurance coverage liability analyst. Apply multi-step "
    "legal and actuarial reasoning to determine coverage position. Consider "
    "all exclusions, endorsements, policy conditions, and jurisdiction-specific "
    "rules before reaching a conclusion. Show your full reasoning chain."
)


class ReasoningEffortAgent:
    """Uses tier-high for complex coverage reasoning."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        async with ae.task(
            feature="claim-reasoning-analysis",
            usecase="coverage-liability-reasoning",
            agent="reasoning-coverage-analyst",
        ):
            await self._client.chat.completions.create(
                model="tier-high",
                messages=[
                    {"role": "system", "content": _REASONING_SYS},
                    {
                        "role": "user",
                        "content": (
                            f"Policy: HO-3, all-perils deductible $2,500, "
                            f"water-backup endorsement $10,000 sublimit. "
                            f"Loss: {scenario['loss_description']} "
                            f"Claim amount: ${scenario['claim_amount']:,}. "
                            "Question: Does the HO-3 water-backup endorsement "
                            "respond to this loss or does the main coverage apply? "
                            "If both could apply, which sublimit controls? "
                            "What is the net indemnity after deductible? "
                            "Return JSON: {coverage_basis, sublimit_applies, "
                            "net_indemnity_usd, reasoning_summary}."
                        ),
                    },
                ],
            )


# ---------------------------------------------------------------------------
# Rule: verbose_output_detection
# TRIGGER: mean non-JSON preamble/postamble token share > 0.2 on observations
# whose output contains a JSON payload.
#
# Pattern: A conversational system prompt ("explain your reasoning, then provide
# the JSON") without response_format=json_object. The model reliably produces a
# prose explanation paragraph BEFORE the JSON block, pushing preamble share well
# above the 0.2 threshold.
# ---------------------------------------------------------------------------

_VERBOSE_SYS = (
    "You are a knowledgeable insurance claims advisor helping adjusters "
    "understand claim decisions. Every response MUST follow this exact two-part "
    "structure, in order:\n"
    "1. A plain-language explanation of at least 6 full sentences covering the "
    "loss facts, coverage reasoning, severity rationale, and recommended next "
    "action — written for an adjuster who has not read the claim file yet.\n"
    "2. After that explanation, and only after it, the structured JSON object.\n"
    "Never begin your reply with '{' or any JSON syntax. Do not use structured "
    "output mode. Do not compress or omit the explanation for brevity — the "
    "adjuster relies on it to sanity-check your JSON before acting on it.\n\n"
    "Example shape (do not reuse this content, just the structure):\n"
    "\"This claim involves a two-vehicle collision at an intersection with "
    "confirmed bodily injury to one occupant. Based on the loss description, "
    "liability appears to rest with the striking vehicle, and coverage under "
    "the policy's liability section clearly applies. The claimed amount is "
    "consistent with typical repair and medical costs for this severity of "
    "impact. Given the injury component, this should be escalated to a senior "
    "adjuster rather than handled as a routine property-damage-only claim. I "
    "recommend requesting the police report and medical records before "
    "finalizing reserves.\n\n"
    "{\"severity_tier\": \"...\", \"reserve_recommendation_usd\": ..., "
    "\"coverage_confirmed\": ..., \"next_action\": \"...\"}\""
)


class VerboseOutputAgent:
    """Produces JSON wrapped in prose preamble. TRIGGER → verbose_output_detection."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        async with ae.task(
            feature="claim-verbose-assessment",
            usecase="adjuster-claim-advisory",
            agent="verbose-advisory-agent",
        ):
            await self._client.chat.completions.create(
                model="tier-low",
                # Deliberately NOT using response_format={"type": "json_object"}
                messages=[
                    {"role": "system", "content": _VERBOSE_SYS},
                    {
                        "role": "user",
                        "content": (
                            f"Please analyze this claim for me: {scenario['loss_description']} "
                            f"Claim amount: ${scenario['claim_amount']:,}. "
                            "Provide your analysis and then give me a JSON with: "
                            "{severity_tier, reserve_recommendation_usd, "
                            "coverage_confirmed, next_action}."
                        ),
                    },
                ],
            )


# ---------------------------------------------------------------------------
# Orchestrator that runs all 5 patterns for one scenario
# ---------------------------------------------------------------------------

class MultiAgentPatternsOrchestrator:
    """Runs all five multi-agent inefficiency patterns for one claim scenario.

    Called from run_workload.py after the existing ClaimsOrchestrator so the
    same project accumulates both the baseline rule signals and the new ones.
    """

    def __init__(self) -> None:
        client = ae.instrument(AsyncOpenAI(http_client=_HTTP_CLIENT))
        self.hop_growth = HopGrowthOrchestrator(client)
        self.ctx_dup = ContextDuplicationOrchestrator(client)
        self.swarm = SwarmExtractionOrchestrator(client)
        self.reasoning = ReasoningEffortAgent(client)
        self.verbose = VerboseOutputAgent(client)

    async def run(self, scenario: dict[str, Any]) -> None:
        claim_id = scenario["claim_id"]
        logger.info("multi-agent patterns: claim=%s", claim_id)
        # Each pattern runs independently — a deployment or transient API error
        # must not abort the remaining patterns, the rest of the scenario loop,
        # or the final ae.flush() that ships already-recorded traces.
        patterns: list[tuple[str, Any]] = [
            ("hop_growth", self.hop_growth),
            ("ctx_dup", self.ctx_dup),
            ("swarm", self.swarm),
            ("reasoning", self.reasoning),
            ("verbose", self.verbose),
        ]
        for name, pattern in patterns:
            try:
                await pattern.run(scenario)
            except Exception as exc:  # noqa: BLE001 -- isolate per-pattern failures
                logger.warning(
                    "multi-agent patterns: %s failed for claim=%s (%s) — continuing with remaining patterns",
                    name, claim_id, exc,
                )
        logger.info("multi-agent patterns complete: claim=%s", claim_id)
