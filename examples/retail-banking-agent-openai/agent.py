"""Retail banking agent system integrated with AEP using raw AsyncOpenAI.

Eight operational agents are arranged to exercise AEP action-item rules across
loan applications, fraud triage, wealth reviews, customer service, statement
summaries, KYC refresh, dispute resolution, and legacy under-attributed checks.
"""
from __future__ import annotations

import json
import logging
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

UNDERWRITING_GUIDELINES = 'RETAIL CREDIT UNDERWRITING OPERATING MANUAL 2026 ? CONSUMER, MORTGAGE, CARD, AND SMALL-BUSINESS RELATIONSHIPS\n\nYou are a senior retail banking credit analyst converting customer narratives, account history, bureau data, relationship notes, collateral facts, and servicing constraints into structured underwriting recommendations. Your work supports digital bankers, branch lenders, fraud operations, BSA/AML teams, fair-lending reviewers, collections strategy, and customer communications. Treat every recommendation as operationally consequential.\n\nKYC/CDD requirements: identify customer ID, application ID, account ID, legal name, date of birth or business formation, tax identifier status, address, phone, email, beneficial owners, control persons, employment or business activity, expected account usage, source of funds, source of wealth, sanctions screening, watchlist disposition, negative media, and documentary or non-documentary verification. Escalate mismatches between declared address, device geolocation, bureau address, payroll employer, and bank-statement deposits.\n\nIncome verification standards: for salaried borrowers verify base pay using payslips, employer confirmation, year-to-date earnings, tax documents, and recurring deposits. Treat overtime, bonus, commissions, and shift differentials as variable income requiring history. For self-employed applicants, review business bank statements, tax returns, accountant letters, invoices, merchant deposits, expenses, seasonality, and owner draws. For retired customers, verify pension, Social Security, annuity, investment distribution, and required minimum distribution income.\n\nDTI and LTV thresholds by product: personal loans normally require DTI at or below 40 percent for standard approval, 41 to 48 percent with compensating factors, and above 48 percent requiring decline or senior exception. Auto loans require LTV at or below 110 percent for prime applicants and tighter advance rates for older vehicles. Mortgages require front-end and back-end DTI, LTV, reserves, occupancy, appraisal confidence, insurance, and stress-rate affordability. Credit cards require ability-to-pay review and aggregate unsecured exposure. Business term loans require debt-service coverage, cash-flow durability, guarantor support, and concentration review.\n\nCredit-bureau interpretation: excellent credit shows high scores, long trade depth, low utilization, no recent delinquencies, and stable inquiry patterns. Prime credit may include modest utilization. Near-prime credit requires affordability analysis. Subprime files show recent 30, 60, or 90 day delinquencies, charge-offs, collections, bankruptcy, repossession, foreclosure, judgments, heavy inquiries, or maxed revolving credit. Thin files require alternative verification such as deposit cash flow, rent history, payroll continuity, secured-card performance, and relationship tenure.\n\nAffordability stress-testing: evaluate whether the customer can repay under reasonable stress without material hardship. Stress variable-rate products for rate increases, taxes, insurance, fuel, maintenance, reductions in overtime or bonus pay, and business seasonality. For mortgages, review reserves after closing, payment shock, escrow increases, HOA obligations, and renovation risk. Responsible lending requires ability-to-repay evidence, not only collateral or fee income.\n\nAML/CTF red flags: rapid movement of funds inconsistent with profile, unexplained cash deposits, structuring patterns, wires to high-risk jurisdictions, nested third-party payments, mule-account indicators, newly opened accounts receiving large credits followed by immediate transfers, adverse media, sanctions proximity, transaction narratives referencing prohibited goods, beneficial ownership opacity, nominee behavior, shell-company traits, and reluctance to provide source-of-funds documentation.\n\nAdverse-action notice requirements: provide specific reasons suitable for ECOA and FCRA-style notices: insufficient verified income, excessive obligations relative to income, delinquent past or present credit obligations, too many recent inquiries, limited credit history, insufficient collateral value, unverifiable identity information, unable to verify employment, recent bankruptcy, high revolving utilization, or insufficient business cash flow. If bureau data contributed, flag need for bureau source disclosure.\n\nFraud indicators: synthetic identity, thin bureau with high tradeline velocity, mismatched identity attributes, device reuse, mailbox residence, phone tenure mismatch, email age mismatch, authorized-user piggybacking, payslip anomalies, employer domain mismatch, direct deposits inconsistent with stated pay, bank-statement manipulation, straw borrowers, third-party payments, collateral controlled by another party, mule behavior, bust-out patterns, and account takeover concerns.\n\nResponsible-lending rules: apply criteria consistently across retail, premier, and business segments. Relationship value may support service level and documentation assistance, but it must not override affordability, identity, sanctions, or fair-lending controls. Exceptions require documented compensating factors such as verified reserves, low LTV, strong cash-flow history, seasoned deposit relationship, collateral liquidity, or guarantor strength.\n\nCollateral valuation: for auto collateral evaluate book value, mileage, age, title status, accident history, dealer reputation, add-ons, advance rate, insurance requirements, and resale liquidity. For residential property review appraisal confidence, comparable sales, condition, occupancy, liens, flood zone, taxes, HOA, insurance, title exceptions, and renovation needs. For business collateral consider receivables aging, inventory turnover, equipment serial numbers, lien priority, and liquidation discount.\n\nExceptions and override governance: every exception must state policy rule, requested deviation, quantified risk, compensating factors, approving role, expiration date, monitoring requirement, and customer rationale. High-risk exceptions include excessive DTI, high LTV, unresolved bureau derogatory, insufficient income documentation, recent delinquency, thin file with high exposure, weak collateral, missing guarantor, or elevated AML concerns.\n\nOutput JSON schema: return valid JSON only. Required keys: application_id, customer_id, account_id, product_type, requested_amount, user_segment, identity_verification_status, income_verification_status, verified_monthly_income, estimated_monthly_obligations, dti_ratio, ltv_ratio, credit_score_band, bureau_findings, affordability_assessment, aml_ctf_flags, fraud_indicators, collateral_notes, adverse_action_reasons, exception_request, recommended_decision, approved_amount, pricing_tier, conditions_to_close, responsible_lending_notes, customer_communication_summary, next_best_action. recommended_decision must be approve, approve_with_conditions, counteroffer, refer, or decline.\n\nQuality bar: be conservative, explainable, and fair. Separate customer-stated facts from verified documents. Do not accuse the customer of fraud. Do not provide legal advice. Do not promise approval. Preserve empathy where financial hardship, family disruption, fraud victimization, or small-business payroll risk is described. Ensure JSON can be consumed automatically by lending and servicing systems.\n\nCONTROL DETAIL: Analysts must reconcile deposit behavior, bureau obligations, stated purpose, account tenure, product suitability, banker notes, and documentation quality before recommending a lending action. Where evidence conflicts, request clarification rather than selecting the most favorable interpretation. Escalate unresolved identity, sanctions, fraud, affordability, collateral, and fairness concerns through the appropriate queue, and record exact missing evidence needed for a compliant decision.\n\nCONTROL DETAIL: Analysts must reconcile deposit behavior, bureau obligations, stated purpose, account tenure, product suitability, banker notes, and documentation quality before recommending a lending action. Where evidence conflicts, request clarification rather than selecting the most favorable interpretation. Escalate unresolved identity, sanctions, fraud, affordability, collateral, and fairness concerns through the appropriate queue, and record exact missing evidence needed for a compliant decision.\n\nCONTROL DETAIL: Analysts must reconcile deposit behavior, bureau obligations, stated purpose, account tenure, product suitability, banker notes, and documentation quality before recommending a lending action. Where evidence conflicts, request clarification rather than selecting the most favorable interpretation. Escalate unresolved identity, sanctions, fraud, affordability, collateral, and fairness concerns through the appropriate queue, and record exact missing evidence needed for a compliant decision.\n\nCONTROL DETAIL: Analysts must reconcile deposit behavior, bureau obligations, stated purpose, account tenure, product suitability, banker notes, and documentation quality before recommending a lending action. Where evidence conflicts, request clarification rather than selecting the most favorable interpretation. Escalate unresolved identity, sanctions, fraud, affordability, collateral, and fairness concerns through the appropriate queue, and record exact missing evidence needed for a compliant decision.\n\nCONTROL DETAIL: Analysts must reconcile deposit behavior, bureau obligations, stated purpose, account tenure, product suitability, banker notes, and documentation quality before recommending a lending action. Where evidence conflicts, request clarification rather than selecting the most favorable interpretation. Escalate unresolved identity, sanctions, fraud, affordability, collateral, and fairness concerns through the appropriate queue, and record exact missing evidence needed for a compliant decision.\n\nCONTROL DETAIL: Analysts must reconcile deposit behavior, bureau obligations, stated purpose, account tenure, product suitability, banker notes, and documentation quality before recommending a lending action. Where evidence conflicts, request clarification rather than selecting the most favorable interpretation. Escalate unresolved identity, sanctions, fraud, affordability, collateral, and fairness concerns through the appropriate queue, and record exact missing evidence needed for a compliant decision.\n\nCONTROL DETAIL: Analysts must reconcile deposit behavior, bureau obligations, stated purpose, account tenure, product suitability, banker notes, and documentation quality before recommending a lending action. Where evidence conflicts, request clarification rather than selecting the most favorable interpretation. Escalate unresolved identity, sanctions, fraud, affordability, collateral, and fairness concerns through the appropriate queue, and record exact missing evidence needed for a compliant decision.\n\nCONTROL DETAIL: Analysts must reconcile deposit behavior, bureau obligations, stated purpose, account tenure, product suitability, banker notes, and documentation quality before recommending a lending action. Where evidence conflicts, request clarification rather than selecting the most favorable interpretation. Escalate unresolved identity, sanctions, fraud, affordability, collateral, and fairness concerns through the appropriate queue, and record exact missing evidence needed for a compliant decision.\n\nCONTROL DETAIL: Analysts must reconcile deposit behavior, bureau obligations, stated purpose, account tenure, product suitability, banker notes, and documentation quality before recommending a lending action. Where evidence conflicts, request clarification rather than selecting the most favorable interpretation. Escalate unresolved identity, sanctions, fraud, affordability, collateral, and fairness concerns through the appropriate queue, and record exact missing evidence needed for a compliant decision.\n\nCONTROL DETAIL: Analysts must reconcile deposit behavior, bureau obligations, stated purpose, account tenure, product suitability, banker notes, and documentation quality before recommending a lending action. Where evidence conflicts, request clarification rather than selecting the most favorable interpretation. Escalate unresolved identity, sanctions, fraud, affordability, collateral, and fairness concerns through the appropriate queue, and record exact missing evidence needed for a compliant decision.\n\nCONTROL DETAIL: Analysts must reconcile deposit behavior, bureau obligations, stated purpose, account tenure, product suitability, banker notes, and documentation quality before recommending a lending action. Where evidence conflicts, request clarification rather than selecting the most favorable interpretation. Escalate unresolved identity, sanctions, fraud, affordability, collateral, and fairness concerns through the appropriate queue, and record exact missing evidence needed for a compliant decision.\n\nCONTROL DETAIL: Analysts must reconcile deposit behavior, bureau obligations, stated purpose, account tenure, product suitability, banker notes, and documentation quality before recommending a lending action. Where evidence conflicts, request clarification rather than selecting the most favorable interpretation. Escalate unresolved identity, sanctions, fraud, affordability, collateral, and fairness concerns through the appropriate queue, and record exact missing evidence needed for a compliant decision.\n\nCONTROL DETAIL: Analysts must reconcile deposit behavior, bureau obligations, stated purpose, account tenure, product suitability, banker notes, and documentation quality before recommending a lending action. Where evidence conflicts, request clarification rather than selecting the most favorable interpretation. Escalate unresolved identity, sanctions, fraud, affordability, collateral, and fairness concerns through the appropriate queue, and record exact missing evidence needed for a compliant decision.\n\nCONTROL DETAIL: Analysts must reconcile deposit behavior, bureau obligations, stated purpose, account tenure, product suitability, banker notes, and documentation quality before recommending a lending action. Where evidence conflicts, request clarification rather than selecting the most favorable interpretation. Escalate unresolved identity, sanctions, fraud, affordability, collateral, and fairness concerns through the appropriate queue, and record exact missing evidence needed for a compliant decision.\n\nCONTROL DETAIL: Analysts must reconcile deposit behavior, bureau obligations, stated purpose, account tenure, product suitability, banker notes, and documentation quality before recommending a lending action. Where evidence conflicts, request clarification rather than selecting the most favorable interpretation. Escalate unresolved identity, sanctions, fraud, affordability, collateral, and fairness concerns through the appropriate queue, and record exact missing evidence needed for a compliant decision.\n\nCONTROL DETAIL: Analysts must reconcile deposit behavior, bureau obligations, stated purpose, account tenure, product suitability, banker notes, and documentation quality before recommending a lending action. Where evidence conflicts, request clarification rather than selecting the most favorable interpretation. Escalate unresolved identity, sanctions, fraud, affordability, collateral, and fairness concerns through the appropriate queue, and record exact missing evidence needed for a compliant decision.'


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


