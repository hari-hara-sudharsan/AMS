"""Multi-agent pattern agents for exercising 4 of the new optimization rules.

Each class is purpose-built to produce the exact Langfuse observation shape
that the corresponding AIE rule needs to detect. Rules require a minimum
sample size (lowered in run_demo.py via env vars) and ~20+ matching
observations, so run_demo calls these across every scenario × repetition.

Hierarchy linking: LiteLLM's Langfuse callback accepts ``generation_id`` and
``parent_observation_id`` in extra_body.metadata. Since ae.instrument()'s
_prepare uses setdefault (caller wins), pre-populating these fields means AEP
tags are merged in WITHOUT overwriting the hierarchy fields — no SDK changes
needed.

Rule → agent mapping:
  multi_agent_context_optimization       → ItineraryHopOrchestrator
  multi_agent_orchestration_optimization → ConciergeContextOrchestrator
  swarm_duplicate_work_detection          → SwarmBookingExtractionOrchestrator
  (JSON-with-preamble rule, see rules/verbose_output_detection.py)
                                          → PrefacedAdvisoryAgent

reasoning_effort_tuning is intentionally NOT implemented here: no
reasoning-capable Azure deployment exists in this environment (only
tier-low/tier-mid/tier-high, none of which report reasoning tokens), so
the rule can never fire and there is nothing useful to simulate.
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
#   hop-1 (trip-intake-hop)     — short input: just the raw trip request
#   hop-2 (itinerary-enrich-hop) — hop-1 output + original request + travel policy
#   hop-3 (booking-decision-hop) — hop-2 output + all prior + expense guidance
# All three share one trace_id; hop-2 is a child of hop-1, hop-3 of hop-2.
# ---------------------------------------------------------------------------

_HOP1_SYS = (
    "You are a trip-request intake parser. Extract key facts from the trip "
    "request as compact JSON: {destination, purpose, dates, traveler_count}."
)

_HOP2_SYS = (
    "You are an itinerary enrichment analyst. Given the raw intake JSON plus "
    "the original request and the additional travel-policy context below, "
    "produce an enriched JSON record adding: {fare_class_allowed, "
    "lodging_tier, visa_flags, preferred_carriers}. Return JSON only, no prose."
)

_HOP3_SYS = (
    "You are a senior travel-booking decision analyst. Given the full "
    "enriched itinerary record, the raw intake, the original request, the "
    "travel-policy context, and the expense-approval methodology reference "
    "below, produce a final booking-decision JSON: {approved_budget_usd, "
    "booking_queue, approval_deadline_days, next_actions, concierge_notes}. "
    "Return JSON only, no prose."
)

# Deliberately verbose travel-policy context injected at hop-2 and hop-3 to
# drive the input-token growth ratio well above the 1.5x threshold.
_TRAVEL_POLICY_CONTEXT = (
    "TRAVEL POLICY CONTEXT: Corporate travel tier standard, economy for flights "
    "under 6 hours, premium economy 6-10 hours, business over 10 hours. Hotel "
    "cap $280/night in tier-1 cities, $190/night elsewhere. Ground transfer cap "
    "$120/day. Per-diem meals $85/day domestic, $110/day international. Advance "
    "booking required 14 days for international, 7 days for domestic, exceptions "
    "need director approval. Preferred carriers: United, Delta, British Airways, "
    "JAL, TAP for earned-status continuity. Rental cars require insurance waiver "
    "confirmation. Rail preferred over short-haul flights under 3 hours in "
    "Europe and Japan. Visa/ETA costs are reimbursable with receipt. Loyalty "
    "program numbers must be attached at booking. Trip insurance mandatory for "
    "international executive travel. Lodging must be within 5 miles of the "
    "meeting venue unless no inventory is available."
)
_TRAVEL_POLICY_CONTEXT = "\n\n".join([_TRAVEL_POLICY_CONTEXT] * 20)

_EXPENSE_METHODOLOGY = (
    "EXPENSE APPROVAL METHODOLOGY: Approved budget must be realistic and "
    "documented. For international trips, estimate: round-trip airfare at the "
    "policy-allowed fare class, lodging at the nightly cap × nights, ground "
    "transfers at the daily cap × days, per-diem meals at the applicable rate "
    "× days, plus a 10% contingency for incidentals. Net approved budget = sum "
    "of components. Document rationale in the booking record before approving."
)


class ItineraryHopOrchestrator:
    """Three-hop sequential chain. TRIGGER → multi_agent_context_optimization."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        request = f"{scenario['destination']} for {scenario['purpose']}, {scenario['dates']}"
        trip_id = scenario["label"]
        trace_id = str(uuid7())

        hop1_id = _new_obs_id()
        hop2_id = _new_obs_id()
        hop3_id = _new_obs_id()

        # hop-1: compact intake — short input
        async with ae.task(
            feature="itinerary-chain-analysis",
            usecase="trip-intake-hop",
            agent="trip-intake-agent",
        ):
            r1 = await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _HOP1_SYS},
                    {"role": "user", "content": f"Trip {trip_id}: {request}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=hop1_id)},
            )
        hop1_out = r1.choices[0].message.content or ""

        # hop-2: enrichment — input ≈ hop-1 input + hop-1 output + travel policy (~2×+)
        async with ae.task(
            feature="itinerary-chain-analysis",
            usecase="itinerary-enrich-hop",
            agent="itinerary-enrichment-agent",
        ):
            r2 = await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _HOP2_SYS},
                    {
                        "role": "user",
                        "content": (
                            f"ORIGINAL REQUEST:\n{request}\n\n"
                            f"HOP-1 INTAKE JSON:\n{hop1_out}\n\n"
                            f"{_TRAVEL_POLICY_CONTEXT}"
                        ),
                    },
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=hop2_id, parent_obs_id=hop1_id)},
            )
        hop2_out = r2.choices[0].message.content or ""

        # hop-3: decision — input ≈ all prior + expense methodology (~2×+ over hop-2)
        async with ae.task(
            feature="itinerary-chain-analysis",
            usecase="booking-decision-hop",
            agent="booking-decision-agent",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _HOP3_SYS},
                    {
                        "role": "user",
                        "content": (
                            f"ORIGINAL REQUEST:\n{request}\n\n"
                            f"HOP-1 INTAKE JSON:\n{hop1_out}\n\n"
                            f"HOP-2 ENRICHED JSON:\n{hop2_out}\n\n"
                            f"{_TRAVEL_POLICY_CONTEXT}\n\n"
                            f"{_EXPENSE_METHODOLOGY}"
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
# full trip context. Three specialist sub-agents are then spawned and each
# receives that same full system prompt verbatim (plus their narrow sub-task),
# causing >50% word overlap with the orchestrator's input.
# ---------------------------------------------------------------------------

_ORCH_SHARED_CONTEXT = (
    "TRIP ORCHESTRATION CONTEXT: You are a senior travel concierge orchestrator "
    "responsible for routing trip requests to the correct specialist. You have "
    "full access to the traveler file including: itinerary details, fare rules, "
    "lodging preferences, ground-transfer needs, visa/entry status, loyalty "
    "program numbers, and expense-approval deadlines. Your routing decisions "
    "directly affect travel spend, traveler satisfaction, and policy compliance. "
    "Every specialist you invoke receives this full context so they can act "
    "without re-reading the original file. Maintain audit-trail discipline: each "
    "specialist response must include their agent ID and timestamp. Do not "
    "truncate the context when forwarding to specialists — completeness is "
    "required."
)
_ORCH_SHARED_CONTEXT = "\n\n".join([_ORCH_SHARED_CONTEXT] * 20)


class ConciergeContextOrchestrator:
    """Orchestrator that forwards its full context verbatim to each specialist.
    TRIGGER → multi_agent_orchestration_optimization."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        trip_id = scenario["label"]
        request = f"{scenario['destination']} for {scenario['purpose']}, {scenario['dates']}"
        trace_id = str(uuid7())

        parent_obs_id = _new_obs_id()
        child1_id = _new_obs_id()
        child2_id = _new_obs_id()
        child3_id = _new_obs_id()

        # Parent orchestrator call — routes the trip with full shared context
        async with ae.task(
            feature="trip-multi-specialist",
            usecase="orchestrator-routing",
            agent="concierge-orchestrator",
        ):
            r_parent = await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": _ORCH_SHARED_CONTEXT},
                    {
                        "role": "user",
                        "content": (
                            f"Trip {trip_id}. Details: {request}. "
                            "Route this trip to: flight-specialist, "
                            "lodging-specialist, and ground-transfer-specialist. "
                            "Return JSON: {routing_decision, priority, specialists}."
                        ),
                    },
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=parent_obs_id)},
            )
        _ = r_parent.choices[0].message.content or ""

        # Child 1: flight specialist — receives full orchestrator system prompt verbatim
        async with ae.task(
            feature="trip-multi-specialist",
            usecase="flight-specialist-analysis",
            agent="flight-specialist",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            _ORCH_SHARED_CONTEXT  # verbatim — creates the overlap
                            + " SPECIALIST ROLE: You are the flight specialist. "
                            "Recommend routing, fare class, and carrier options."
                        ),
                    },
                    {"role": "user", "content": f"Trip {trip_id}: {request}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=child1_id, parent_obs_id=parent_obs_id)},
            )

        # Child 2: lodging specialist — same full context forwarded verbatim
        async with ae.task(
            feature="trip-multi-specialist",
            usecase="lodging-specialist-analysis",
            agent="lodging-specialist",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            _ORCH_SHARED_CONTEXT  # verbatim — creates the overlap
                            + " SPECIALIST ROLE: You are the lodging specialist. "
                            "Recommend hotel tier, neighborhood, and rate estimate."
                        ),
                    },
                    {"role": "user", "content": f"Trip {trip_id}: {request}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=child2_id, parent_obs_id=parent_obs_id)},
            )

        # Child 3: ground-transfer specialist — same full context forwarded verbatim
        async with ae.task(
            feature="trip-multi-specialist",
            usecase="ground-transfer-specialist-analysis",
            agent="ground-transfer-specialist",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            _ORCH_SHARED_CONTEXT  # verbatim — creates the overlap
                            + " SPECIALIST ROLE: You are the ground-transfer "
                            "specialist. Recommend airport transfer mode and cost."
                        ),
                    },
                    {"role": "user", "content": f"Trip {trip_id}: {request}"},
                ],
                extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=child3_id, parent_obs_id=parent_obs_id)},
            )


# ---------------------------------------------------------------------------
# Rule: swarm_duplicate_work_detection
# TRIGGER: mean output near-duplicate rate among sibling observations > 0.6.
#
# Pattern: An orchestrator spawns 3 independent extraction agents in parallel,
# each receiving the same trip document and asked to extract the same
# structured facts (destination, dates, fare class). They produce
# near-identical JSON outputs — the inefficiency the rule detects.
# ---------------------------------------------------------------------------

_SWARM_SYS = (
    "You are a trip-booking data extraction agent. Extract exactly these "
    "fields from the trip document and return them as JSON only, no preamble: "
    "{destination, routing, dates, purpose, traveler_count, fare_class, "
    "audit_tier, visa_required}. Use null for any field not present in the "
    "document."
)


class SwarmBookingExtractionOrchestrator:
    """Spawns 3 sibling extraction agents on the same document.
    TRIGGER → swarm_duplicate_work_detection."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        trip_doc = (
            f"Trip: {scenario['label']}. "
            f"Destination: {scenario['destination']}. "
            f"Routing: {scenario['routing']}. "
            f"Purpose: {scenario['purpose']}. Dates: {scenario['dates']}\n\n"
            f"{_TRAVEL_POLICY_CONTEXT}"
        )
        trace_id = str(uuid7())
        parent_obs_id = _new_obs_id()

        # Orchestrator: routing decision (parent observation)
        async with ae.task(
            feature="trip-swarm-extraction",
            usecase="swarm-routing",
            agent="swarm-coordinator",
        ):
            await self._client.chat.completions.create(
                model="tier-mid",
                messages=[
                    {"role": "system", "content": "You are a trip-data routing coordinator. Decide which extraction agents to launch. Return JSON: {agents: ['extractor-a', 'extractor-b', 'extractor-c'], reason}."},
                    {"role": "user", "content": f"Route extraction for: {scenario['label']}"},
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
                feature="trip-swarm-extraction",
                usecase="swarm-entity-extraction",
                agent=agent_name,
            ):
                await self._client.chat.completions.create(
                    model="tier-mid",
                    messages=[
                        {"role": "system", "content": _SWARM_SYS},
                        {"role": "user", "content": trip_doc},
                    ],
                    extra_body={"metadata": _hierarchy_meta(trace_id, obs_id=obs_id, parent_obs_id=parent_obs_id)},
                )


# ---------------------------------------------------------------------------
# Rule: verbose_output_detection (see services/action-item-engine/rules/
# verbose_output_detection.py) — mean non-JSON preamble/postamble character
# share > 0.2 on observations whose output contains a JSON payload.
#
# Pattern: A conversational system prompt ("explain your reasoning, then
# provide the JSON") without response_format=json_object. The model reliably
# produces a prose explanation paragraph BEFORE the JSON block, pushing
# preamble share well above the 0.2 threshold.
# ---------------------------------------------------------------------------

_PREFACED_SYS = (
    "You are a knowledgeable travel concierge advisor helping travelers "
    "understand their trip recommendations. Every response MUST follow this "
    "exact two-part structure, in order:\n"
    "1. A plain-language explanation of at least 6 full sentences covering "
    "the destination context, fare and lodging reasoning, policy fit, and "
    "recommended next action — written for a traveler who has not seen the "
    "itinerary yet.\n"
    "2. After that explanation, and only after it, the structured JSON object.\n"
    "Never begin your reply with '{' or any JSON syntax. Do not use structured "
    "output mode. Do not compress or omit the explanation for brevity — the "
    "traveler relies on it to sanity-check your JSON before booking.\n\n"
    "Example shape (do not reuse this content, just the structure):\n"
    "\"This trip involves a long-haul international routing with a tight "
    "connection window at the hub airport. Based on the destination and "
    "purpose, a business-tier fare is appropriate under the corporate travel "
    "policy, and the preferred-carrier list supports earned-status "
    "continuity. The lodging recommendation stays within the tier-1 nightly "
    "cap while remaining close to the meeting venue. Given the connection "
    "risk, I recommend booking a later outbound flight with more buffer time. "
    "Visa requirements should be confirmed at least two weeks before "
    "departure. I recommend also arranging airport ground transfer in "
    "advance to avoid queue delays.\n\n"
    "{\"fare_class\": \"...\", \"approved_budget_usd\": ..., "
    "\"visa_required\": ..., \"next_action\": \"...\"}\""
)


class PrefacedAdvisoryAgent:
    """Produces JSON wrapped in prose preamble. TRIGGER → verbose_output_detection."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def run(self, scenario: dict[str, Any]) -> None:
        async with ae.task(
            feature="trip-advisory-preface",
            usecase="traveler-trip-advisory",
            agent="preface-advisory-agent",
        ):
            await self._client.chat.completions.create(
                model="tier-low",
                # Deliberately NOT using response_format={"type": "json_object"}
                messages=[
                    {"role": "system", "content": _PREFACED_SYS},
                    {
                        "role": "user",
                        "content": (
                            f"Please analyze this trip for me: destination "
                            f"{scenario['destination']}, purpose "
                            f"{scenario['purpose']}, dates {scenario['dates']}. "
                            "Provide your analysis and then give me a JSON with: "
                            "{fare_class, approved_budget_usd, visa_required, "
                            "next_action}."
                        ),
                    },
                ],
            )


# ---------------------------------------------------------------------------
# Orchestrator that runs all 4 patterns for one trip scenario
# ---------------------------------------------------------------------------

class MultiAgentPatternsOrchestrator:
    """Runs all four multi-agent inefficiency patterns for one trip scenario.

    Called from run_demo.py after the existing TripConciergeOrchestrator so
    the same project accumulates both the baseline rule signals and these
    new ones.
    """

    def __init__(self, gateway_url: str, api_key: str) -> None:
        client = ae.instrument(
            AsyncOpenAI(base_url=gateway_url, api_key=api_key, http_client=_HTTP_CLIENT)
        )
        self.hop_growth = ItineraryHopOrchestrator(client)
        self.ctx_dup = ConciergeContextOrchestrator(client)
        self.swarm = SwarmBookingExtractionOrchestrator(client)
        self.preface = PrefacedAdvisoryAgent(client)

    async def run(self, scenario: dict[str, Any]) -> None:
        label = scenario["label"]
        logger.info("multi-agent patterns: trip=%s", label)
        # Each pattern runs independently — a deployment or transient API error
        # must not abort the remaining patterns, the rest of the scenario loop,
        # or the final ae.flush() that ships already-recorded traces.
        patterns: list[tuple[str, Any]] = [
            ("hop_growth", self.hop_growth),
            ("ctx_dup", self.ctx_dup),
            ("swarm", self.swarm),
            ("preface", self.preface),
        ]
        for name, pattern in patterns:
            try:
                await pattern.run(scenario)
            except Exception as exc:  # noqa: BLE001 -- isolate per-pattern failures
                logger.warning(
                    "multi-agent patterns: %s failed for trip=%s (%s) — continuing with remaining patterns",
                    name, label, exc,
                )
        logger.info("multi-agent patterns complete: trip=%s", label)
