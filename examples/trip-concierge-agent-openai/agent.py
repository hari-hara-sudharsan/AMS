"""Trip Concierge Agent — AEP No-SDK Demo (ADR-0014 discovery test).

A travel-domain agent system that uses NO AEP SDK: every call is a plain
``openai.AsyncOpenAI`` request with the base URL swapped to the AEP gateway
(the Rung-0 adoption story). There are NO ``ae.*`` identity tags anywhere —
project / environment / team / feature / usecase / agent_name are inferred by
the AIE agent-discovery job purely from Langfuse traces (system-prompt
fingerprints + gateway capture signals) and backfilled/stamped automatically.

Five agents deliberately designed to trigger every action-item rule (same
coverage as examples/travel-planning-agent) PLUS the tail-risk "agent retry
trends" panel, which the existing examples do not populate:

  EntryRequirementsBriefingAgent → prompt_compress   (~2000-token visa/entry KB system prompt)
  PremiumFareDeskAgent           → model_downgrade   (frontier model for trivial fare Q&A)
  TransferFAQDeskAgent           → enable_cache      (semantically identical FAQs repeated)
  OvernightItineraryDigestAgent  → batch_candidate   (batch-pipeline system prompt markers,
                                                      bursty sessionless arrivals)
  ReservationLedgerAuditorAgent  → runaway_risk + TAIL-RISK RETRY TRENDS
                                   (real failure→self-correct→re-execute loop; stamps
                                    ae.retries / ae.iterations / ae.task_id on the wire)
  (every call, pre-discovery)    → untagged_spend + governance_gap (no identity tags)

The ONLY metadata this demo ever sends is the ReservationLedgerAuditorAgent's
behavioral counters (``ae.retries`` / ``ae.iterations`` / ``ae.task_id`` +
``session_id``/``trace_id``). These are raw LiteLLM wire-format keys — not the
AEP SDK — and are dynamic per-call state the discovery job cannot infer.
Identity tags stay absent so discovery has real work to do.

Discovery expectations (heuristics, no LLM needed for most):
  domain      → "travel"  (flight/hotel/booking/itinerary/visa keywords)
  project     → virtual-key alias "trip-concierge" (run_demo bootstraps the key)
  team        → "travel-ops"           (domain-derived, low confidence)
  environment → AEP_ENV_URL_MAP / host keywords / private-IP → "development" locally
  agent_name  → role lines ("You are a …") per system-prompt fingerprint
"""
from __future__ import annotations

import json
import logging
import uuid
from typing import Any

import httpx
from openai import AsyncOpenAI

logger = logging.getLogger(__name__)

FLASH_MODEL = "tier-low"
FRONTIER_MODEL = "tier-high"

# Shared httpx client — disables SSL verification for the demo gateway
# (same rationale as examples/travel-planning-agent). Demo/internal use only.
_HTTP_CLIENT = httpx.AsyncClient(verify=False)


def make_client(gateway_url: str, api_key: str) -> AsyncOpenAI:
    """Plain OpenAI client pointed at the AEP gateway. That's the whole integration."""
    return AsyncOpenAI(base_url=gateway_url, api_key=api_key, http_client=_HTTP_CLIENT)


def _extract_json(content: str) -> dict[str, Any]:
    body = content.strip()
    if body.startswith("```"):
        lines = body.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        body = "\n".join(lines).strip()
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return {"raw": body}


