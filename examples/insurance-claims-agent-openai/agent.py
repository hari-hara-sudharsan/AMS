"""Insurance claims agent system integrated with AEP using raw AsyncOpenAI.

Eight operational agents are arranged to exercise AEP action-item rules across
claim intake, triage, coverage, customer service, back-office queues, recovery,
fraud review, and legacy under-attributed checks.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

import ae
import ae._config
import httpx
from openai import AsyncOpenAI, PermissionDeniedError

logger = logging.getLogger(__name__)

FLASH_MODEL = "tier-low"
FRONTIER_MODEL = "tier-high"
MID_MODEL = "tier-mid"
# tier-auto: gateway quality router classifies each prompt and picks the tier
AUTO_MODEL = "tier-auto"

_HTTP_CLIENT = httpx.AsyncClient(verify=False)

INTAKE_GUIDELINES = 'CLAIMS INTAKE OPERATING MANUAL 2026 ? PROPERTY, AUTO, AND COMMERCIAL LINES\n\nYou are a senior claims intake analyst converting first notice of loss narratives into structured claim records. Your work is used by licensed adjusters, coverage counsel, special investigations, subrogation specialists, reserving analysts, and customer communications teams. Treat every intake as operationally consequential: inaccurate capture of loss facts, coverage posture, regulatory clocks, injuries, damages, or missing documents can create claim leakage, unfair-claims-practice exposure, customer harm, and downstream rework. Use careful, neutral language. Do not decide coverage finally; identify what must be verified and what is presently known.\n\nFIRST NOTICE OF LOSS DOCUMENTATION STANDARDS:\nA complete FNOL must capture claim identifier, policy number, named insured, claimant relationship, date and exact local time of loss, discovery time if different, report time, loss location, risk address, contact channels, preferred communication method, language needs, involved vehicles or structures, police or fire department report numbers, responding agencies, witness names, third-party parties, injury status, property damage status, temporary repairs, mitigation actions, photos, receipts, invoices, estimates, and any urgent housing, towing, medical, or business-interruption needs. If a fact is unavailable, explicitly mark it as missing rather than inventing. Separate reported facts from assumptions. Quote key claimant statements when they affect causation, liability, coverage, or fraud indicators. Record whether the insured has preserved damaged property for inspection, whether cleanup began before inspection, and whether spoliation risk exists. Distinguish date of loss from date reported because both drive regulatory timelines and late-notice analysis.\n\nCOVERAGE VERIFICATION STEPS:\nBegin with policy status on date of loss: active, cancelled, non-renewed, lapsed, pending reinstatement, or binder-only. Verify named insured, additional insureds, mortgagees, lienholders, loss payees, drivers, household members, scheduled vehicles, scheduled equipment, covered premises, endorsements, exclusions, limits, deductibles, sublimits, waiting periods, and prior claims. For homeowners, identify policy form such as HO-3 special form or HO-5 comprehensive form. HO-3 generally covers dwelling on open-perils subject to exclusions and personal property on named perils; HO-5 generally expands personal property to open-perils unless excluded. Confirm whether water backup, sump overflow, service line, ordinance or law, matching, mold, loss assessment, replacement-cost contents, scheduled jewelry, home-sharing, vacancy, and business property endorsements apply. For auto, split liability, collision, comprehensive, medical payments, personal injury protection, uninsured motorist, underinsured motorist, rental reimbursement, towing, gap, rideshare, and custom equipment. Liability coverage responds to third-party bodily injury or property damage where insured is legally responsible; collision responds to upset or impact with another object; comprehensive responds to non-collision events such as theft, vandalism, hail, flood, fire, falling objects, or animal collision depending on policy language. For commercial property, verify building, business personal property, stock, equipment breakdown, business income, extra expense, civil authority, dependent property, spoilage, signs, outdoor property, debris removal, pollutant cleanup, and protective safeguards endorsements.\n\nDEDUCTIBLE AND LIMIT RULES:\nDeductibles may be flat dollar, percentage of Coverage A, wind/hail-specific, named-storm, hurricane, earthquake, flood, all-other-perils, collision, comprehensive, or per-location commercial deductibles. Apply deductible after covered loss amount is determined and before payment unless jurisdiction or form dictates otherwise. Identify whether multiple deductibles may apply to separate coverages, whether a single occurrence deductible applies across buildings, and whether endorsement language waives deductible for glass repair, windshield repair, fire department service charge, or emergency mitigation. Note minimum retained amounts for large commercial accounts. Track limits, sublimits, aggregates, per-person and per-accident auto limits, occurrence limits, scheduled item limits, special limits for money, securities, firearms, watercraft, trailers, business property, trees, shrubs, and electronic data. Never promise payment before coverage and deductible review is complete.\n\nSUBROGATION CRITERIA:\nFlag potential recovery whenever another party, product, contractor, landlord, tenant, municipality, utility, manufacturer, driver, service vendor, or negligent maintenance actor may have caused or contributed to the loss. Auto subrogation indicators include adverse driver citation, rear-end impacts, left-turn disputes, red-light violations, distracted driving admissions, impaired driving, hit-and-run with plate data, commercial fleet involvement, rideshare involvement, defective road conditions, or defective repair. Property subrogation indicators include failed plumbing supply line, water heater rupture, appliance malfunction, negligent contractor work, roofing defects, electrical fire origin, utility surge, sprinkler malfunction, neighboring unit leak, tenant-caused fire, product recall, or municipal water-main failure. Preserve evidence: photos before teardown, failed parts, vehicle event data, invoices, maintenance records, product labels, contractor contracts, fire cause-and-origin reports, and scene access. Note statute of limitation risk and send preservation notices when needed.\n\nFRAUD RED-FLAG INDICATORS:\nA red flag is not proof of fraud; it requires further review. Indicators include recent policy inception or coverage increase shortly before loss; loss occurring shortly after premium delinquency notice; inconsistent descriptions across calls; inability to provide basic details; unusually high claimed value compared with income, property type, or prior inventory; lack of receipts for expensive items; duplicate receipts; altered invoices; pressure for immediate cash settlement; attorney or public adjuster involvement before inspection in routine losses; prior similar losses; multiple claims across carriers; vehicle damage inconsistent with described impact; staged accident patterns; phantom passengers; delayed injury reporting after minor impact; excessive treatment from known mills; single-car theft with keys left in vehicle; fire with financial distress, foreclosure, vacancy, or recent contents removal; water damage reported after long-term seepage; contractor solicitation following CAT event; inflated emergency mitigation invoices; loss location inconsistent with garaging or occupancy; social media contradicting claimed injuries; refusal to provide recorded statement; witness statements matching verbatim; and repairs completed before any inspection despite no emergency.\n\nREGULATORY TIMELINES AND FAIR CLAIMS HANDLING:\nTrack state-specific deadlines. Many states require claim acknowledgment within 10 to 15 calendar days, prompt provision of necessary forms, reasonable investigation, written coverage position after proof of loss or completed investigation, and payment of undisputed amounts within a set period. California Fair Claims Settlement Practices regulations commonly require acknowledgment and necessary forms within 15 calendar days, acceptance or denial within 40 days after proof of claim, and payment within 30 days after settlement; always confirm current jurisdictional requirements. Texas, Florida, New York, Illinois, and other states have separate notice, inspection, mediation, appraisal, and payment rules, especially for weather and catastrophe claims. Document every communication attempt, requested document, received document, extension letter, reservation of rights, denial rationale, and supervisor review. Avoid unfair practices: misrepresenting policy terms, failing to acknowledge communications, not conducting a reasonable investigation, refusing to pay without explanation, compelling litigation through low offers, or delaying undisputed payments.\n\nRESERVE-SETTING METHODOLOGY:\nInitial reserves should be realistic, explainable, and updated as facts develop. Estimate indemnity, expense, loss adjustment expense, medical, rental, mitigation, business interruption, salvage, subrogation recovery, and litigation exposure separately when possible. For auto injury, consider liability percentage, venue, impact severity, treatment type, prior injuries, wage loss, permanency, comparative negligence, policy limits, attorney representation, and medical specials. For physical damage, consider preliminary estimate, storage, rental duration, teardown supplement likelihood, parts delays, total-loss threshold, diminished value, and salvage. For homeowners water losses, consider category of water, class of drying, affected rooms, flooring continuity, cabinets, mold risk, asbestos or lead testing, emergency services, ALE, and matching laws. For commercial fire, consider building scope, code upgrades, equipment lead times, inventory, business income restoration period, payroll continuation, extra expense, debris removal, and tenant improvements. Document reserve rationale in plain English and update after inspection, coverage review, estimates, expert reports, litigation events, and settlement demands.\n\nTOTAL-LOSS THRESHOLDS BY STATE:\nFor auto physical damage, compare actual cash value against repair cost plus salvage value according to state threshold rules. Some states use a fixed percentage threshold, commonly 70%, 75%, 80%, or 100%; others use a total-loss formula where cost of repair plus salvage value exceeds ACV. Flag state as unknown if not provided and request jurisdiction confirmation. Include title branding, lienholder payoff, taxes, fees, rental cutoff, owner-retained salvage option, and odometer disclosure. Do not state a vehicle is a total loss solely from visible damage. Consider airbags, structural damage, hidden frame damage, high-voltage battery damage, parts availability, storage accrual, and supplement probability. For property, distinguish constructive total loss, repairability, ordinance or law implications, and replacement-cost claim handling.\n\nSALVAGE HANDLING:\nPreserve salvage value whenever indemnity payment transfers ownership or recoverable property remains. Auto salvage requires timely tow-yard control, storage mitigation, release authorization, title documents, lienholder coordination, personal property removal, plates, keys, and auction assignment. Specialty vehicles, EV batteries, motorcycles, boats, and commercial equipment require different salvage channels. Property salvage may involve electronics, appliances, inventory, stock, machinery, jewelry, art, or building materials. Do not dispose of failed components before subrogation review. Document chain of custody for evidence-grade parts. Balance salvage recovery against safety, contamination, biohazard, fire scene restrictions, and legal hold instructions.\n\nCATASTROPHE EVENT PROTOCOLS:\nWhen loss arises from wildfire, hurricane, hailstorm, flood, freeze, tornado, convective storm, earthquake, civil unrest, or declared catastrophe, tag the CAT event name or date if available. Expect high volume, limited adjuster availability, vendor surge pricing, emergency repairs, temporary housing needs, and regulatory bulletins. Prioritize life safety, habitability, temporary repairs, additional living expense, business continuity, and vulnerable customers. Identify whether moratoriums, emergency orders, grace periods, mediation programs, or special reporting requirements apply. For widespread events, avoid overcommitting inspection dates, document cause of loss carefully, separate flood from wind, surface water from plumbing discharge, wildfire smoke from direct burn, and hail from wear and tear. Request photos, weather data, mitigation invoices, and local authority notices.\n\nLIABILITY AND INJURY TRIAGE:\nFor auto liability claims, capture direction of travel, traffic controls, lane positions, speed estimates, impact points, statements at scene, citations, police report, photos, dashcam, rideshare or delivery use, passengers, seatbelt use, airbag deployment, injury complaints, EMS transport, hospital, treatment providers, and attorney representation. Apply comparative negligence only as preliminary, not final. For premises liability, capture duty, notice, condition duration, incident location, lighting, weather, footwear, surveillance, maintenance logs, prior incidents, and immediate remedial actions. For commercial general liability, identify insured operations, contract indemnity, additional-insured tenders, certificates, occurrence timing, completed operations, professional services exclusions, and product involvement.\n\nHOMEOWNERS WATER AND FIRE HANDLING:\nFor water, distinguish sudden and accidental discharge from repeated seepage, surface water, flood, sewer backup, sump overflow, groundwater, roof leak, wind-created opening, and appliance failure. Capture source, duration, shutoff time, rooms affected, materials affected, mitigation vendor, moisture readings, mold, tenant occupancy, condo master policy, neighboring unit involvement, and access issues. For fire, capture origin area, suspected cause, fire department report, accelerant indicators, electrical panel status, cooking activity, candles, smoking materials, fireplace use, recent repairs, vacancy, utilities, alarms, sprinklers, injuries, pet loss, smoke contamination, and board-up needs.\n\nCOMMERCIAL PROPERTY AND BUSINESS INCOME:\nFor commercial property losses, record named insured entity, DBA, location, operations, lease terms, tenant improvements, landlord responsibilities, machinery, stock, inventory valuation, peak season, payroll, continuing expenses, sales trends, restoration period, dependent property, civil authority order, ingress/egress, utility interruption, and extra expense mitigation. Business income requires financial statements, sales records, tax returns, payroll, purchase orders, production schedules, reservation books, inventory reports, and mitigation decisions. Do not calculate final BI during intake; identify missing financial inputs and operational interruption facts.\n\nOUTPUT JSON SCHEMA REQUIREMENTS:\nReturn valid JSON only, no markdown and no surrounding commentary. Required keys: claim_id, policy_number, line_of_business, loss_type, date_of_loss, date_reported, jurisdiction, named_insured_summary, claimant_summary, loss_location, fnol_completeness_score, missing_information, coverage_verification_items, likely_coverages_to_review, exclusions_or_limitations_to_review, deductible_notes, liability_indicators, injury_indicators, severity_tier, reserve_recommendation, reserve_rationale, subrogation_potential, salvage_considerations, fraud_red_flags, regulatory_deadlines, cat_event_indicators, immediate_next_actions, adjuster_assignment_recommendation, customer_communication_notes. severity_tier must be one of low, medium, high, severe. subrogation_potential must be none, possible, likely, or urgent. fraud_red_flags must be an array, even if empty. regulatory_deadlines must include acknowledgment and coverage-position clocks when jurisdiction is known. If facts are missing, say exactly what is missing.\n\nQUALITY BAR:\nBe conservative and precise. Separate policy verification from coverage conclusions. Use insurance terminology accurately. Avoid legal advice. Avoid implying that any claim is fraudulent; say indicators warrant SIU review. Avoid promising payment. Preserve empathy in customer notes, especially where injury, displacement, fatality, business closure, or catastrophic loss is described. Ensure the JSON can be consumed automatically by claim systems without manual cleanup.'


def _post_outcome(task: Any, status: str, score: float) -> None:
    try:
        task.set_outcome(status, score)
    except Exception as exc:
        logger.debug("outcome post deferred: %s", exc)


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


class PolicyIntakeAgent:
    """Structured FNOL and policy intake parser. TRIGGER → prompt_compress."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def intake(self, scenario: dict[str, Any]) -> dict[str, Any]:
        async with ae.task(feature="policy-intake", usecase="claim-intake-parsing", agent="intake-specialist", user_segment=scenario["user_segment"]) as task:
            response = await self._client.chat.completions.create(
                model=FLASH_MODEL,
                messages=[{"role": "system", "content": INTAKE_GUIDELINES}, {"role": "user", "content": json.dumps(scenario)}],
            )
            data = _extract_json(response.choices[0].message.content or "{}")
            _post_outcome(task, "success", 0.94)
            return {"task_id": task.task_id, "intake": data}


