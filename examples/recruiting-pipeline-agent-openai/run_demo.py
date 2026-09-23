"""Demo runner for the recruiting-pipeline-agent.

Runs three candidate scenarios across three user segments, with FAQ repetition to
trigger the semantic cache action item. All action-item rules are covered:

  prompt_compress   → RoleProfileAgent (large competency-framework system prompt)
  model_downgrade   → ResumeScreenAgent + SkillAssessmentAgent (frontier model)
  enable_cache      → CandidateFAQAgent (semantically similar questions × 5)
  batch_candidate   → InterviewPackAgent + ComplianceScreenAgent (latency_tier=batch)
  untagged_spend    → _untagged_background_check + _untagged_reference_pull
  governance_gap    → ComplianceScreenAgent (missing user_segment)
  runaway_risk      → CompensationBenchmarkAgent (multi-pass retry loop)

Usage:
  cd examples/recruiting-pipeline-agent-openai
  uv run python run_demo.py

Env (loaded from repo-root .env; services/gateway/.env optional override):
  AEP_GATEWAY_URL / LITELLM_URL
  LITELLM_MASTER_KEY
  LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY / LANGFUSE_HOST

Threshold env vars for faster rule triggering at demo volume:
  PROMPT_CALL_THRESHOLD=3          (default 100)
  PROMPT_TOKEN_THRESHOLD=1200      (default 1500)
  RULE_EVAL_INTERVAL_SECONDS=30    (fire scheduler 30s after demo)
  LANGFUSE_WAIT_SECS=20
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
from agent import RecruitingPipelineOrchestrator
from multi_agent_patterns import MultiAgentPatternsOrchestrator

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("recruiting-demo")

# ---------------------------------------------------------------------------
# Demo scenarios — each maps to a user segment
# ---------------------------------------------------------------------------

SCENARIOS = [
    # --- campus-hire: intern→FTE, simple comp band, 1 benchmark pass ---
    {
        "label": "Campus: SE Intern→FTE, Boston (1 candidate, 1 comp pass)",
        "user_segment": "campus-hire",
        "candidate_name": "Alex Rivera",
        "role": "Software Engineer",
        "level": "L3",
        "location": "Boston, MA",
        "resume_summary": (
            "CS senior at Northeastern University. Two internships: backend API work in Python at a "
            "fintech startup, and a data pipeline project in Go at a mid-size SaaS company. "
            "Contributed to open-source Rust project (50 stars). Strong algorithms fundamentals, "
            "limited system design exposure. GPA 3.8, Dean's List."
        ),
        "faq_questions": [
            "What is the salary range for this role?",
            "What's the compensation band for this position?",
            "How much does this job pay?",
            "Can you share the pay range for the role?",
            "What is the total compensation for this position?",
        ],
    },
    # --- executive-hire: VP Engineering, SF, 4 comp passes → tail risk ---
    {
        "label": "Executive: VP of Engineering, San Francisco (4 comp passes → tail risk)",
        "user_segment": "executive-hire",
        "candidate_name": "Dr. Priya Nair",
        "role": "VP of Engineering",
        "level": "L7",
        "location": "San Francisco, CA",
        "resume_summary": (
            "18 years engineering leadership. Currently SVP Engineering at a Series D AI infrastructure "
            "company (300-person eng org). Previously built and scaled the ML platform at a FAANG company "
            "from 0 to 500 engineers. Published 3 papers on distributed systems (SOSP, OSDI). "
            "Speaker at QCon, SREcon. Led two successful M&A integrations. "
            "MBA from Wharton, PhD EECS from MIT."
        ),
        "faq_questions": [
            "What does the equity package look like for this level?",
            "How is equity structured for executive hires?",
        ],
    },
    # --- experienced-hire: Senior Data Scientist, Remote, 2 comp passes ---
    {
        "label": "Experienced: Senior Data Scientist, Remote (2 comp passes)",
        "user_segment": "experienced-hire",
        "candidate_name": "Marcus Chen",
        "role": "Senior Data Scientist",
        "level": "L5",
        "location": "Remote (US)",
        "resume_summary": (
            "6 years in ML/data science. Currently Staff DS at e-commerce company, owning the "
            "recommendation engine (lifted GMV by 12%). Strong in Python, PyTorch, Spark, and "
            "Databricks. Experience shipping RAG systems and fine-tuning LLMs. "
            "Published Kaggle grandmaster. Limited people management experience."
        ),
        "faq_questions": [
            "What's the remote work policy?",
            "How does the team handle remote collaboration?",
            "Is this role fully remote or hybrid?",
        ],
    },
]


async def run_demo() -> None:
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
    api_key = os.environ.get("LITELLM_MASTER_KEY", "sk-demo-recruiting")
    langfuse_wait = int(os.environ.get("LANGFUSE_WAIT_SECS", "20"))

    ae.init(
        project="recruiting-demo",
        env="demo",
        api_key=api_key,
        gateway_url=gateway_url,
        langfuse_public_key=os.environ.get("LANGFUSE_PUBLIC_KEY"),
        langfuse_secret_key=os.environ.get("LANGFUSE_SECRET_KEY"),
        langfuse_host=os.environ.get("LANGFUSE_HOST", "https://us.cloud.langfuse.com"),
        default_tags={"team": "talent-eng"},
    )

    # Lower statistical floors so rules trigger at demo volume.
    os.environ.setdefault("PROMPT_COMPRESS_MIN_OBS", "2")
    os.environ.setdefault("MODEL_DOWNGRADE_MIN_OBS", "2")
    os.environ.setdefault("BATCH_MIN_COUNT", "2")
    os.environ.setdefault("CACHE_MIN_VOLUME", "5")
    # Lower tail-risk thresholds for demo volume.
    # 3 scenarios with CompensationBenchmarkAgent produce iterations=[1,2,4]:
    #   p99_iterations=3 (>2 triggers), tail_ratio~1.98 (>1.9 triggers).
    os.environ.setdefault("RUNAWAY_TAIL_RATIO_T", "1.9")
    os.environ.setdefault("RUNAWAY_P99_ITER_N", "2")

    orchestrator = RecruitingPipelineOrchestrator()

    logger.info("=" * 60)
    logger.info("AEP Recruiting Pipeline Demo — %d scenarios", len(SCENARIOS))
    logger.info("Rules targeted: prompt_compress, model_downgrade,")
    logger.info("  enable_cache, batch_candidate, untagged_spend, governance_gap,")
    logger.info("  runaway_risk (CompensationBenchmarkAgent retry loop)")
    logger.info("=" * 60)

    results = []
    for i, scenario in enumerate(SCENARIOS, 1):
        label = scenario.pop("label")
        faq_questions = scenario.pop("faq_questions")
        logger.info("\n[%d/%d] %s", i, len(SCENARIOS), label)
        try:
            result = await orchestrator.evaluate_candidate(
                **scenario,
                faq_questions=faq_questions,
            )
            results.append(result)
            logger.info(
                "  ✓ Done — candidate=%s segment=%s comp_passes=%d compliant=%s",
                result["candidate_name"],
                result["user_segment"],
                result["bench_attempts"],
                result["compliant"],
            )
            logger.info("  Memo (first 200 chars): %s", str(result["decision_memo"])[:200])
        except Exception as exc:
            logger.error("  ✗ Scenario failed: %s", exc)
        scenario["label"] = label
        scenario["faq_questions"] = faq_questions

    logger.info("\n" + "=" * 60)
    logger.info("All scenarios complete. Flushing telemetry to Langfuse...")
    ae.flush()
    logger.info("Waiting %ds for Langfuse indexing...", langfuse_wait)
    await asyncio.sleep(langfuse_wait)

    scheduler_interval = int(os.environ.get("RULE_EVAL_INTERVAL_SECONDS", "3600"))
    logger.info(
        "Action-item scheduler fires every %ds. "
        "Set RULE_EVAL_INTERVAL_SECONDS=30 to trigger quickly.",
        scheduler_interval,
    )
    logger.info("=" * 60)
    logger.info("Demo complete. Check the AEP dashboard for action items.")
    logger.info("Expected action items: prompt_compress, model_downgrade (×2),")
    logger.info("  enable_cache, batch_candidate (×2), untagged_spend, governance_gap,")
    logger.info("  runaway_risk (comp-benchmarking feature, executive-hire segment)")
    logger.info("=" * 60)


if __name__ == "__main__":
    asyncio.run(run_demo())