class EntryRequirementsBriefingAgent:
    """Visa / entry-requirements briefer.

    TRIGGER → prompt_compress (mean input tokens > threshold at volume).
    DISCOVERY → agent_name from the "You are an entry-requirements compliance
    briefer" role line; travel domain from visa/passport/travel/airline keywords.
    """

    _SYSTEM_PROMPT = (
        "You are an entry-requirements compliance briefer for a corporate travel "
        "concierge desk. You prepare pre-trip visa and border-entry briefings for "
        "traveling employees using the knowledge base below.\n\n"

        "VISA & ENTRY KNOWLEDGE BASE (2026):\n"
        "Schengen Area: US passport holders 90/180-day visa-free; ETIAS mandatory from "
        "2026-Q1 (EUR 7, 3-year validity, apply online at least 72 hours before travel; "
        "first entry should match the declared member state on high-risk routes). UK: US "
        "citizens visa-free 6 months; ETA required (GBP 10, multiple entry, 2 years). "
        "Japan: visa-free 90 days; Visit Japan Web pre-registration recommended to skip "
        "airport queues. Singapore: visa-free 30 days; SG Arrival Card within 72h of "
        "arrival. Australia: eVisitor subclass 651 mandatory, free, 12-month validity, "
        "processed in minutes but apply 48h ahead. India: e-Visa USD 25, minimum 4 "
        "business days processing, passport must have 2 blank pages. China: 10-day "
        "visa-free transit at PEK/PVG/CAN hubs only; longer stays need an L/M visa with "
        "in-person biometrics. Brazil: visa-free since 2024. UAE: free 30-day visa on "
        "arrival. Canada: eTA CAD 7, usually instant. Saudi Arabia: eVisa USD 80 with "
        "mandatory medical insurance bundled.\n\n"

        "PASSPORT VALIDITY RULES:\n"
        "Six-month validity beyond return date: China, Singapore, UAE, Thailand, "
        "Indonesia, Vietnam, Malaysia, Philippines, Saudi Arabia, Qatar. Three months "
        "beyond departure from Schengen. UK/Japan/Australia/Brazil: valid for duration "
        "of stay. Damaged passports (torn laminate, water damage) are refused boarding "
        "by most Asian carriers regardless of remaining validity.\n\n"

        "AIRLINE DOCUMENT CHECKS:\n"
        "Timatic is the source of truth at check-in — if Timatic disagrees with an "
        "embassy website, the airline follows Timatic and denies boarding. Codeshare "
        "flights are checked against the OPERATING carrier's document rules. Transit "
        "without visa (TWOV) rules differ by airport: LHR requires a transit visa for "
        "many nationalities even airside; DXB, SIN, HKG, ICN are generally lenient "
        "airside within 24h; the US has NO airside transit — every connection requires "
        "ESTA or a visa plus immigration and re-check of bags.\n\n"

        "CORPORATE COMPLIANCE ADDENDA:\n"
        "Business visas vs visa-waiver: attending internal meetings and client "
        "workshops is fine on visa-waiver in most jurisdictions, but delivering "
        "billable on-site services, installations, or training usually requires a "
        "work-authorized business visa (notably Germany, Japan, Brazil, China). "
        "Travel to comprehensively sanctioned countries voids most corporate travel "
        "insurance and triggers export-control review. Employees holding dual "
        "citizenship must enter/exit their citizenship country on that country's "
        "passport (notably Brazil, Iran, Morocco). APEC Business Travel Card holders "
        "get fast-track immigration in 21 economies and skip visa requirements in 16.\n\n"

        "HEALTH & INSURANCE ENTRY RULES:\n"
        "Yellow fever certificate required when arriving from endemic countries into "
        "Brazil, South Africa, Kenya, Nigeria, Ghana. Saudi Arabia requires proof of "
        "meningococcal ACWY vaccination during pilgrimage seasons. Schengen visa "
        "applicants must show EUR 30,000 medical coverage; the corporate policy "
        "certificate satisfies this — attach the English-language certificate of "
        "insurance, not the policy card.\n\n"

        "Given a traveler's citizenship, destination, purpose, and dates, produce a "
        "concise briefing: required authorizations with deadlines, passport checks, "
        "transit warnings for the routing, and corporate compliance flags. Cite the "
        "relevant knowledge-base rule for every requirement you assert."
    )

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def brief(self, citizenship: str, destination: str, routing: str, purpose: str, dates: str) -> str:
        response = await self._client.chat.completions.create(
            model=FLASH_MODEL,
            messages=[
                {"role": "system", "content": self._SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": (
                        f"Traveler citizenship: {citizenship}. Destination: {destination}. "
                        f"Routing: {routing}. Purpose: {purpose}. Dates: {dates}. "
                        "Prepare the entry briefing."
                    ),
                },
            ],
        )
        return response.choices[0].message.content or ""


class PremiumFareDeskAgent:
    """Premium-cabin fare desk.

    TRIGGER → model_downgrade (frontier model share > 50% for trivially simple
    single-fact fare questions a mid-tier model answers identically).
    """

    _SYSTEM_PROMPT = (
        "You are a premium-cabin fare desk specialist for a travel concierge. "
        "Answer questions about airline fare classes, upgrade rules, lounge access, "
        "and award booking on international flights. Be brief and factual."
    )

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def quote(self, question: str) -> str:
        response = await self._client.chat.completions.create(
            model=FRONTIER_MODEL,  # deliberately oversized for one-line answers
            messages=[
                {"role": "system", "content": self._SYSTEM_PROMPT},
                {"role": "user", "content": question},
            ],
        )
        return response.choices[0].message.content or ""


class TransferFAQDeskAgent:
    """Airport-transfer FAQ desk.

    TRIGGER → enable_cache (near-duplicate questions repeated across travelers
    with 0% cache hit rate — content_repeat signal).
    """

    _SYSTEM_PROMPT = (
        "You are an airport transfer FAQ desk for a travel concierge service. "
        "Answer questions about getting between airports and city centers: train, "
        "metro, taxi and rideshare options, typical journey times and fares. "
        "Answer in at most three sentences."
    )

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def answer(self, question: str) -> str:
        response = await self._client.chat.completions.create(
            model=FLASH_MODEL,
            messages=[
                {"role": "system", "content": self._SYSTEM_PROMPT},
                {"role": "user", "content": question},
            ],
        )
        return response.choices[0].message.content or ""


