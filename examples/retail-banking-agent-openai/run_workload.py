"""Workload runner for the retail banking agent."""
from __future__ import annotations

import asyncio
import copy
import logging
import os
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(ROOT / "packages" / "ae-sdk"))

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    load_dotenv(ROOT / "services" / "gateway" / ".env", override=False)
except ImportError:
    pass

import ae
from agent import BankingOrchestrator
from multi_agent_patterns import MultiAgentPatternsOrchestrator

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("retail-banking-workload")

PROD_SCENARIOS = [
    {"label": "Retail card-fraud dispute", "customer_id": "CUST-7734902", "account_id": "ACC-0044-118276", "dispute_id": "DSP-2026-01843", "loan_application_id": "LN-2026-55107", "user_segment": "retail", "product_type": "credit card", "requested_amount": 7500, "disputed_amount": 1284.73, "narrative": "Customer reports three card-not-present electronics purchases posted overnight while the card remained in her possession. She changed online-banking credentials after receiving a device-login alert and states she contacted the merchant without resolution. Payroll deposits are steady, revolving utilization is moderate, and no recent bureau derogatory items are noted.", "faq_questions": ["How do I dispute a card transaction I do not recognize?", "What is the process for challenging an unauthorized credit card purchase?", "Can I open a dispute for a card charge that was not mine?", "Where do I report an unfamiliar transaction on my card account?", "How does the bank handle a possible card-not-present fraud charge?"], "relationship_notes": "Direct deposit for four years, two savings goals, card autopay active, recent travel notice, digital alerts enabled, no overdrafts in twelve months.", "banker_name": "R. Okafor"},
    {"label": "Premier mortgage application", "customer_id": "CUST-8841296", "account_id": "ACC-0091-772406", "dispute_id": "DSP-2026-02117", "loan_application_id": "LN-2026-60418", "user_segment": "premier", "product_type": "mortgage", "requested_amount": 684000, "disputed_amount": 0, "narrative": "Premier household requests a jumbo mortgage for a primary residence with 72 percent LTV. Income includes salary, restricted stock vesting, and investment distributions. Statements show strong reserves but variable bonus history. Appraisal is pending and the borrower asks whether a portfolio relationship can support a rate exception.", "faq_questions": ["What documents are needed to apply for a mortgage?", "Which income records should I upload for a home loan review?", "What paperwork does the bank need before underwriting a mortgage?", "How do I provide salary and investment income for a mortgage application?", "What should I prepare for a primary-residence mortgage file?"], "relationship_notes": "Managed portfolio, deposit balances above reserve target, securities-backed credit line unused, two international wires to family trust counsel, prior mortgage paid as agreed.", "banker_name": "S. Mehra"},
    {"label": "Business term-loan and wire-fraud case", "customer_id": "CUST-6620185", "account_id": "ACC-0037-450982", "dispute_id": "DSP-2026-02776", "loan_application_id": "LN-2026-73902", "user_segment": "business", "product_type": "business term loan", "requested_amount": 250000, "disputed_amount": 46250, "narrative": "Business owner seeks a term loan for equipment replacement after reporting a supplier-email compromise that redirected a wire. Operating deposits are seasonal, payroll continues for fourteen employees, tax payments are current, and invoices show concentration with two regional buyers. Beneficial ownership records need annual refresh.", "faq_questions": ["How can my business report a suspicious outgoing wire?", "What should we do if a vendor email caused a fraudulent wire transfer?", "Can the bank investigate a business wire sent to the wrong beneficiary?", "Where do I submit evidence for a suspected wire-fraud incident?", "How does a business customer request help with a compromised supplier payment?"], "relationship_notes": "Treasury management active, remote deposit capture, seasonal working-capital draws, owner guaranty on file, equipment invoices uploaded, cyber-insurance claim pending.", "banker_name": "L. Chen"},
]
DEV_SCENARIOS = [{**copy.deepcopy(PROD_SCENARIOS[0]), "label": "Retail card dispute light", "customer_id": "CUST-7734999", "account_id": "ACC-0044-119001", "dispute_id": "DSP-2026-01899", "loan_application_id": "LN-2026-55199", "requested_amount": 4200, "disputed_amount": 214.80, "faq_questions": copy.deepcopy(PROD_SCENARIOS[0]["faq_questions"][:4])}]
TEST_SCENARIOS = [{**copy.deepcopy(PROD_SCENARIOS[1]), "label": "Premier mortgage intake light", "customer_id": "CUST-8841999", "account_id": "ACC-0091-779999", "dispute_id": "DSP-2026-02199", "loan_application_id": "LN-2026-60499", "requested_amount": 415000, "faq_questions": copy.deepcopy(PROD_SCENARIOS[1]["faq_questions"][:4])}]
SCENARIOS_BY_ENV = {"dev": DEV_SCENARIOS, "test": TEST_SCENARIOS, "prod": PROD_SCENARIOS}

