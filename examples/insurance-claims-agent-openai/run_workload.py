"""Workload runner for the insurance claims agent."""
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
from agent import ClaimsOrchestrator
from multi_agent_patterns import MultiAgentPatternsOrchestrator

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("insurance-claims-workload")

PROD_SCENARIOS = [
    {
        "label": "Auto collision with bodily injury",
        "claim_id": "CLM-2026-04817",
        "policy_number": "POL-88231-AU7",
        "user_segment": "auto",
        "line_of_business": "personal auto",
        "loss_description": "Insured was traveling northbound through a controlled intersection when a westbound sedan entered against a red signal and struck the passenger side. Airbags deployed, two occupants reported neck and shoulder pain, EMS evaluated on scene, and both vehicles were towed. Police report is pending and a witness provided a phone number.",
        "claim_amount": 28600,
        "faq_questions": [
            "Does my auto policy pay for a rental vehicle after a collision?",
            "Can I get rental reimbursement while my car is being repaired after an accident?",
            "Will the policy cover a temporary vehicle during collision repairs?",
            "How does rental coverage work when my insured car was towed from a crash?",
            "Am I eligible for a rental car after this covered auto loss?",
        ],
        "adjuster_notes": "Police report requested. Towing invoice received. Passenger injury follow-up needed. Adverse carrier identified from registration photo.",
        "adjuster_name": "A. Whitfield",
    },
    {
        "label": "Home water damage from burst pipe",
        "claim_id": "CLM-2026-05109",
        "policy_number": "POL-88231-HO3",
        "user_segment": "home",
        "line_of_business": "homeowners",
        "loss_description": "Policyholder returned from a weekend trip to find a second-floor bathroom supply line ruptured, with water flowing into the hallway, kitchen ceiling, and hardwood flooring. Water was shut off by a neighbor. A mitigation vendor placed drying equipment and removed wet drywall. Photos and plumber invoice are available.",
        "claim_amount": 41200,
        "faq_questions": [
            "Does my policy cover water damage from a burst pipe?",
            "Is sudden pipe rupture water damage covered under my homeowners policy?",
            "Will HO-3 insurance pay for damage from a broken bathroom supply line?",
            "Are walls and floors covered when a pipe bursts inside the house?",
            "What coverage applies after accidental discharge from plumbing?",
        ],
        "adjuster_notes": "Mitigation estimate uploaded. Need plumber cause statement, dry logs, flooring continuity review, and ALE need assessment.",
        "adjuster_name": "M. Serrano",
    },
    {
        "label": "Commercial property fire with business interruption",
        "claim_id": "CLM-2026-06344",
        "policy_number": "POL-77104-CP9",
        "user_segment": "commercial",
        "line_of_business": "commercial property",
        "loss_description": "A fire started overnight in the production area of a specialty bakery. Fire department reported probable electrical origin near a mixer motor. Smoke affected the retail storefront and inventory. Operations are suspended pending cleanup, equipment inspection, and health department clearance. Owner reports payroll continues for twelve employees.",
        "claim_amount": 186000,
        "faq_questions": [
            "Does commercial property insurance cover lost income after a fire?",
            "Can business income coverage pay while my bakery is closed from fire damage?",
            "Will my policy reimburse revenue lost during fire restoration?",
            "How does business interruption coverage work after a commercial fire?",
            "Are payroll and extra expense covered while repairs are underway?",
        ],
        "adjuster_notes": "Cause and origin assignment pending. Need lease, sales records, payroll, inventory list, equipment schedule, and restoration timeline.",
        "adjuster_name": "R. Nakamura",
    },
]

DEV_SCENARIOS = [{**copy.deepcopy(PROD_SCENARIOS[1]), "label": "Home water intake light", "claim_id": "CLM-2026-07012", "policy_number": "POL-44519-HO5", "claim_amount": 9800, "faq_questions": copy.deepcopy(PROD_SCENARIOS[1]["faq_questions"][:4])}]
TEST_SCENARIOS = [{**copy.deepcopy(PROD_SCENARIOS[0]), "label": "Auto glass and impact light", "claim_id": "CLM-2026-07088", "policy_number": "POL-21984-AU2", "claim_amount": 6200, "faq_questions": copy.deepcopy(PROD_SCENARIOS[0]["faq_questions"][:4])}]
SCENARIOS_BY_ENV = {"dev": DEV_SCENARIOS, "test": TEST_SCENARIOS, "prod": PROD_SCENARIOS}