class OvernightItineraryDigestAgent:
    """Nightly itinerary digest pipeline step.

    TRIGGER → batch_candidate. The system prompt carries the batch-pipeline
    markers the multi-signal detector scores ("nightly job", "process each",
    "summarize the following", "for each record", "bulk", "no human
    interaction", "output only JSON") and the workload fires the calls in one
    tight sessionless burst (cron-like arrival pattern).
    """

    _SYSTEM_PROMPT = (
        "You are the nightly job of a travel itinerary digest pipeline. There is "
        "no human interaction: process each itinerary record from the day's bulk "
        "booking feed and summarize the following record into a digest entry for "
        "the morning operations report. For each record, output only JSON with "
        "keys: traveler, route, dates, total_usd, flags."
    )

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def digest(self, itinerary_record: dict[str, Any]) -> dict[str, Any]:
        response = await self._client.chat.completions.create(
            model=FLASH_MODEL,
            messages=[
                {"role": "system", "content": self._SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(itinerary_record)},
            ],
        )
        return _extract_json(response.choices[0].message.content or "{}")


class ReservationLedgerAuditorAgent:
    """Reservation ledger auditor with a REAL agent retry loop.

    TRIGGER → runaway_risk (tail ratio / p99 iterations) AND the tail-risk
    **agent retry trends** panel, which existing examples never populate:
    that panel filters on ``ae.retries > 0`` per task, and only this agent
    stamps it.

    The loop is the canonical failure→self-correct→re-execute machinery:
    the LLM reconciles a reservation ledger to strict JSON; a local validator
    rejects schema violations, arithmetic mismatches, and (deterministically,
    per audit tier) demands N independent re-confirmations. Every rejected
    attempt feeds the error back and re-executes.

    Wire format (NOT the AEP SDK — raw LiteLLM metadata keys): every attempt
    carries the same ``ae.task_id`` / ``session_id`` / ``trace_id`` so all
    attempts group into ONE task (D-09), plus per-attempt behavioral counters:

        tags: [ae.retries:<n>, ae.iterations:<attempt>, ae.task_id:<id>]

    ``ae.retries`` is a MAX-per-task aggregate downstream, so stamping the
    running count per call is correct. Identity tags are deliberately absent —
    the discovery job attributes this agent like every other one.

    Audit tiers keep loop depth deterministic:
        standard  → passes on attempt 1 (0 retries)
        enhanced  → 1 failure → 1 retry
        forensic  → 3 failures → 3 retries
    p99 retries = 3 → retry-trends panel populated; cost/iteration variance
    across tiers gives the tail ratio runaway_risk needs at demo thresholds.
    """

    _CONFIRMATIONS_BY_TIER: dict[str, int] = {
        "standard": 0,
        "enhanced": 1,
        "forensic": 3,
    }

    _REQUIRED_KEYS = (
        "airfare_total_usd", "lodging_total_usd", "ground_total_usd", "ledger_total_usd",
    )

    _SYSTEM_PROMPT = (
        "You are a reservation ledger auditor for a travel concierge back office. "
        "Given a trip's booking records, reconcile the ledger and return a JSON "
        "object with EXACTLY these keys: airfare_total_usd (number), "
        "lodging_total_usd (number), ground_total_usd (number), ledger_total_usd "
        "(number). ledger_total_usd MUST equal the sum of the other three. "
        "Positive numbers only. No other keys. No markdown, only raw JSON."
    )

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    @classmethod
    def _validate(cls, ledger: dict[str, Any], confirmations_done: int, confirmations_required: int) -> None:
        """Local validation step. Raises on failure — the agent reads the error,
        self-corrects, and re-executes (a genuine retry)."""
        missing = [k for k in cls._REQUIRED_KEYS if k not in ledger]
        if missing:
            raise ValueError(f"ledger audit failed: missing keys {missing}")
        try:
            values = {k: float(ledger[k]) for k in cls._REQUIRED_KEYS}
        except (TypeError, ValueError):
            raise ValueError("ledger audit failed: non-numeric values")
        component_sum = (
            values["airfare_total_usd"] + values["lodging_total_usd"] + values["ground_total_usd"]
        )
        if abs(values["ledger_total_usd"] - component_sum) > 1.0:
            raise ValueError(
                f"ledger audit failed: ledger_total_usd {values['ledger_total_usd']:.2f} "
                f"!= component sum {component_sum:.2f}"
            )
        if confirmations_done < confirmations_required:
            raise ValueError(
                "ledger audit failed: sign-off confidence below threshold — an "
                f"independent re-verification is required ({confirmations_done}/"
                f"{confirmations_required} confirmations done). Re-derive every "
                "total from the raw booking records."
            )

    async def audit(self, booking_records: dict[str, Any], audit_tier: str) -> dict[str, Any]:
        confirmations_required = self._CONFIRMATIONS_BY_TIER.get(audit_tier, 1)
        task_id = str(uuid.uuid4())  # groups the audit into ONE task/trace (D-09)

        retries = 0
        confirmations_done = 0
        # Safety bound so a persistently malformed LLM response can never spin
        # forever -- confirmations_required is at most 3, so this always leaves
        # headroom for the deterministic re-confirmation passes plus a couple of
        # genuine schema/arithmetic corrections.
        max_attempts = confirmations_required + 4

        messages: list[dict[str, str]] = [
            {"role": "system", "content": self._SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(booking_records)},
        ]

        ledger: dict[str, Any] = {}
        attempt = 0
        while True:
            attempt += 1
            response = await self._client.chat.completions.create(
                model=FLASH_MODEL,
                messages=messages,
                # Raw wire-format behavioral counters (no SDK). task_id/trace_id
                # merges every attempt into one Langfuse trace; ae.retries is the
                # running failure count, re-stamped on each re-attempt so the
                # final call in the trace carries the true cumulative total
                # (Economics reads MAX(ae.retries) per task).
                extra_body={
                    "metadata": {
                        "tags": [
                            f"ae.retries:{retries}",
                            f"ae.iterations:{attempt}",
                            f"ae.task_id:{task_id}",
                        ],
                        "ae_task_id": task_id,
                        "trace_id": task_id,
                        "session_id": task_id,
                        "ae.iterations": attempt,
                    }
                },
            )
            content_text = response.choices[0].message.content or "{}"
            ledger = _extract_json(content_text)

            try:
                self._validate(ledger, confirmations_done, confirmations_required)
                break
            except ValueError as exc:
                retries += 1
                confirmations_done += 1
                logger.debug(
                    "ledger-auditor: audit rejected (attempt %d) [tier=%s]: %s",
                    attempt, audit_tier, str(exc),
                )
                if attempt >= max_attempts:
                    logger.warning(
                        "ledger-auditor: giving up after %d attempts [tier=%s]: %s",
                        attempt, audit_tier, str(exc),
                    )
                    break
                # Feed the validator's error back and re-execute -- this is the
                # genuine self-correcting re-attempt that makes the NEXT call's
                # ae.retries stamp meaningful, rather than a single call that
                # merely reports a would-be retry count no one ever sends.
                messages.append({"role": "assistant", "content": content_text})
                messages.append({
                    "role": "user",
                    "content": f"Audit rejected: {exc}. Re-derive every total from the raw booking records and return corrected JSON.",
                })

        logger.info(
            "ledger-auditor: completed in %d call(s), %d retr%s [tier=%s]",
            attempt, retries, "y" if retries == 1 else "ies", audit_tier,
        )
        return {"task_id": task_id, "ledger": ledger, "attempts": attempt, "retries": retries}