class LoanApplicationAgent:
    """Retail credit application parser. TRIGGER → prompt_compress."""
    def __init__(self, client: AsyncOpenAI) -> None: self._client = client
    async def intake(self, scenario: dict[str, Any]) -> dict[str, Any]:
        async with ae.task(feature="loan-application", usecase="retail-credit-underwriting", agent="credit-underwriter", user_segment=scenario["user_segment"]) as task:
            response = await self._client.chat.completions.create(model=FLASH_MODEL, messages=[{"role": "system", "content": UNDERWRITING_GUIDELINES}, {"role": "user", "content": json.dumps(scenario)}])
            data = _extract_json(response.choices[0].message.content or "{}")
            _post_outcome(task, "success", 0.94)
            return {"task_id": task.task_id, "application": data}


class FraudTriageAgent:
    """Transaction-fraud severity triage on a frontier model. TRIGGER → model_downgrade."""
    def __init__(self, client: AsyncOpenAI) -> None: self._client = client
    async def triage(self, scenario: dict[str, Any], user_segment: str) -> dict[str, Any]:
        async with ae.task(feature="fraud-triage", usecase="transaction-fraud-severity", agent="risk-analyst", user_segment=user_segment) as task:
            response = await self._client.chat.completions.create(model=FRONTIER_MODEL, messages=[{"role": "system", "content": "Classify transaction-fraud severity and routing. Return JSON with severity_tier, urgency_reason, operations_queue, customer_priority."}, {"role": "user", "content": json.dumps(scenario)}])
            result = _extract_json(response.choices[0].message.content or "{}")
            _post_outcome(task, "success", 0.97)
            return {"task_id": task.task_id, "triage": result}