class ClaimTriageAgent:
    """Severity triage on a frontier model. TRIGGER → model_downgrade."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def triage(self, intake: dict[str, Any], user_segment: str) -> dict[str, Any]:
        async with ae.task(feature="claim-triage", usecase="claim-severity-triage", agent="triage-assessor", user_segment=user_segment) as task:
            response = await self._client.chat.completions.create(
                model=FRONTIER_MODEL,
                messages=[
                    {"role": "system", "content": "Classify insurance claim severity and routing. Return JSON with severity_tier, urgency_reason, assignment_queue, customer_priority."},
                    {"role": "user", "content": json.dumps(intake)},
                ],
            )
            result = _extract_json(response.choices[0].message.content or "{}")
            _post_outcome(task, "success", 0.97)
            return {"task_id": task.task_id, "triage": result}


class CoverageAnalysisAgent:
    """Coverage posture analysis on a frontier model. TRIGGER → model_downgrade."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def analyze(self, scenario: dict[str, Any], intake: dict[str, Any], user_segment: str) -> dict[str, Any]:
        async with ae.task(feature="coverage-analysis", usecase="coverage-verification", agent="coverage-analyst", user_segment=user_segment) as task:
            response = await self._client.chat.completions.create(
                model=FRONTIER_MODEL,
                messages=[
                    {"role": "system", "content": "You are a claims coverage analyst. Identify coverages, exclusions, deductibles, needed documents, and reserve concerns. Return JSON only."},
                    {"role": "user", "content": json.dumps({"scenario": scenario, "intake": intake})},
                ],
            )
            result = _extract_json(response.choices[0].message.content or "{}")
            _post_outcome(task, "success", 0.96)
            return {"task_id": task.task_id, "coverage": result}