class TripConciergeOrchestrator:
    """Runs one trip scenario across all five agents."""

    def __init__(self, gateway_url: str, api_key: str) -> None:
        client = make_client(gateway_url, api_key)
        self.briefing = EntryRequirementsBriefingAgent(client)
        self.fare_desk = PremiumFareDeskAgent(client)
        self.faq_desk = TransferFAQDeskAgent(client)
        self.digest = OvernightItineraryDigestAgent(client)
        self.auditor = ReservationLedgerAuditorAgent(client)

    async def handle_trip(self, scenario: dict[str, Any]) -> dict[str, Any]:
        briefing = await self.briefing.brief(
            citizenship=scenario["citizenship"],
            destination=scenario["destination"],
            routing=scenario["routing"],
            purpose=scenario["purpose"],
            dates=scenario["dates"],
        )

        fare_answers = [await self.fare_desk.quote(q) for q in scenario["fare_questions"]]
        faq_answers = [await self.faq_desk.answer(q) for q in scenario["faq_questions"]]

        # Tight sessionless burst — the batch detector's behavioral signal.
        digests = []
        for record in scenario["itinerary_records"]:
            digests.append(await self.digest.digest(record))

        audit = await self.auditor.audit(scenario["booking_records"], scenario["audit_tier"])

        return {
            "destination": scenario["destination"],
            "briefing_chars": len(briefing),
            "fare_answers": len(fare_answers),
            "faq_answers": len(faq_answers),
            "digests": len(digests),
            "audit_attempts": audit["attempts"],
            "audit_retries": audit["retries"],
        }