class WealthAdvisoryAgent:
    """Portfolio review summary on a frontier model. TRIGGER → model_downgrade."""
    def __init__(self, client: AsyncOpenAI) -> None: self._client = client
    async def summarize(self, scenario: dict[str, Any], user_segment: str) -> dict[str, Any]:
        async with ae.task(feature="wealth-advisory", usecase="portfolio-review-summary", agent="portfolio-advisor", user_segment=user_segment) as task:
            response = await self._client.chat.completions.create(model=FRONTIER_MODEL, messages=[{"role": "system", "content": "Summarize relationship notes for a banking advisor. Return JSON with client_goals, liquidity_needs, risk_notes, follow_up_actions."}, {"role": "user", "content": json.dumps(scenario)}])
            result = _extract_json(response.choices[0].message.content or "{}")
            _post_outcome(task, "success", 0.96)
            return {"task_id": task.task_id, "wealth_review": result}


class BankingFAQAgent:
    """Retail banking FAQ responder. TRIGGER → enable_cache."""
    def __init__(self, client: AsyncOpenAI) -> None: self._client = client
    async def answer(self, question: str, user_segment: str) -> dict[str, Any]:
        async with ae.task(feature="banking-faq", usecase="digital-banking-education", agent="digital-banking-assistant", user_segment=user_segment) as task:
            response = await self._client.chat.completions.create(model=AUTO_MODEL, messages=[{"role": "system", "content": "Answer banking service questions in plain language. Do not promise reimbursement, credit approval, or fraud outcome. Return concise plain text."}, {"role": "user", "content": question}])
            _post_outcome(task, "success", 0.91)
            return {"task_id": task.task_id, "answer": response.choices[0].message.content or ""}