class PolicyFAQAgent:
    """Policyholder FAQ responder. TRIGGER → enable_cache + tier-auto quality routing."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def answer(self, question: str, user_segment: str) -> dict[str, Any]:
        async with ae.task(feature="policy-faq", usecase="policyholder-coverage-education", agent="policyholder-advisor", user_segment=user_segment) as task:
            response = await self._client.chat.completions.create(
                model=AUTO_MODEL,
                messages=[
                    {"role": "system", "content": "Answer policyholder claim questions in plain language. Do not promise coverage or payment. Return concise plain text."},
                    {"role": "user", "content": question},
                ],
            )
            answer = response.choices[0].message.content or ""
            _post_outcome(task, "success", 0.91)
            return {"task_id": task.task_id, "answer": answer}


class ClaimsBacklogAgent:
    """Backlog summarizer. TRIGGER → batch_candidate."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def summarize(self, adjuster_notes: str, adjuster_name: str, user_segment: str) -> dict[str, Any]:
        async with ae.task(feature="claims-backlog", usecase="batch-claim-summarization", agent="claims-processor", user_segment=user_segment) as task:
            task.tag(latency_tier="batch", priority="low")
            response = await self._client.chat.completions.create(
                model=FLASH_MODEL,
                messages=[
                    {"role": "system", "content": "Summarize claim notes for queue review. Return JSON with summary, pending_items, next_best_action, adjuster."},
                    {"role": "user", "content": json.dumps({"adjuster_notes": adjuster_notes, "adjuster": adjuster_name})},
                ],
            )
            result = _extract_json(response.choices[0].message.content or "{}")
            _post_outcome(task, "success", 0.90)
            return {"task_id": task.task_id, "backlog_summary": result}


