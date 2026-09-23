"""Multi-agent pattern agents for exercising 4 of the new optimization rules.

Each class is purpose-built to produce the exact Langfuse observation shape
that the corresponding AIE rule needs to detect. All rules require a minimum
sample size (lowered in run_workload.py via env vars) and ~20+ matching
observations, so run_workload calls these across every scenario x env.

Hierarchy linking: LiteLLM's Langfuse callback accepts ``generation_id`` and
``parent_observation_id`` in extra_body.metadata. Since ae.instrument()'s
_prepare uses setdefault (caller wins), pre-populating these fields means AEP
tags are merged in WITHOUT overwriting the hierarchy fields — no SDK changes
needed.

Rule -> agent mapping:
  multi_agent_context_optimization      -> HopGrowthOrchestrator
  multi_agent_orchestration_optimization -> ContextDuplicationOrchestrator
  swarm_duplicate_work_detection        -> SwarmExtractionOrchestrator
  verbose_output_detection              -> NarratedDecisionAgent

NOTE: reasoning_effort_tuning is intentionally NOT implemented here — no
reasoning-capable Azure model is deployed (only tier-low/tier-mid/tier-high,
none of which report reasoning tokens), so that rule cannot trigger and is
skipped entirely for this example.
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
#   hop-1 (intake-hop)   — short input: just the raw dispute/loan narrative
#   hop-2 (enrich-hop)   — hop-1 output + original narrative + extra policy docs
#   hop-3 (decision-hop) — hop-2 output + all prior + servicing guidance
# All three share one trace_id; hop-2 is a child of hop-1, hop-3 of hop-2.
# ---------------------------------------------------------------------------

_HOP1_SYS = (
    "You are a retail banking case intake parser. Extract key facts from the "
    "customer narrative as compact JSON: {customer_id, product_type, "
    "case_category, severity_hint}."
)

_HOP2_SYS = (
    "You are a retail banking case enrichment analyst. Given the raw intake "
    "JSON plus the original narrative and the additional account-servicing "
    "context below, produce an enriched JSON record adding: {relationship_flags, "
    "exposure_notes, escalation_flag, missing_docs_list}. Return JSON only, no prose."
)

_HOP3_SYS = (
    "You are a senior retail banking decision analyst. Given the full enriched "
    "case record, the raw intake, the original narrative, the account-servicing "
    "context, and the resolution-methodology reference below, produce a final "
    "decision JSON: {resolution_recommendation_usd, servicing_queue, "
    "regulatory_deadline_days, next_actions, banker_notes}. Return JSON only, no prose."
)

# Deliberately voluminous account-servicing context injected at hop-2 and
# hop-3 to drive the input-token growth ratio well above the 1.5x threshold.
_SERVICING_CONTEXT = (
    "ACCOUNT SERVICING CONTEXT: Relationship tier premier-eligible, primary "
    "checking opened 2019-06-02, average ledger balance $18,400, direct deposit "
    "active, autopay on two revolving lines. Card product: cashback rewards, "
    "credit line $12,000, current utilization 34%. Savings goal tracker active "
    "for home down payment. No prior disputes in the past 24 months. Overdraft "
    "protection linked to savings, never triggered. Digital-banking enrollment "
    "complete, biometric login enabled, mobile-deposit limit $5,000. Statement "
    "delivery: paperless. Household includes joint account holder, KYC refreshed "
    "2025-11-02. Preferred branch: downtown flagship. Contact preference: "
    "secure message first, phone as fallback."
)
_SERVICING_CONTEXT = "\n\n".join([_SERVICING_CONTEXT] * 20)

_RESOLUTION_METHODOLOGY = (
    "RESOLUTION METHODOLOGY: Initial resolution recommendations must be "
    "realistic and documented. For disputed-transaction cases, estimate: "
    "provisional credit eligibility, merchant recovery likelihood, Reg E/Reg Z "
    "timing constraints, documentation completeness, and customer-communication "
    "cadence. For lending cases, estimate: affordability confirmation, "
    "compensating-factor strength, and exception-approval likelihood. Net "
    "recommendation = weighted assessment of the above factors less any "
    "unresolved documentation gaps. Document rationale in the case file before "
    "finalizing the recommendation."
)


class HopGrowthOrchestrator:
    """Three-hop sequential chain. TRIGGER -> multi_agent_context_optimization."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        narrative = scenario["narrative"]
        customer_id = scenario["customer_id"]
        trace_id = str(uuid7())

        hop1_id = _new_obs_id()
        hop2_id = _new_obs_id()
        hop3_id = _new_obs_id()

        # hop-1: compact intake — short input
        async with ae.task(
            feature="banking-case-chain-analysis",
            usecase="chain-intake-hop",
            agent="chain-intake-agent",
        ):
            r1 = await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _HOP1_SYS},
                    {"role": "user", "content": f"Customer {customer_id}: {narrative}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=hop1_id)},
            )
        hop1_out = r1.choices[0].message.content or ""

        # hop-2: enrichment — input ~ hop-1 input + hop-1 output + servicing context (~2x+)
        async with ae.task(
            feature="banking-case-chain-analysis",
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
                            f"ORIGINAL NARRATIVE:\n{narrative}\n\n"
                            f"HOP-1 INTAKE JSON:\n{hop1_out}\n\n"
                            f"{_SERVICING_CONTEXT}"
                        ),
                    },
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=hop2_id, parent_obs_id=hop1_id)},
            )
        hop2_out = r2.choices[0].message.content or ""

        # hop-3: decision — input ~ all prior + resolution methodology (~2x+ over hop-2)
        async with ae.task(
            feature="banking-case-chain-analysis",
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
                            f"ORIGINAL NARRATIVE:\n{narrative}\n\n"
                            f"HOP-1 INTAKE JSON:\n{hop1_out}\n\n"
                            f"HOP-2 ENRICHED JSON:\n{hop2_out}\n\n"
                            f"{_SERVICING_CONTEXT}\n\n"
                            f"{_RESOLUTION_METHODOLOGY}"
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
# full case context. Three specialist sub-agents are then spawned and each
# receives that same full system prompt verbatim (plus their narrow sub-task),
# causing >50% word overlap with the orchestrator's input.
# ---------------------------------------------------------------------------

_ORCH_SHARED_CONTEXT = (
    "BANKING CASE ORCHESTRATION CONTEXT: You are a senior retail banking "
    "orchestrator responsible for routing customer cases to the correct "
    "specialist. You have full access to the case file including: account "
    "details, relationship tenure, product holdings, dispute history, "
    "fraud signals, affordability posture, and regulatory deadlines. Your "
    "routing decisions directly affect servicing cost, customer satisfaction "
    "scores, and compliance outcomes. Every specialist you invoke receives "
    "this full context so they can act without re-reading the original file. "
    "Maintain audit-trail discipline: each specialist response must include "
    "their agent ID and timestamp. Do not truncate the context when "
    "forwarding to specialists — completeness is required."
)
_ORCH_SHARED_CONTEXT = "\n\n".join([_ORCH_SHARED_CONTEXT] * 20)


class ContextDuplicationOrchestrator:
    """Orchestrator that forwards its full context verbatim to each specialist.
    TRIGGER -> multi_agent_orchestration_optimization."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        customer_id = scenario["customer_id"]
        narrative = scenario["narrative"]
        trace_id = str(uuid7())

        parent_obs_id = _new_obs_id()
        child1_id = _new_obs_id()
        child2_id = _new_obs_id()
        child3_id = _new_obs_id()

        # Parent orchestrator call — routes the case with full shared context
        async with ae.task(
            feature="banking-multi-specialist",
            usecase="orchestrator-routing",
            agent="banking-case-orchestrator",
        ):
            r_parent = await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _ORCH_SHARED_CONTEXT},
                    {
                        "role": "user",
                        "content": (
                            f"Customer {customer_id}. Case: {narrative}. "
                            "Route this case to: credit-specialist, "
                            "fraud-specialist, and servicing-specialist. "
                            "Return JSON: {routing_decision, priority, specialists}."
                        ),
                    },
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=parent_obs_id)},
            )
        _ = r_parent.choices[0].message.content or ""

        # Child 1: credit specialist — receives full orchestrator system prompt verbatim
        async with ae.task(
            feature="banking-multi-specialist",
            usecase="credit-specialist-analysis",
            agent="credit-specialist",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            _ORCH_SHARED_CONTEXT  # verbatim — creates the overlap
                            + " SPECIALIST ROLE: You are the credit specialist. "
                            "Analyze creditworthiness, affordability, and exception eligibility."
                        ),
                    },
                    {"role": "user", "content": f"Customer {customer_id}: {narrative}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=child1_id, parent_obs_id=parent_obs_id)},
            )

        # Child 2: fraud specialist — same full context forwarded verbatim
        async with ae.task(
            feature="banking-multi-specialist",
            usecase="fraud-specialist-analysis",
            agent="fraud-specialist",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            _ORCH_SHARED_CONTEXT  # verbatim — creates the overlap
                            + " SPECIALIST ROLE: You are the fraud specialist. "
                            "Assess account-takeover risk, mule indicators, and exposure."
                        ),
                    },
                    {"role": "user", "content": f"Customer {customer_id}: {narrative}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=child2_id, parent_obs_id=parent_obs_id)},
            )

        # Child 3: servicing specialist — same full context forwarded verbatim
        async with ae.task(
            feature="banking-multi-specialist",
            usecase="servicing-specialist-analysis",
            agent="servicing-specialist",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            _ORCH_SHARED_CONTEXT  # verbatim — creates the overlap
                            + " SPECIALIST ROLE: You are the servicing specialist. "
                            "Recommend resolution amount, servicing queue, and next actions."
                        ),
                    },
                    {"role": "user", "content": f"Customer {customer_id}: {narrative}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=child3_id, parent_obs_id=parent_obs_id)},
            )


# ---------------------------------------------------------------------------
# Rule: swarm_duplicate_work_detection
# TRIGGER: mean output near-duplicate rate among sibling observations > 0.6.
#
# Pattern: An orchestrator spawns 3 independent extraction agents in parallel,
# each receiving the same case document and asked to extract the same
# structured facts (customer ID, product type, account flags). They produce
# near-identical JSON outputs — the inefficiency the rule detects.
# ---------------------------------------------------------------------------

_SWARM_SYS = (
    "You are a retail banking case data-extraction agent. Extract exactly "
    "these fields from the case document and return them as JSON only, no "
    "preamble: {customer_id, account_id, product_type, case_category, "
    "case_date, user_segment, severity_tier, fraud_flags, escalation_required}. "
    "Use null for any field not present in the document."
)


class SwarmExtractionOrchestrator:
    """Spawns 3 sibling extraction agents on the same document.
    TRIGGER -> swarm_duplicate_work_detection."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        case_doc = (
            f"Customer ID: {scenario['customer_id']}. "
            f"Account: {scenario['account_id']}. "
            f"Product: {scenario['product_type']}. "
            f"Case: {scenario['narrative']}\n\n"
            f"{_SERVICING_CONTEXT}"
        )
        trace_id = str(uuid7())
        parent_obs_id = _new_obs_id()

        # Orchestrator: routing decision (parent observation)
        async with ae.task(
            feature="banking-swarm-extraction",
            usecase="swarm-routing",
            agent="swarm-coordinator",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": "You are a banking case routing coordinator. Decide which extraction agents to launch. Return JSON: {agents: ['extractor-a', 'extractor-b', 'extractor-c'], reason}."},
                    {"role": "user", "content": f"Route extraction for: {scenario['customer_id']}"},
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
                feature="banking-swarm-extraction",
                usecase="swarm-entity-extraction",
                agent=agent_name,
            ):
                await self._client.chat.completions.create(
                    model="tier-mid",
                    messages=[
                        {"role": "system", "content": _SWARM_SYS},
                        {"role": "user", "content": case_doc},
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
# ---------------------------------------------------------------------------

_NARRATED_DECISION_SYS = (
    "You are a knowledgeable retail banking advisor helping bankers "
    "understand case decisions. Every response MUST follow this exact "
    "two-part structure, in order:\n"
    "1. A plain-language explanation of at least 6 full sentences covering "
    "the case facts, relationship context, risk rationale, and recommended "
    "next action — written for a banker who has not read the case file yet.\n"
    "2. After that explanation, and only after it, the structured JSON object.\n"
    "Never begin your reply with '{' or any JSON syntax. Do not use "
    "structured output mode. Do not compress or omit the explanation for "
    "brevity — the banker relies on it to sanity-check your JSON before "
    "acting on it.\n\n"
    "Example shape (do not reuse this content, just the structure):\n"
    "\"This case involves a disputed card transaction reported shortly after "
    "the customer noticed unfamiliar online-banking activity. Based on the "
    "narrative, the transaction pattern is consistent with account-takeover "
    "fraud rather than customer error, and the relationship history shows no "
    "prior disputes. The disputed amount is modest relative to the account's "
    "typical balance, which supports a low-friction resolution path. Given "
    "the fraud indicators, this should be escalated to the fraud-operations "
    "queue rather than handled as a routine merchant dispute. I recommend "
    "issuing provisional credit while the investigation proceeds and "
    "notifying the customer of expected timing.\n\n"
    "{\"severity_tier\": \"...\", \"resolution_recommendation_usd\": ..., "
    "\"escalation_required\": ..., \"next_action\": \"...\"}\""
)


class NarratedDecisionAgent:
    """Produces JSON wrapped in prose preamble. TRIGGER -> verbose_output_detection."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        async with ae.task(
            feature="banking-narrated-decision",
            usecase="advisor-case-narration",
            agent="decision-narration-advisor",
        ):
            await self._client.chat.completions.create(
                model="tier-low",
                # Deliberately NOT using response_format={"type": "json_object"}
                messages=[
                    {"role": "system", "content": _NARRATED_DECISION_SYS},
                    {
                        "role": "user",
                        "content": (
                            f"Please analyze this case for me: {scenario['narrative']} "
                            f"Disputed/requested amount: ${scenario.get('disputed_amount') or scenario.get('requested_amount', 0):,}. "
                            "Provide your analysis and then give me a JSON with: "
                            "{severity_tier, resolution_recommendation_usd, "
                            "escalation_required, next_action}."
                        ),
                    },
                ],
            )


# ---------------------------------------------------------------------------
# Orchestrator that runs all 4 patterns for one scenario
# ---------------------------------------------------------------------------

class MultiAgentPatternsOrchestrator:
    """Runs all four multi-agent inefficiency patterns for one banking scenario.

    Called from run_workload.py after the existing BankingOrchestrator so the
    same project accumulates both the baseline rule signals and the new ones.
    """

    def __init__(self) -> None:
        client = ae.instrument(AsyncOpenAI(http_client=_HTTP_CLIENT))
        self.hop_growth = HopGrowthOrchestrator(client)
        self.ctx_dup = ContextDuplicationOrchestrator(client)
        self.swarm = SwarmExtractionOrchestrator(client)
        self.narrated_decision = NarratedDecisionAgent(client)

    async def run(self, scenario: dict[str, Any]) -> None:
        customer_id = scenario["customer_id"]
        logger.info("multi-agent patterns: customer=%s", customer_id)
        # Each pattern runs independently — a deployment or transient API error
        # must not abort the remaining patterns, the rest of the scenario loop,
        # or the final ae.flush() that ships already-recorded traces.
        patterns: list[tuple[str, Any]] = [
            ("hop_growth", self.hop_growth),
            ("ctx_dup", self.ctx_dup),
            ("swarm", self.swarm),
            ("narrated_decision", self.narrated_decision),
        ]
        for name, pattern in patterns:
            try:
                await pattern.run(scenario)
            except Exception as exc:  # noqa: BLE001 -- isolate per-pattern failures
                logger.warning(
                    "multi-agent patterns: %s failed for customer=%s (%s) — continuing with remaining patterns",
                    name, customer_id, exc,
                )
        logger.info("multi-agent patterns complete: customer=%s", customer_id)