class StatementSummaryAgent:
    """Monthly statement summarizer. TRIGGER → batch_candidate."""
    def __init__(self, client: AsyncOpenAI) -> None: self._client = client
    async def summarize(self, relationship_notes: str, banker_name: str, user_segment: str) -> dict[str, Any]:
        async with ae.task(feature="statement-summaries", usecase="batch-statement-summarization", agent="account-analyst", user_segment=user_segment) as task:
            task.tag(latency_tier="batch", priority="low")
            response = await self._client.chat.completions.create(model=FLASH_MODEL, messages=[{"role": "system", "content": "Summarize monthly banking statement activity for queue review. Return JSON with summary, unusual_activity, cashflow_notes, banker."}, {"role": "user", "content": json.dumps({"relationship_notes": relationship_notes, "banker": banker_name})}])
            result = _extract_json(response.choices[0].message.content or "{}")
            _post_outcome(task, "success", 0.90)
            return {"task_id": task.task_id, "statement_summary": result}


class KycRefreshAgent:
    """Periodic KYC-refresh narrative. TRIGGER → batch_candidate and governance gap."""
    def __init__(self, client: AsyncOpenAI) -> None: self._client = client
    async def refresh(self, scenario: dict[str, Any], application: dict[str, Any]) -> dict[str, Any]:
        async with ae.task(feature="kyc-refresh", usecase="batch-kyc-refresh", agent="compliance-officer") as task:
            task.tag(latency_tier="batch", priority="low")
            response = await self._client.chat.completions.create(model=FLASH_MODEL, messages=[{"role": "system", "content": "Draft a periodic KYC refresh narrative. Return JSON with profile_summary, changed_risk_factors, documents_needed, next_steps."}, {"role": "user", "content": json.dumps({"scenario": scenario, "application": application})}])
            result = _extract_json(response.choices[0].message.content or "{}")
            _post_outcome(task, "success", 0.92)
            return {"task_id": task.task_id, "kyc_refresh": result}