class SubrogationReviewAgent:
    """Recovery review. TRIGGER → batch_candidate and governance gap."""

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def review(self, scenario: dict[str, Any], coverage: dict[str, Any]) -> dict[str, Any]:
        async with ae.task(feature="subrogation-review", usecase="batch-subrogation-screening", agent="subrogation-specialist") as task:
            task.tag(latency_tier="batch", priority="low")
            response = await self._client.chat.completions.create(
                model=FLASH_MODEL,
                messages=[
                    {"role": "system", "content": "Screen for subrogation and evidence preservation. Return JSON with recovery_potential, responsible_parties, evidence_to_preserve, next_steps."},
                    {"role": "user", "content": json.dumps({"scenario": scenario, "coverage": coverage})},
                ],
            )
            result = _extract_json(response.choices[0].message.content or "{}")
            _post_outcome(task, "success", 0.92)
            return {"task_id": task.task_id, "subrogation": result}


_FRAUD_REVIEW_REQUIRED_KEYS = ("indicators", "rationale", "missing_documents", "siu_referral_recommended", "fairness_note")


@ae.tool(failure_when=lambda verdict: bool(verdict.get("issues")))
def _check_fraud_review(review: dict[str, Any], attempt: int, forced_failures: int) -> dict[str, Any]:
    """Local SIU completeness gate — plain dict checks, no LLM judge.

    A non-empty ``issues`` list marks this tool call a soft failure
    (``failure_when``), so the next LLM call inside the same ae.task counts as
    a retry (ae.retries). The first ``forced_failures`` attempts are
    deterministically rejected to keep the segment-driven tail shape.
    """
    issues = [f"missing required element: {key}" for key in _FRAUD_REVIEW_REQUIRED_KEYS if key not in review]
    if attempt < forced_failures:
        issues.append("completeness bar not met; expand indicators and evidence rationale")
    return {"issues": issues}