def _gateway_url() -> str:
    gateway_url = os.environ.get("AEP_GATEWAY_URL") or os.environ.get("LITELLM_URL") or "http://localhost:4000"
    if not gateway_url.rstrip("/").endswith("/v1"):
        gateway_url = gateway_url.rstrip("/") + "/v1"
    return gateway_url


async def run_workload() -> None:
    os.environ.setdefault("PROMPT_COMPRESS_MIN_OBS", "2")
    os.environ.setdefault("MODEL_DOWNGRADE_MIN_OBS", "2")
    os.environ.setdefault("BATCH_MIN_COUNT", "2")
    os.environ.setdefault("CACHE_MIN_VOLUME", "5")
    os.environ.setdefault("RUNAWAY_TAIL_RATIO_T", "1.3")
    os.environ.setdefault("RUNAWAY_P99_ITER_N", "2")
    # New rule thresholds — lower min-sample to fire with small workloads
    os.environ.setdefault("MULTI_AGENT_CONTEXT_MIN_CHAINS", "2")
    os.environ.setdefault("MULTI_AGENT_ORCH_MIN_SPAWNS", "2")
    os.environ.setdefault("SWARM_DUPLICATE_MIN_GROUPS", "2")
    os.environ.setdefault("REASONING_EFFORT_MIN_OBS", "2")
    os.environ.setdefault("VERBOSE_OUTPUT_MIN_OBS", "2")
    pattern_repetitions = int(os.environ.get("MULTI_AGENT_PATTERN_REPETITIONS", "5"))

    langfuse_wait = int(os.environ.get("LANGFUSE_WAIT_SECS", "20"))
    results = []
    for env in ["dev", "test", "prod"]:
        ae.init(
            project="claims-intake",
            env=env,
            api_key=os.environ.get("LITELLM_MASTER_KEY", "sk-claims-intake"),
            gateway_url=_gateway_url(),
            langfuse_public_key=os.environ.get("LANGFUSE_PUBLIC_KEY"),
            langfuse_secret_key=os.environ.get("LANGFUSE_SECRET_KEY"),
            langfuse_host=os.environ.get("LANGFUSE_HOST", "https://us.cloud.langfuse.com"),
            default_tags={"team": "claims-ops"},
        )
        orchestrator = ClaimsOrchestrator()
        multi_agent = MultiAgentPatternsOrchestrator()
        scenarios = SCENARIOS_BY_ENV[env]
        logger.info("Starting %s workload with %d claim(s)", env, len(scenarios))
        for index, scenario in enumerate(scenarios, 1):
            logger.info("[%s %d/%d] %s", env, index, len(scenarios), scenario["label"])
            try:
                result = await orchestrator.run_claim(**copy.deepcopy(scenario))
            except Exception:
                logger.exception(
                    "Failed claim=%s segment=%s; continuing workload",
                    scenario["claim_id"],
                    scenario["user_segment"],
                )
                continue
            results.append(result)
            logger.info("Completed claim=%s segment=%s severity=%s", result["claim_id"], result["user_segment"], result["severity_tier"])
            for repetition in range(pattern_repetitions):
                logger.info(
                    "Running optimization patterns claim=%s repetition=%d/%d",
                    scenario["claim_id"],
                    repetition + 1,
                    pattern_repetitions,
                )
                await multi_agent.run(copy.deepcopy(scenario))
        ae.flush()

    logger.info("Completed %d claim lifecycles. Waiting %ds for telemetry indexing.", len(results), langfuse_wait)
    await asyncio.sleep(langfuse_wait)
    logger.info(
        "Expected dashboard signals: prompt compression, model routing, cache, batch, "
        "untagged spend, governance gap, tail-risk, multi-agent context growth, "
        "orchestration duplication, swarm duplicate work, reasoning effort, verbose output."
    )


if __name__ == "__main__":
    asyncio.run(run_workload())
