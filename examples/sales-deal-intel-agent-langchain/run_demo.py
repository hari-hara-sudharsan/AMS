"""Demo runner for the sales-deal-intel agent.

Runs 5 deals across different verticals and deal sizes to exercise all
four pipeline steps for each scenario:

  deal-qualification      → MEDDIC scoring via get_account_profile
  competitive-positioning → competitor map via lookup_competitor_intel
  proposal-drafting       → value proposition via get_pricing_guidance (frontier LLM)
  next-action-planning    → next-best-action synthesis

Usage:
  cd examples/sales-deal-intel-agent-langchain
  uv run python run_demo.py

Required env vars (loaded from repo-root .env):
  AEP_GATEWAY_URL or LITELLM_URL   — LiteLLM proxy base URL
  LITELLM_MASTER_KEY               — virtual key for the gateway
"""
from __future__ import annotations

import asyncio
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
from agent import build_agent
from multi_agent_patterns import MultiAgentPatternsOrchestrator
from openai import AsyncOpenAI, PermissionDeniedError

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("sales-deal-intel")

# ---------------------------------------------------------------------------
# Demo scenarios
# ---------------------------------------------------------------------------

DEALS = [
    {
        "label": "Series C Fintech — Payments infrastructure, $95k",
        "company_name": "northpoint-fintech",
        "contact_name": "Priya Mehta",
        "contact_role": "VP of Engineering",
        "deal_size_usd": 95_000,
        "deal_context": (
            "Priya reached out after seeing our talk at FinTech Connect. "
            "They are building a real-time fraud detection pipeline and currently "
            "spend $30k/month on a mix of OpenAI and in-house models with no cost controls. "
            "Their compliance team is blocking production deployment due to audit trail gaps. "
            "No budget holder engaged yet — Priya reports to the CTO."
        ),
        "suspected_competitors": ["datarobot", "c3ai"],
    },
    {
        "label": "Mid-Market Manufacturing — Predictive maintenance, $120k",
        "company_name": "castlewood-manufacturing",
        "contact_name": "Lars Hoffmann",
        "contact_role": "Director of Operations",
        "deal_size_usd": 120_000,
        "deal_context": (
            "Lars was referred by a mutual customer in automotive. "
            "They have 12 production lines and want to predict motor failures 72 hours in advance. "
            "Currently losing $2M/yr to unplanned downtime. Azure is their preferred cloud vendor. "
            "Lars has budget authority up to $150k but needs a business case for the CFO "
            "before committing."
        ),
        "suspected_competitors": ["c3ai", "palantir"],
    },
    {
        "label": "Enterprise Healthcare — Clinical documentation AI, $420k",
        "company_name": "meridian-health",
        "contact_name": "Dr. Sarah Okafor",
        "contact_role": "Chief Medical Information Officer",
        "deal_size_usd": 420_000,
        "deal_context": (
            "Dr. Okafor is leading a 3-year AI strategy to reduce nurse documentation burden. "
            "They ran a 6-week Palantir POC that ended inconclusively — nurses found the UI "
            "too complex and adoption stalled at 12%. Security and compliance have already "
            "signed off on cloud AI. Board presentation in 8 weeks; she needs a vendor "
            "decision before then. Full budget is approved."
        ),
        "suspected_competitors": ["palantir", "servicenow"],
    },
    {
        "label": "Public Sector — Permit processing automation, $78k",
        "company_name": "verastone-gov",
        "contact_name": "Michael Tran",
        "contact_role": "Deputy Director of IT",
        "deal_size_usd": 78_000,
        "deal_context": (
            "Michael is piloting an AI project to reduce permit processing time from 120 to 30 days. "
            "Procurement requires 3 vendors on any shortlist and a formal RFP response. "
            "Budget is approved in this fiscal year ending in 60 days — unused funds expire. "
            "On-premises deployment is mandatory due to data residency policy. "
            "No strong internal champion identified beyond Michael."
        ),
        "suspected_competitors": ["servicenow", "datarobot"],
    },
    {
        "label": "Series B Logistics — Route optimisation, $18k",
        "company_name": "stonebridge-logistics",
        "contact_name": "Amy Chen",
        "contact_role": "Head of Product",
        "deal_size_usd": 18_000,
        "deal_context": (
            "Amy discovered us on LinkedIn. They process 8,000 deliveries per day and want to "
            "improve ETA accuracy from 68% to 90%+. Small engineering team of 6 developers. "
            "Looking for a low-integration solution they can launch in under 4 weeks. "
            "No formal RFP; budget is informal and estimated. Likely evaluating 2 other vendors."
        ),
        "suspected_competitors": ["datarobot"],
    },
]