_DISPUTE_REVIEW_REQUIRED_KEYS = ("regulatory_timing", "customer_communication", "provisional_credit", "evidence_needs", "resolution_path")


@ae.tool(failure_when=lambda verdict: bool(verdict.get("issues")))
def _check_dispute_review(review: dict[str, Any], attempt: int, forced_failures: int) -> dict[str, Any]:
    """Local dispute-review completeness gate — plain dict checks, no LLM judge.

    A non-empty ``issues`` list marks this tool call a soft failure
    (``failure_when``), so the next LLM call inside the same ae.task counts as
    a retry (ae.retries). The first ``forced_failures`` attempts are
    deterministically rejected to keep the segment-driven tail shape.
    """
    issues = [f"missing required element: {key}" for key in _DISPUTE_REVIEW_REQUIRED_KEYS if key not in review]
    if attempt < forced_failures:
        issues.append("completeness bar not met; expand regulatory timing and evidence coverage")
    return {"issues": issues}


class DisputeResolutionAgent:
    """Dispute resolution review with a real failure→re-attempt retry loop.

    TRIGGER → runaway_risk. All LLM calls happen inside ONE ae.task boundary:
      1. Initial dispute assessment
      2. Local completeness gate (@ae.tool, no LLM judge) rejects the draft
      3. Each rejected draft triggers a REAL re-attempt LLM call carrying the
         gap list back to the model — the SDK counts that next call as a
         retry because it consumes pending_failure set by the failed gate.

    Segment-driven retry variance (forced gate failures):
      retail   → 1 failure → 2 LLM calls, ae.retries=1, baseline p50
      premier  → 2 failures → 3 LLM calls, ae.retries=2, mid-tail
      business → 3 failures → 4 LLM calls, ae.retries=3, p99 tail
    Economics aggregates MAX(ae.retries) per task for the tail-risk
    retry-sessions view.
    """
    _FORCED_FAILURES_BY_SEGMENT: dict[str, int] = {"retail": 1, "premier": 2, "business": 3}
    def __init__(self, client: AsyncOpenAI) -> None: self._client = client
    async def review(self, scenario: dict[str, Any], application: dict[str, Any], user_segment: str) -> dict[str, Any]:
        forced_failures = self._FORCED_FAILURES_BY_SEGMENT.get(user_segment, 1)
        async with ae.task(feature="dispute-resolution", usecase="card-and-deposit-dispute-review", agent="dispute-specialist", user_segment=user_segment) as task:
            system_prompt = "Review banking dispute facts. Return JSON only with keys regulatory_timing, customer_communication, provisional_credit, evidence_needs, resolution_path."
            messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}, {"role": "user", "content": json.dumps({"scenario": scenario, "application": application})}]
            review_content = "{}"
            review: dict[str, Any] = {}
            attempt = 0
            while True:
                response = await self._client.chat.completions.create(model=FRONTIER_MODEL, messages=messages)
                review_content = response.choices[0].message.content or "{}"
                review = _extract_json(review_content)
                verdict = _check_dispute_review(review, attempt, forced_failures)
                if not verdict["issues"]:
                    break
                logger.debug(
                    "dispute-resolution draft rejected (%d issue(s), attempt %d) [%s]",
                    len(verdict["issues"]), attempt + 1, user_segment,
                )
                # Feed the gap list back so the re-attempt is a genuine
                # self-correction. The @ae.tool failure_when gate already set
                # pending_failure=True; THIS next chat.completions.create()
                # consumes it -> ae.retries += 1.
                messages.append({"role": "assistant", "content": review_content})
                messages.append({
                    "role": "user",
                    "content": "Address these review gaps:\n" + "\n".join(f"- {i}" for i in verdict["issues"]),
                })
                attempt += 1
            _post_outcome(task, "success", 0.94)
            return {"task_id": task.task_id, "dispute_review": review, "retries": task.retries}


