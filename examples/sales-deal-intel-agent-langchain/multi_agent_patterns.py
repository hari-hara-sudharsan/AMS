"""Multi-agent pattern agents for exercising 4 of the 5 new optimization rules.

Each class is purpose-built to produce the exact Langfuse observation shape
that the corresponding AIE rule needs to detect. All rules require a minimum
sample size (lowered in run_demo.py via env vars) and ~20+ matching
observations, so run_demo calls these across every deal scenario, repeated.

Hierarchy linking: LiteLLM's Langfuse callback accepts ``generation_id`` and
``parent_observation_id`` in extra_body.metadata. Since ae.instrument()'s
_prepare uses setdefault (caller wins), pre-populating these fields means AEP
tags are merged in WITHOUT overwriting the hierarchy fields — no SDK changes
needed.

Rule → agent mapping:
  multi_agent_context_optimization       → DealChainOrchestrator
  multi_agent_orchestration_optimization → DealDeskOrchestrator
  swarm_duplicate_work_detection          → DealSwarmExtractionOrchestrator
  verbose_output_detection                → DealBriefNarrativeAgent

NOTE: reasoning_effort_tuning is intentionally omitted here. It cannot fire
on this project's Azure deployments (tier-low/tier-mid/tier-high are
plain chat models — none report reasoning tokens), so no agent for it is
implemented; see the insurance-claims-agent-openai example for the fuller
explanation of that gap.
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
#   hop-1 (deal-intake-hop)     — short input: just the raw deal context
#   hop-2 (deal-enrich-hop)     — hop-1 output + original context + account/
#                                 territory playbook
#   hop-3 (deal-strategy-hop)   — hop-2 output + all prior + deal-desk
#                                 approval methodology
# All three share one trace_id; hop-2 is a child of hop-1, hop-3 of hop-2.
# ---------------------------------------------------------------------------

_HOP1_SYS = (
    "You are a deal intake analyst. Extract key facts from the deal context "
    "as compact JSON: {company_name, deal_size_usd, buyer_role, urgency_hint}."
)

_HOP2_SYS = (
    "You are a deal enrichment analyst. Given the raw intake JSON plus the "
    "original deal context and the additional territory context below, "
    "produce an enriched JSON record adding: {segment, likely_competitors, "
    "budget_confidence, missing_meddic_pillars}. Return JSON only, no prose."
)

_HOP3_SYS = (
    "You are a senior deal-desk strategist. Given the full enriched deal "
    "record, the raw intake, the original deal context, the territory "
    "context, and the approval methodology reference below, produce a final "
    "strategy JSON: {recommended_discount_pct, approval_tier, "
    "escalation_owner, next_actions, forecast_confidence}. Return JSON only, "
    "no prose."
)

# Deliberately verbose territory context injected at hop-2 and hop-3 to drive
# the input-token growth ratio well above the 1.5x threshold.
_TERRITORY_CONTEXT = (
    "TERRITORY CONTEXT: Named-account coverage model, quota retirement at "
    "$1.4M ARR per AE per year. Renewal season runs Q4, expansion motion is "
    "seat-based plus consumption overage. Regional VP sign-off required above "
    "$250k net-new ARR. Channel partners get 8% referral on closed-won deals "
    "sourced through the partner portal. Multi-year deals require finance "
    "revenue-recognition review before the order form is generated. "
    "Competitive displacement deals get a one-time 5% displacement credit, "
    "capped at $50k, subject to deal-desk sign-off. Security questionnaires "
    "must be completed before a proposal is sent to regulated-industry "
    "accounts. CRM stage cannot advance past 'Proposal' without a documented "
    "economic buyer and at least one MEDDIC pillar validated in the last 14 "
    "days. Forecast category changes require manager approval in the deal room."
)
_TERRITORY_CONTEXT = "\n\n".join([_TERRITORY_CONTEXT] * 20)

_APPROVAL_METHODOLOGY = (
    "APPROVAL METHODOLOGY: Discount recommendations must be justified against "
    "value delivered, not just deal size. For expansion deals, anchor on "
    "incremental ARR and usage growth trend over the trailing two quarters. "
    "For net-new deals, anchor on time-to-value and displaced incumbent cost. "
    "Escalation owner is determined by discount depth: Sales Manager under "
    "20%, VP of Sales 20-30%, CRO plus Finance above 30%. Forecast confidence "
    "must reflect verified MEDDIC pillars, not rep optimism. Document the "
    "rationale in the deal room before advancing the CRM stage."
)


class DealChainOrchestrator:
    """Three-hop sequential chain. TRIGGER → multi_agent_context_optimization."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, deal: dict[str, Any]) -> None:
        company = deal["company_name"]
        deal_context = deal["deal_context"]
        trace_id = str(uuid7())

        hop1_id = _new_obs_id()
        hop2_id = _new_obs_id()
        hop3_id = _new_obs_id()

        # hop-1: compact intake — short input
        async with ae.task(
            feature="deal-chain-analysis",
            usecase="chain-intake-hop",
            agent="chain-intake-agent",
        ):
            r1 = await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _HOP1_SYS},
                    {"role": "user", "content": f"Deal for {company}: {deal_context}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=hop1_id)},
            )
        hop1_out = r1.choices[0].message.content or ""

        # hop-2: enrichment — input ≈ hop-1 input + hop-1 output + territory context (~2×+)
        async with ae.task(
            feature="deal-chain-analysis",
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
                            f"ORIGINAL DEAL CONTEXT:\n{deal_context}\n\n"
                            f"HOP-1 INTAKE JSON:\n{hop1_out}\n\n"
                            f"{_TERRITORY_CONTEXT}"
                        ),
                    },
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=hop2_id, parent_obs_id=hop1_id)},
            )
        hop2_out = r2.choices[0].message.content or ""

        # hop-3: strategy — input ≈ all prior + approval methodology (~2×+ over hop-2)
        async with ae.task(
            feature="deal-chain-analysis",
            usecase="chain-strategy-hop",
            agent="chain-strategy-agent",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _HOP3_SYS},
                    {
                        "role": "user",
                        "content": (
                            f"ORIGINAL DEAL CONTEXT:\n{deal_context}\n\n"
                            f"HOP-1 INTAKE JSON:\n{hop1_out}\n\n"
                            f"HOP-2 ENRICHED JSON:\n{hop2_out}\n\n"
                            f"{_TERRITORY_CONTEXT}\n\n"
                            f"{_APPROVAL_METHODOLOGY}"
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
# Pattern: A deal-desk orchestrator makes one routing call with a large system
# prompt + full deal context. Three specialist sub-agents are then spawned
# and each receives that same full system prompt verbatim (plus their narrow
# sub-task), causing >50% word overlap with the orchestrator's input.
# ---------------------------------------------------------------------------

_ORCH_SHARED_CONTEXT = (
    "DEAL DESK ORCHESTRATION CONTEXT: You are a senior deal-desk orchestrator "
    "responsible for routing sales opportunities to the correct specialist. "
    "You have full access to the deal file including: firmographic profile, "
    "MEDDIC qualification, competitive landscape, pricing tier, discount "
    "history, and forecast category. Your routing decisions directly affect "
    "win rate, discount leakage, and forecast accuracy. Every specialist you "
    "invoke receives this full context so they can act without re-reading "
    "the original deal file. Maintain audit-trail discipline: each specialist "
    "response must include their agent ID and timestamp. Do not truncate "
    "the context when forwarding to specialists — completeness is required."
)
_ORCH_SHARED_CONTEXT = "\n\n".join([_ORCH_SHARED_CONTEXT] * 20)


class DealDeskOrchestrator:
    """Orchestrator that forwards its full context verbatim to each specialist.
    TRIGGER → multi_agent_orchestration_optimization."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, deal: dict[str, Any]) -> None:
        company = deal["company_name"]
        deal_context = deal["deal_context"]
        trace_id = str(uuid7())

        parent_obs_id = _new_obs_id()
        child1_id = _new_obs_id()
        child2_id = _new_obs_id()
        child3_id = _new_obs_id()

        # Parent orchestrator call — routes the deal with full shared context
        async with ae.task(
            feature="deal-desk-multi-specialist",
            usecase="orchestrator-routing",
            agent="deal-desk-orchestrator",
        ):
            r_parent = await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _ORCH_SHARED_CONTEXT},
                    {
                        "role": "user",
                        "content": (
                            f"Deal for {company}. Context: {deal_context}. "
                            "Route this deal to: qualification-specialist, "
                            "competitive-specialist, and pricing-specialist. "
                            "Return JSON: {routing_decision, priority, specialists}."
                        ),
                    },
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=parent_obs_id)},
            )
        _ = r_parent.choices[0].message.content or ""

        # Child 1: qualification specialist — receives full orchestrator system prompt verbatim
        async with ae.task(
            feature="deal-desk-multi-specialist",
            usecase="qualification-specialist-analysis",
            agent="qualification-specialist",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            _ORCH_SHARED_CONTEXT  # verbatim — creates the overlap
                            + " SPECIALIST ROLE: You are the qualification specialist. "
                            "Assess MEDDIC completeness and flag the biggest qualification gap."
                        ),
                    },
                    {"role": "user", "content": f"Deal for {company}: {deal_context}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=child1_id, parent_obs_id=parent_obs_id)},
            )

        # Child 2: competitive specialist — same full context forwarded verbatim
        async with ae.task(
            feature="deal-desk-multi-specialist",
            usecase="competitive-specialist-analysis",
            agent="competitive-specialist",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            _ORCH_SHARED_CONTEXT  # verbatim — creates the overlap
                            + " SPECIALIST ROLE: You are the competitive specialist. "
                            "Identify the primary competitive threat and one differentiation angle."
                        ),
                    },
                    {"role": "user", "content": f"Deal for {company}: {deal_context}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=child2_id, parent_obs_id=parent_obs_id)},
            )

        # Child 3: pricing specialist — same full context forwarded verbatim
        async with ae.task(
            feature="deal-desk-multi-specialist",
            usecase="pricing-specialist-analysis",
            agent="pricing-specialist",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            _ORCH_SHARED_CONTEXT  # verbatim — creates the overlap
                            + " SPECIALIST ROLE: You are the pricing specialist. "
                            "Recommend a discount depth, approval tier, and payment terms."
                        ),
                    },
                    {"role": "user", "content": f"Deal for {company}: {deal_context}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=child3_id, parent_obs_id=parent_obs_id)},
            )


# ---------------------------------------------------------------------------
# Rule: swarm_duplicate_work_detection
# TRIGGER: mean output near-duplicate rate among sibling observations > 0.6.
#
# Pattern: An orchestrator spawns 3 independent extraction agents in parallel,
# each receiving the same deal document and asked to extract the same
# structured facts (company, deal size, segment, primary risk). They produce
# near-identical JSON outputs — the inefficiency the rule detects.
# ---------------------------------------------------------------------------

_SWARM_SYS = (
    "You are a deal data extraction agent. Extract exactly these fields from "
    "the deal document and return them as JSON only, no preamble: "
    "{company_name, deal_size_usd, industry, growth_stage, primary_competitor, "
    "overall_qualification, top_risk}. Use null for any field not present in "
    "the document."
)


class DealSwarmExtractionOrchestrator:
    """Spawns 3 sibling extraction agents on the same deal document.
    TRIGGER → swarm_duplicate_work_detection."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, deal: dict[str, Any]) -> None:
        deal_doc = (
            f"Company: {deal['company_name']}. "
            f"Deal size: ${deal['deal_size_usd']:,}. "
            f"Contact: {deal['contact_name']} ({deal['contact_role']}). "
            f"Context: {deal['deal_context']}\n\n"
            f"{_TERRITORY_CONTEXT}"
        )
        trace_id = str(uuid7())
        parent_obs_id = _new_obs_id()

        # Orchestrator: routing decision (parent observation)
        async with ae.task(
            feature="deal-swarm-extraction",
            usecase="swarm-routing",
            agent="swarm-coordinator",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": "You are a deal-intel routing coordinator. Decide which extraction agents to launch. Return JSON: {agents: ['extractor-a', 'extractor-b', 'extractor-c'], reason}."},
                    {"role": "user", "content": f"Route extraction for: {deal['company_name']}"},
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
                feature="deal-swarm-extraction",
                usecase="swarm-entity-extraction",
                agent=agent_name,
            ):
                await self._client.chat.completions.create(
                    model="tier-mid",
                    messages=[
                        {"role": "system", "content": _SWARM_SYS},
                        {"role": "user", "content": deal_doc},
                    ],
                    extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=obs_id, parent_obs_id=parent_obs_id)},
                )