async def run_demo() -> None:
    """Run the demo; a warm-up OPA 403 is expected governance enforcement, not a workload failure."""
    # New rule thresholds — lower min-sample to fire with small demo workloads
    os.environ.setdefault("MULTI_AGENT_CONTEXT_MIN_CHAINS", "2")
    os.environ.setdefault("MULTI_AGENT_ORCH_MIN_SPAWNS", "2")
    os.environ.setdefault("SWARM_DUPLICATE_MIN_GROUPS", "2")
    os.environ.setdefault("VERBOSE_OUTPUT_MIN_OBS", "2")
    pattern_repetitions = int(os.environ.get("MULTI_AGENT_PATTERN_REPETITIONS", "5"))

    explicit_gateway = os.environ.get("AEP_GATEWAY_URL") or os.environ.get("LITELLM_URL")
    gateway_url = explicit_gateway or "http://localhost:4000"
    if not gateway_url.rstrip("/").endswith("/v1"):
        gateway_url = gateway_url.rstrip("/") + "/v1"
    if explicit_gateway:
        logger.info("Gateway resolved to %s", gateway_url)
    else:
        logger.warning(
            "No AEP_GATEWAY_URL / LITELLM_URL set — falling back to %s (likely nothing "
            "is listening there). Set the gateway URL in the repo-root .env.",
            gateway_url,
        )
    api_key = os.environ.get("LITELLM_MASTER_KEY", "sk-sales-deal-intel")

    ae.init(
        project="sales-deal-intel",
        env="demo",
        api_key=api_key,
        gateway_url=gateway_url,
        langfuse_public_key=os.environ.get("LANGFUSE_PUBLIC_KEY"),
        langfuse_secret_key=os.environ.get("LANGFUSE_SECRET_KEY"),
        langfuse_host=os.environ.get("LANGFUSE_HOST", "https://us.cloud.langfuse.com"),
        default_tags={"team": "sales-engineering"},
    )

    # Warm-up call intentionally outside ae.task() — no feature/usecase/agent tags.
    # Triggers governance_gap (missing AEP attribution tags) and untagged_spend
    # (this call's cost share > UNTAGGED_SPEND_THRESHOLD).
    _warmup = ae.instrument(AsyncOpenAI())
    try:
        await _warmup.chat.completions.create(
            model="tier-low",
            messages=[{"role": "user", "content": "Warm up. Reply with OK."}],
            max_tokens=5,
        )
    except PermissionDeniedError as exc:
        logger.warning(
            "warm-up call blocked by AEP policy (expected when OPA is up: "
            "missing ae.team/ae.feature): %s", exc,
        )
    else:
        logger.info("Warm-up call sent (untagged — triggers governance_gap + untagged_spend).")

    run_deal_analysis = build_agent()

    logger.info("=" * 60)
    logger.info("Sales Deal Intelligence Agent — %d deals", len(DEALS))
    logger.info("=" * 60)

    for i, deal in enumerate(DEALS, 1):
        logger.info("\n[%d/%d] %s", i, len(DEALS), deal["label"])
        logger.info("  Company : %s", deal["company_name"])
        logger.info("  Contact : %s (%s)", deal["contact_name"], deal["contact_role"])
        logger.info("  Deal    : $%s", f"{deal['deal_size_usd']:,}")

        try:
            result = await run_deal_analysis(deal)

            qual = result["qualification"]
            pos  = result["positioning"]
            prop = result["proposal"]
            act  = result["next_action"]

            logger.info("  ✓ Qualification  : %s", qual.get("overall_qualification"))
            logger.info("  ✓ Top risks      : %s", qual.get("top_risks", []))
            logger.info("  ✓ Competitor     : %s", pos.get("primary_competitor"))
            logger.info("  ✓ Diff. angles   :")
            for angle in pos.get("differentiation_angles", []):
                logger.info("      • %s", angle)
            logger.info("  ✓ ROI headline   : %s", str(prop.get("roi_headline", ""))[:100])
            logger.info("  ✓ Pricing anchor : %s", prop.get("pricing_anchor"))
            logger.info("  ✓ Next action    : %s", str(act.get("next_action", ""))[:100])
            logger.info("  ✓ Contact target : %s", act.get("contact_target"))

        except Exception as exc:
            logger.error("  ✗ Deal analysis failed: %s", exc, exc_info=True)

    logger.info("\n" + "=" * 60)
    logger.info("All deals processed.")

    ae.flush()


if __name__ == "__main__":
    asyncio.run(run_demo())