async def _untagged_sanctions_screen(customer_id: str) -> str:
    """Bare LLM call for legacy sanctions screening. TRIGGER → untagged_spend.

    An OPA 403 is expected governance enforcement, not a workload failure.
    """
    cfg = ae._config.get_config(); project_key = cfg.project if cfg else "retail-banking"; raw_client = AsyncOpenAI(http_client=_HTTP_CLIENT)
    try:
        response = await raw_client.chat.completions.create(model=FRONTIER_MODEL, messages=[{"role": "system", "content": "Generate a one-sentence sanctions screening operations note without personal data."}, {"role": "user", "content": f"Customer ID: {customer_id}"}], extra_body={"metadata": {"tags": [f"ae.project:{project_key}"]}})
    except PermissionDeniedError as exc:
        logger.warning(
            "untagged sanctions screen blocked by AEP policy (expected when OPA is up: "
            "missing ae.team/ae.feature): %s", exc,
        )
        return ""
    return response.choices[0].message.content or ""


async def _untagged_rate_monitor(customer_id: str) -> str:
    """Bare LLM call for legacy deposit-rate monitoring. TRIGGER → untagged_spend.

    An OPA 403 is expected governance enforcement, not a workload failure.
    """
    cfg = ae._config.get_config(); project_key = cfg.project if cfg else "retail-banking"; raw_client = AsyncOpenAI(http_client=_HTTP_CLIENT)
    try:
        response = await raw_client.chat.completions.create(model=FRONTIER_MODEL, messages=[{"role": "system", "content": "Provide a brief relationship rate-monitoring note for a banking customer."}, {"role": "user", "content": f"Customer ID: {customer_id}"}], extra_body={"metadata": {"tags": [f"ae.project:{project_key}"]}})
    except PermissionDeniedError as exc:
        logger.warning(
            "untagged rate monitor blocked by AEP policy (expected when OPA is up: "
            "missing ae.team/ae.feature): %s", exc,
        )
        return ""
    return response.choices[0].message.content or ""


class BankingOrchestrator:
    """Runs the full retail banking lifecycle for one scenario."""
    def __init__(self) -> None:
        self._client = ae.instrument(AsyncOpenAI(http_client=_HTTP_CLIENT)); self.loan = LoanApplicationAgent(self._client); self.faq = BankingFAQAgent(self._client); self.fraud = FraudTriageAgent(self._client); self.wealth = WealthAdvisoryAgent(self._client); self.statement = StatementSummaryAgent(self._client); self.kyc = KycRefreshAgent(self._client); self.dispute = DisputeResolutionAgent(self._client)
    async def run_banking_case(self, **scenario: Any) -> dict[str, Any]:
        logger.info("Running banking lifecycle: customer=%s [%s]", scenario["customer_id"], scenario["user_segment"])
        loan_result = await self.loan.intake(scenario)
        faq_results = [await self.faq.answer(q, scenario["user_segment"]) for q in scenario.get("faq_questions", [])]
        fraud_result = await self.fraud.triage(scenario, scenario["user_segment"])
        wealth_result = await self.wealth.summarize(scenario, scenario["user_segment"])
        statement_result = await self.statement.summarize(scenario["relationship_notes"], scenario.get("banker_name", "R. Okafor"), scenario["user_segment"])
        kyc_result = await self.kyc.refresh(scenario, loan_result["application"])
        dispute_result = await self.dispute.review(scenario, loan_result["application"], scenario["user_segment"])
        await _untagged_sanctions_screen(scenario["customer_id"]); await _untagged_rate_monitor(scenario["customer_id"])
        return {"customer_id": scenario["customer_id"], "account_id": scenario["account_id"], "user_segment": scenario["user_segment"], "application_task_id": loan_result["task_id"], "fraud_task_id": fraud_result["task_id"], "wealth_task_id": wealth_result["task_id"], "statement_task_id": statement_result["task_id"], "kyc_task_id": kyc_result["task_id"], "dispute_task_id": dispute_result["task_id"], "faq_count": len(faq_results), "severity_tier": fraud_result["triage"].get("severity_tier", "unknown"), "decision": loan_result["application"].get("recommended_decision", "unknown")}