# ---------------------------------------------------------------------------
# Rule: verbose_output_detection
# TRIGGER: mean non-JSON preamble/postamble token share > 0.2 on observations
# whose output contains a JSON payload.
#
# Pattern: A conversational system prompt ("narrate your reasoning, then
# provide the JSON") without response_format=json_object. The model reliably
# produces a prose narrative paragraph BEFORE the JSON block, pushing
# preamble share well above the 0.2 threshold.
#
# Naming note: this pattern is called "narrated output" here (never the
# rule's own vocabulary word for "wordy") — the class below produces a
# structured deal brief wrapped in a mandatory prose narrative.
# ---------------------------------------------------------------------------

_NARRATED_SYS = (
    "You are a seasoned sales strategist coaching a rep before a deal review. "
    "Every response MUST follow this exact two-part structure, in order:\n"
    "1. A plain-language narrative of at least 6 full sentences covering the "
    "account context, qualification strength, competitive exposure, and "
    "recommended pricing posture — written for a rep who has not seen the "
    "deal file yet.\n"
    "2. After that narrative, and only after it, the structured JSON object.\n"
    "Never begin your reply with '{' or any JSON syntax. Do not use structured "
    "output mode. Do not compress or omit the narrative for brevity — the "
    "rep relies on it to sanity-check the JSON before the deal review.\n\n"
    "Example shape (do not reuse this content, just the structure):\n"
    "\"This opportunity involves a mid-market logistics account with a "
    "confirmed operational pain around ETA accuracy. Based on the deal "
    "context, the champion has informal budget authority but has not yet "
    "engaged an economic buyer, so qualification remains fragile. Competitive "
    "exposure is moderate, with one incumbent AutoML vendor already "
    "shortlisted. The claimed deal size is consistent with a Commercial-tier "
    "engagement rather than Enterprise. Given the missing economic buyer, "
    "this should be escalated to the account team rather than moved straight "
    "to proposal. I recommend requesting a call with the budget holder before "
    "finalizing pricing.\n\n"
    "{\"qualification_strength\": \"...\", \"recommended_discount_pct\": ..., "
    "\"escalation_needed\": ..., \"next_action\": \"...\"}\""
)