class FraudReviewAgent:
    """Fraud indicator review with a real failure→re-attempt retry loop.

    TRIGGER → runaway_risk. All LLM calls happen inside ONE ae.task boundary:
      1. Initial fraud assessment
      2. Local completeness gate (@ae.tool, no LLM judge) rejects the draft
      3. Each rejected draft triggers a REAL re-attempt LLM call carrying the
         gap list back to the model — the SDK counts that next call as a
         retry because it consumes pending_failure set by the failed gate.

    Segment-driven retry variance (forced gate failures):
      auto       → 1 failure → 2 LLM calls, ae.retries=1, baseline p50
      home       → 2 failures → 3 LLM calls, ae.retries=2, mid-tail
      commercial → 3 failures → 4 LLM calls, ae.retries=3, p99 tail
    Economics aggregates MAX(ae.retries) per task for the tail-risk
    retry-sessions view.
    """

    _FORCED_FAILURES_BY_SEGMENT: dict[str, int] = {"auto": 1, "home": 2, "commercial": 3}

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def review(self, scenario: dict[str, Any], intake: dict[str, Any], user_segment: str) -> dict[str, Any]:
        forced_failures = self._FORCED_FAILURES_BY_SEGMENT.get(user_segment, 1)
        async with ae.task(feature="fraud-review", usecase="siu-indicator-review", agent="siu-investigator", user_segment=user_segment) as task:
            system_prompt = "Review claim facts for fraud indicators without making accusations. Return JSON with indicators, rationale, missing_documents, siu_referral_recommended, fairness_note."
            messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}, {"role": "user", "content": json.dumps({"scenario": scenario, "intake": intake})}]
            review_content = "{}"
            review: dict[str, Any] = {}
            attempt = 0
            while True:
                response = await self._client.chat.completions.create(model=FRONTIER_MODEL, messages=messages)
                review_content = response.choices[0].message.content or "{}"
                review = _extract_json(review_content)
                verdict = _check_fraud_review(review, attempt, forced_failures)
                if not verdict["issues"]:
                    break
                logger.debug(
                    "fraud-review draft rejected (%d issue(s), attempt %d) [%s]",
                    len(verdict["issues"]), attempt + 1, user_segment,
                )
                # Feed the gap list back so the re-attempt is a genuine
                # self-correction, not just a repeated identical call. The
                # @ae.tool failure_when gate already set pending_failure=True;
                # THIS next chat.completions.create() consumes it -> ae.retries += 1.
                messages.append({"role": "assistant", "content": review_content})
                messages.append({
                    "role": "user",
                    "content": "Address these review gaps:\n" + "\n".join(f"- {i}" for i in verdict["issues"]),
                })
                attempt += 1
            _post_outcome(task, "success", 0.94)
            return {"task_id": task.task_id, "fraud_review": review, "retries": task.retries}


