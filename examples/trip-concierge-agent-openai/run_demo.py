"""Demo runner for the trip-concierge-agent — the NO-SDK discovery demo.

Unlike every other example, this workload never imports the ``ae`` SDK and
never sends identity tags. It exercises the ADR-0014 loop end to end:

  1. Bootstrap an org-wide virtual key (alias ``trip-concierge``) — the only
     onboarding step a no-SDK tenant performs. The alias is the discovery
     job's project signal; the key is cached in .demo-virtual-key for reruns.
  2. Fire the travel workload through the gateway with a bare OpenAI client.
     All traffic lands in Langfuse with gateway fallback tags only
     (project=default, team/feature/agent=unknown) + capture signals
     (ae.client_ip / ae.client_host / ae.key_alias / ae.user_agent).
  3. The AIE ``agent_discovery`` job (default hourly; set
     AEP_AGENT_DISCOVERY_INTERVAL_MINUTES=1 for the demo) fingerprints the
     untagged traces, infers the six ae.* tags, persists them to
     ``discovered_agents``, backfills the historical traces, and the gateway
     discovery-stamp hook starts tagging new calls in real time.
  4. The rule scheduler then finds fully attributed (project, feature) scopes
     and fires the same action items the SDK examples produce.

Rules covered (post-discovery) + tail-risk:
  prompt_compress   → EntryRequirementsBriefingAgent (large visa-KB system prompt)
  model_downgrade   → PremiumFareDeskAgent (frontier model, trivial questions)
  enable_cache      → TransferFAQDeskAgent (near-duplicate FAQs × repeats)
  batch_candidate   → OvernightItineraryDigestAgent (batch markers + burst arrivals)
  runaway_risk      → ReservationLedgerAuditorAgent (retry-loop cost/iteration tail)
  untagged_spend    → ALL pre-discovery traffic (that's the whole point)
  governance_gap    → ALL pre-discovery traffic (missing feature/team/agent/usecase)
  TAIL-RISK RETRY TRENDS → ReservationLedgerAuditorAgent stamps ae.retries>0
                           (existing examples never populate this panel)

Usage:
  cd examples/trip-concierge-agent-openai
  uv run python run_demo.py

Env (loaded from repo-root .env; services/gateway/.env optional override):
  AEP_GATEWAY_URL / LITELLM_URL
  LITELLM_MASTER_KEY

AIE-side env for a fast demo loop (set where the AIE runs):
  AEP_AGENT_DISCOVERY_INTERVAL_MINUTES=1   (default 60)
  RULE_EVAL_INTERVAL_SECONDS=60            (default 3600)
  PROMPT_COMPRESS_MIN_OBS=2  MODEL_DOWNGRADE_MIN_OBS=2
  BATCH_MIN_COUNT=2  CACHE_MIN_VOLUME=5
  RUNAWAY_TAIL_RATIO_T=1.9  RUNAWAY_P99_ITER_N=2
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
from pathlib import Path
from typing import Any, Optional

import httpx

ROOT = Path(__file__).parent.parent.parent
KEY_CACHE = Path(__file__).parent / ".demo-virtual-key"
sys.path.insert(0, str(ROOT / "packages" / "ae-sdk"))

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    load_dotenv(ROOT / "services" / "gateway" / ".env", override=False)
except ImportError:
    pass

import ae  # noqa: E402 -- used only by multi_agent_patterns, not the no-SDK demo agents

sys.path.insert(0, str(Path(__file__).parent))
from agent import TripConciergeOrchestrator  # noqa: E402
from multi_agent_patterns import MultiAgentPatternsOrchestrator  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("trip-concierge")

KEY_ALIAS = "trip-concierge"

SCENARIOS: list[dict[str, Any]] = [
    {
        "label": "Standard: Denver → Lisbon (product offsite)",
        "audit_tier": "standard",
        "citizenship": "United States",
        "destination": "Lisbon",
        "routing": "DEN → EWR → LIS (United codeshare on TAP)",
        "purpose": "internal product offsite",
        "dates": "2026-09-14 to 2026-09-19",
        "fare_questions": [
            "Does Polaris business include lounge access at EWR?",
            "Can I use miles to upgrade a discounted economy fare on TAP?",
        ],
        "faq_questions": [
            "How do I get from Lisbon airport to the city center?",
            "Best way from LIS airport into central Lisbon?",
            "What's the fastest transfer from Lisbon airport to downtown?",
        ],
        "itinerary_records": [
            {"traveler": "R. Alvarez", "route": "DEN-EWR-LIS", "dates": "09/14-09/19", "airfare_usd": 1240, "hotel_usd": 890},
            {"traveler": "P. Chen", "route": "SFO-LIS", "dates": "09/14-09/19", "airfare_usd": 1410, "hotel_usd": 890},
            {"traveler": "M. Okafor", "route": "ORD-LIS", "dates": "09/13-09/19", "airfare_usd": 1180, "hotel_usd": 1068},
        ],
        "booking_records": {
            "airfare": [1240, 1410, 1180],
            "lodging_nightly_usd": 178,
            "nights": 5,
            "travelers": 3,
            "ground_transfers_usd": 210,
        },
    },
    {
        "label": "Enhanced: Boston → Tokyo (client workshops)",
        "audit_tier": "enhanced",
        "citizenship": "United States",
        "destination": "Tokyo",
        "routing": "BOS → HND direct (JAL)",
        "purpose": "client workshops",
        "dates": "2026-10-05 to 2026-10-10",
        "fare_questions": [
            "Is premium economy upgradeable to business with points on JAL?",
            "Which fare classes earn full mileage on JAL transpacific routes?",
        ],
        "faq_questions": [
            "How do I get from Haneda airport to Shibuya?",
            "Best transport from HND to Shibuya?",
            "Fastest way from Haneda into Shibuya?",
        ],
        "itinerary_records": [
            {"traveler": "S. Iyer", "route": "BOS-HND", "dates": "10/05-10/10", "airfare_usd": 2350, "hotel_usd": 1400},
            {"traveler": "D. Wallace", "route": "BOS-HND", "dates": "10/05-10/10", "airfare_usd": 2350, "hotel_usd": 1400},
        ],
        "booking_records": {
            "airfare": [2350, 2350],
            "lodging_nightly_usd": 280,
            "nights": 5,
            "travelers": 2,
            "ground_transfers_usd": 160,
        },
    },
    {
        "label": "Forensic: London → Riyadh (executive delegation)",
        "audit_tier": "forensic",
        "citizenship": "United Kingdom",
        "destination": "Riyadh",
        "routing": "LHR → RUH direct (BA)",
        "purpose": "executive delegation, contract signing",
        "dates": "2026-11-02 to 2026-11-05",
        "fare_questions": [
            "Does BA first class include chauffeur service in Riyadh?",
            "What is the change fee on a flexible business fare LHR-RUH?",
        ],
        "faq_questions": [
            "How do I get from Riyadh airport to the diplomatic quarter?",
            "Best way from RUH airport to the Diplomatic Quarter?",
        ],
        "itinerary_records": [
            {"traveler": "A. Whitmore", "route": "LHR-RUH", "dates": "11/02-11/05", "airfare_usd": 4800, "hotel_usd": 1650},
            {"traveler": "K. Osei", "route": "LHR-RUH", "dates": "11/02-11/05", "airfare_usd": 4800, "hotel_usd": 1650},
            {"traveler": "J. Farrow", "route": "LHR-RUH", "dates": "11/02-11/05", "airfare_usd": 3900, "hotel_usd": 1650},
        ],
        "booking_records": {
            "airfare": [4800, 4800, 3900],
            "lodging_nightly_usd": 550,
            "nights": 3,
            "travelers": 3,
            "ground_transfers_usd": 480,
        },
    },
]


def _resolve_gateway() -> str:
    explicit = os.environ.get("AEP_GATEWAY_URL") or os.environ.get("LITELLM_URL")
    gateway_url = explicit or "http://localhost:4000"
    if not gateway_url.rstrip("/").endswith("/v1"):
        gateway_url = gateway_url.rstrip("/") + "/v1"
    if explicit:
        logger.info("Gateway resolved to %s", gateway_url)
    else:
        logger.warning(
            "No AEP_GATEWAY_URL / LITELLM_URL set — falling back to %s. "
            "Set the gateway URL in the repo-root .env.", gateway_url,
        )
    return gateway_url


async def _ensure_virtual_key(gateway_url: str, master_key: str) -> str:
    """Bootstrap the tenant's org-wide virtual key (alias = project signal).

    This is the ONE onboarding step a no-SDK tenant performs. The generated
    key is cached in .demo-virtual-key so reruns reuse the same alias/key.
    Falls back to the master key on any failure (discovery then infers the
    project from the travel domain instead of the alias).
    """
    if KEY_CACHE.exists():
        cached = KEY_CACHE.read_text().strip()
        if cached:
            logger.info("Reusing cached virtual key (alias=%s)", KEY_ALIAS)
            return cached
    admin_base = gateway_url.rstrip("/").removesuffix("/v1")
    try:
        async with httpx.AsyncClient(base_url=admin_base, timeout=15.0, verify=False) as client:
            resp = await client.post(
                "/key/generate",
                headers={"Authorization": f"Bearer {master_key}"},
                json={"key_alias": KEY_ALIAS, "metadata": {"demo": "trip-concierge"}},
            )
            resp.raise_for_status()
            key = resp.json().get("key", "")
        if key:
            KEY_CACHE.write_text(key)
            logger.info("Virtual key generated (alias=%s) and cached", KEY_ALIAS)
            return key
    except Exception as exc:
        logger.warning(
            "Virtual-key bootstrap failed (%s) — falling back to the master key. "
            "Discovery will infer the project from the travel domain instead of "
            "the key alias.", exc,
        )
    return master_key


async def run_demo() -> None:
    gateway_url = _resolve_gateway()
    master_key = os.environ.get("LITELLM_MASTER_KEY", "sk-demo-trip-concierge")
    api_key = await _ensure_virtual_key(gateway_url, master_key)

    orchestrator = TripConciergeOrchestrator(gateway_url, api_key)

    # New rule thresholds — lower min-sample to fire with small workloads.
    os.environ.setdefault("MULTI_AGENT_CONTEXT_MIN_CHAINS", "2")
    os.environ.setdefault("MULTI_AGENT_ORCH_MIN_SPAWNS", "2")
    os.environ.setdefault("SWARM_DUPLICATE_MIN_GROUPS", "2")
    os.environ.setdefault("VERBOSE_OUTPUT_MIN_OBS", "2")
    pattern_repetitions = int(os.environ.get("MULTI_AGENT_PATTERN_REPETITIONS", "5"))

    # Unlike the rest of this demo, the multi-agent patterns module uses the
    # ae SDK directly (it needs ae.task()'s hierarchy metadata + ae.instrument()
    # to shape observations for the AIE rules) — it is a separate, tagged
    # project from the no-SDK discovery traffic above.
    ae.init(
        project="trip-concierge-patterns",
        env="dev",
        api_key=api_key,
        gateway_url=gateway_url,
        langfuse_public_key=os.environ.get("LANGFUSE_PUBLIC_KEY"),
        langfuse_secret_key=os.environ.get("LANGFUSE_SECRET_KEY"),
        langfuse_host=os.environ.get("LANGFUSE_HOST", "https://us.cloud.langfuse.com"),
        default_tags={"team": "travel-ops"},
    )
    multi_agent = MultiAgentPatternsOrchestrator(gateway_url, api_key)

    logger.info("=" * 60)
    logger.info("AEP Trip Concierge Demo — NO SDK, NO TAGS (ADR-0014)")
    logger.info("Every ae.* identity tag on this traffic will be INFERRED by the")
    logger.info("agent-discovery job from Langfuse traces, then backfilled and")
    logger.info("stamped on future calls at the gateway.")
    logger.info("=" * 60)

    for i, scenario in enumerate(SCENARIOS, 1):
        logger.info("\n[%d/%d] %s", i, len(SCENARIOS), scenario["label"])
        try:
            result = await orchestrator.handle_trip(scenario)
            logger.info(
                "  ✓ Done — destination=%s audit_attempts=%d audit_retries=%d",
                result["destination"], result["audit_attempts"], result["audit_retries"],
            )
        except Exception as exc:
            logger.error("  ✗ Scenario failed: %s", exc)

        for repetition in range(pattern_repetitions):
            logger.info(
                "  Running multi-agent patterns trip=%s repetition=%d/%d",
                scenario["label"], repetition + 1, pattern_repetitions,
            )
            await multi_agent.run(scenario)

    ae.flush()

    logger.info("\n" + "=" * 60)
    logger.info("Workload complete. What happens next:")
    logger.info("  1. NOW        — Overview shows spend under project 'default' /")
    logger.info("                  'unknown'; untagged_spend + governance_gap fire.")
    logger.info("  2. NOW        — Tail Risk → Agent Retry Trends populates from the")
    logger.info("                  ledger auditor (ae.retries up to 3, forensic tier).")
    logger.info("  3. +1 cycle   — agent_discovery infers the six tags for all 5")
    logger.info("                  agents (project=%s via key alias), backfills", KEY_ALIAS)
    logger.info("                  Langfuse, and the gateway stamps new calls live.")
    logger.info("  4. +1 rule run— prompt_compress, model_downgrade, enable_cache,")
    logger.info("                  batch_candidate, runaway_risk fire on the now-")
    logger.info("                  attributed (project, feature) scopes.")
    logger.info("Check GET /discovery/agents on the Control Plane to watch step 3.")
    logger.info("=" * 60)


if __name__ == "__main__":
    asyncio.run(run_demo())