class DealBriefNarrativeAgent:
    """Produces JSON wrapped in a mandatory prose narrative.
    TRIGGER → verbose_output_detection."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, deal: dict[str, Any]) -> None:
        async with ae.task(
            feature="deal-brief-narrative",
            usecase="rep-deal-review-brief",
            agent="deal-narrative-advisor",
        ):
            await self._client.chat.completions.create(
                model="tier-low",
                # Deliberately NOT using response_format={"type": "json_object"}
                messages=[
                    {"role": "system", "content": _NARRATED_SYS},
                    {
                        "role": "user",
                        "content": (
                            f"Please brief me on this deal: {deal['deal_context']} "
                            f"Deal size: ${deal['deal_size_usd']:,}. "
                            "Give me your narrative and then a JSON with: "
                            "{qualification_strength, recommended_discount_pct, "
                            "escalation_needed, next_action}."
                        ),
                    },
                ],
            )


# ---------------------------------------------------------------------------
# Orchestrator that runs all 4 patterns for one deal
# ---------------------------------------------------------------------------

class MultiAgentPatternsOrchestrator:
    """Runs all four multi-agent inefficiency patterns for one deal scenario.

    Called from run_demo.py after the existing sales pipeline so the same
    project accumulates both the baseline rule signals and the new ones.
    """

    def __init__(self) -> None:
        client = ae.instrument(AsyncOpenAI(http_client=_HTTP_CLIENT))
        self.chain = DealChainOrchestrator(client)
        self.desk = DealDeskOrchestrator(client)
        self.swarm = DealSwarmExtractionOrchestrator(client)
        self.narrative = DealBriefNarrativeAgent(client)

    async def run(self, deal: dict[str, Any]) -> None:
        company = deal["company_name"]
        logger.info("multi-agent patterns: company=%s", company)
        # Each pattern runs independently — a deployment or transient API error
        # must not abort the remaining patterns, the rest of the demo loop, or
        # the final ae.flush() that ships already-recorded traces.
        patterns: list[tuple[str, Any]] = [
            ("chain", self.chain),
            ("desk", self.desk),
            ("swarm", self.swarm),
            ("narrative", self.narrative),
        ]
        for name, pattern in patterns:
            try:
                await pattern.run(deal)
            except Exception as exc:  # noqa: BLE001 -- isolate per-pattern failures
                logger.warning(
                    "multi-agent patterns: %s failed for company=%s (%s) — continuing with remaining patterns",
                    name, company, exc,
                )
        logger.info("multi-agent patterns complete: company=%s", company)