def _gateway_url() -> str:
    gateway_url = os.environ.get("AEP_GATEWAY_URL") or os.environ.get("LITELLM_URL") or "http://localhost:4000"
    if not gateway_url.rstrip("/").endswith("/v1"):
        gateway_url = gateway_url.rstrip("/") + "/v1"
    return gateway_url

async def run_workload() -> None:
    os.environ.setdefault("PROMPT_COMPRESS_MIN_OBS", "2"); os.environ.setdefault("MODEL_DOWNGRADE_MIN_OBS", "2"); os.environ.setdefault("BATCH_MIN_COUNT", "2"); os.environ.setdefault("CACHE_MIN_VOLUME", "5"); os.environ.setdefault("RUNAWAY_TAIL_RATIO_T", "1.3"); os.environ.setdefault("RUNAWAY_P99_ITER_N", "2")
    # New rule thresholds — lower min-sample to fire with small workloads
    os.environ.setdefault("MULTI_AGENT_CONTEXT_MIN_CHAINS", "2")
    os.environ.setdefault("MULTI_AGENT_ORCH_MIN_SPAWNS", "2")
    os.environ.setdefault("SWARM_DUPLICATE_MIN_GROUPS", "2")
    os.environ.setdefault("VERBOSE_OUTPUT_MIN_OBS", "2")
    pattern_repetitions = int(os.environ.get("MULTI_AGENT_PATTERN_REPETITIONS", "5"))

    langfuse_wait = int(os.environ.get("LANGFUSE_WAIT_SECS", "20")); results = []
    for env in ["dev", "test", "prod"]:
        ae.init(project="retail-banking", env=env, api_key=os.environ.get("LITELLM_MASTER_KEY", "sk-retail-banking"), gateway_url=_gateway_url(), langfuse_public_key=os.environ.get("LANGFUSE_PUBLIC_KEY"), langfuse_secret_key=os.environ.get("LANGFUSE_SECRET_KEY"), langfuse_host=os.environ.get("LANGFUSE_HOST", "https://us.cloud.langfuse.com"), default_tags={"team": "digital-banking"})
        orchestrator = BankingOrchestrator(); multi_agent = MultiAgentPatternsOrchestrator(); scenarios = SCENARIOS_BY_ENV[env]
        logger.info("Starting %s workload with %d banking case(s)", env, len(scenarios))
        for index, scenario in enumerate(scenarios, 1):
            logger.info("[%s %d/%d] %s", env, index, len(scenarios), scenario["label"])
            result = await orchestrator.run_banking_case(**copy.deepcopy(scenario)); results.append(result)
            logger.info("Completed customer=%s segment=%s severity=%s", result["customer_id"], result["user_segment"], result["severity_tier"])
            for repetition in range(pattern_repetitions):
                logger.info(
                    "Running optimization patterns customer=%s repetition=%d/%d",
                    scenario["customer_id"],
                    repetition + 1,
                    pattern_repetitions,
                )
                await multi_agent.run(copy.deepcopy(scenario))
        ae.flush()
    logger.info("Completed %d banking lifecycles. Waiting %ds for telemetry indexing.", len(results), langfuse_wait)
    await asyncio.sleep(langfuse_wait)
    logger.info(
        "Expected dashboard signals: prompt compression, model routing, cache, batch, "
        "untagged spend, governance gap, tail-risk, multi-agent context growth, "
        "orchestration duplication, swarm duplicate work, narrated decision output."
    )

if __name__ == "__main__":
    asyncio.run(run_workload())