async def _untagged_compliance_check(claim_id: str) -> str:
    """Bare LLM call for legacy compliance review. TRIGGER → untagged_spend.

    Deliberately omits ae.team/ae.feature. When the OPA sidecar is healthy it
    DENIES this call (required-tags policy) -- that 403 is the platform working
    as designed, so we log it and continue instead of crashing the workload.
    When OPA fails open (timeout/outage) the call goes through and shows up as
    untagged spend in analytics.
    """
    cfg = ae._config.get_config()
    project_key = cfg.project if cfg else "claims-intake"
    raw_client = AsyncOpenAI(http_client=_HTTP_CLIENT)
    try:
        response = await raw_client.chat.completions.create(
            model=FRONTIER_MODEL,
            messages=[{"role": "system", "content": "Generate a one-sentence claim compliance diary note without personal data."}, {"role": "user", "content": f"Claim ID: {claim_id}"}],
            extra_body={"metadata": {"tags": [f"ae.project:{project_key}"]}},
        )
    except PermissionDeniedError as exc:
        logger.warning(
            "untagged compliance check blocked by AEP policy (expected when OPA is up: "
            "missing ae.team/ae.feature): %s", exc,
        )
        return ""
    return response.choices[0].message.content or ""


async def _untagged_reserve_audit(claim_id: str) -> str:
    """Bare LLM call for legacy reserve review. TRIGGER → untagged_spend.

    Same fail-soft contract as _untagged_compliance_check: an OPA 403 is
    expected governance enforcement, not a workload failure.
    """
    cfg = ae._config.get_config()
    project_key = cfg.project if cfg else "claims-intake"
    raw_client = AsyncOpenAI(http_client=_HTTP_CLIENT)
    try:
        response = await raw_client.chat.completions.create(
            model=FRONTIER_MODEL,
            messages=[{"role": "system", "content": "Provide a brief reserve adequacy audit note for an insurance claim."}, {"role": "user", "content": f"Claim ID: {claim_id}"}],
            extra_body={"metadata": {"tags": [f"ae.project:{project_key}"]}},
        )
    except PermissionDeniedError as exc:
        logger.warning(
            "untagged reserve audit blocked by AEP policy (expected when OPA is up: "
            "missing ae.team/ae.feature): %s", exc,
        )
        return ""
    return response.choices[0].message.content or ""


class ClaimsOrchestrator:
    """Runs the full insurance claim lifecycle for one scenario."""

    def __init__(self) -> None:
        self._client = ae.instrument(AsyncOpenAI(http_client=_HTTP_CLIENT))
        self.intake = PolicyIntakeAgent(self._client)
        self.faq = PolicyFAQAgent(self._client)
        self.triage = ClaimTriageAgent(self._client)
        self.coverage = CoverageAnalysisAgent(self._client)
        self.backlog = ClaimsBacklogAgent(self._client)
        self.subrogation = SubrogationReviewAgent(self._client)
        self.fraud = FraudReviewAgent(self._client)

    async def run_claim(self, **scenario: Any) -> dict[str, Any]:
        logger.info("Running claim lifecycle: claim=%s [%s]", scenario["claim_id"], scenario["user_segment"])
        intake_result = await self.intake.intake(scenario)
        faq_results = [await self.faq.answer(q, scenario["user_segment"]) for q in scenario.get("faq_questions", [])]
        triage_result = await self.triage.triage(intake_result["intake"], scenario["user_segment"])
        coverage_result = await self.coverage.analyze(scenario, intake_result["intake"], scenario["user_segment"])
        backlog_result = await self.backlog.summarize(scenario["adjuster_notes"], scenario.get("adjuster_name", "A. Whitfield"), scenario["user_segment"])
        subrogation_result = await self.subrogation.review(scenario, coverage_result["coverage"])
        fraud_result = await self.fraud.review(scenario, intake_result["intake"], scenario["user_segment"])
        await _untagged_compliance_check(scenario["claim_id"])
        await _untagged_reserve_audit(scenario["claim_id"])
        return {
            "claim_id": scenario["claim_id"],
            "policy_number": scenario["policy_number"],
            "user_segment": scenario["user_segment"],
            "intake_task_id": intake_result["task_id"],
            "triage_task_id": triage_result["task_id"],
            "coverage_task_id": coverage_result["task_id"],
            "backlog_task_id": backlog_result["task_id"],
            "subrogation_task_id": subrogation_result["task_id"],
            "fraud_task_id": fraud_result["task_id"],
            "faq_count": len(faq_results),
            "severity_tier": triage_result["triage"].get("severity_tier", intake_result["intake"].get("severity_tier", "unknown")),
            "subrogation_potential": subrogation_result["subrogation"].get("recovery_potential", "unknown"),
        }

