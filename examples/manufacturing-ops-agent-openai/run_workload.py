"""Workload runner for the manufacturing operations LangGraph agent."""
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

import copy

import ae
from agent import ManufacturingOpsAgent, _untagged_energy_audit, _untagged_sensor_logger
from multi_agent_patterns import MultiAgentPatternsOrchestrator

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("manufacturing-ops")

SCENARIOS = [
    {"label": "Machining line spindle vibration alarm", "work_order_id": "WO-88231", "line_id": "LINE-A3", "asset_id": "CNC-MILL-07", "user_segment": "machining", "incident_description": "CNC-MILL-07 on LINE-A3 reported a spindle vibration alarm during a titanium bracket run. Operators observed chatter marks on the last six parts, spindle load oscillation between 62 and 88 percent, and a high-pitched bearing tone after warmup. The cell is due for a bearing inspection next week, but the customer order is due before the next shift change.", "downtime_minutes": 47, "defect_samples": ["chatter on bore finish", "oversize pocket by 0.09 mm", "tool wear alarm after 18 parts"], "faq_questions": ["When should I lock out a CNC spindle after a vibration alarm?", "Does a spindle vibration alarm require lockout before inspection?", "Can an operator open the CNC enclosure to inspect vibration without LOTO?", "What isolation steps apply before checking a vibrating spindle?", "How do we make a CNC vibration alarm safe for maintenance?"], "shift_notes": "Night shift held 24 suspect parts, swapped tool T14, and reduced feed override to 80 percent. Maintenance found no visible coolant contamination. Production needs a restart decision before 06:00."},
    {"label": "Packaging conveyor belt misalignment", "work_order_id": "WO-88474", "line_id": "LINE-P2", "asset_id": "CONV-PACK-12", "user_segment": "packaging", "incident_description": "CONV-PACK-12 drifted toward the drive-side guard three times in one hour. Photoeyes intermittently missed cartons, causing skewed labels and two case jams. Operators report that the tail pulley was cleaned after a sugar spill, but tracking was not revalidated under load.", "downtime_minutes": 32, "defect_samples": ["skewed label placement", "creased carton flap", "barcode unreadable after jam"], "faq_questions": ["What is the safe way to clear a jammed packaging conveyor?", "How should a conveyor jam be made safe before clearing it?", "Do I need LOTO for a carton jam on a conveyor?", "What steps keep operators safe during conveyor jam removal?", "Can I reach into a stopped conveyor to remove a jam?"], "shift_notes": "Packaging met hourly volume until the third jam. Quality placed two pallets on hold. A mechanic adjusted the snub roller one quarter turn but belt drift returned after restart."},
    {"label": "Assembly hydraulic press pressure drop", "work_order_id": "WO-88512", "line_id": "LINE-B1", "asset_id": "HYD-PRESS-04", "user_segment": "assembly", "incident_description": "HYD-PRESS-04 on LINE-B1 lost forming pressure during an automotive bracket operation. The pressure trace dropped from 2100 psi to 1670 psi during dwell, and two parts showed incomplete flange formation. A faint oil odor is present near the valve manifold, with no visible puddle.", "downtime_minutes": 41, "defect_samples": ["incomplete flange radius", "springback beyond gauge", "press dwell pressure below control limit"], "faq_questions": ["How do we safely inspect a hydraulic press pressure drop?", "What LOTO steps are needed before hydraulic press troubleshooting?", "Can maintenance check a press manifold while pressure is stored?", "How should stored hydraulic energy be released before inspection?", "What makes hydraulic press troubleshooting safe for the team?"], "shift_notes": "Assembly built ahead by 36 units before the pressure issue. Quality tagged eight brackets for dimensional review. Maintenance suspects relief valve drift or internal cylinder bypass."},
]


def _gateway_url() -> str:
    url = os.environ.get("AEP_GATEWAY_URL") or os.environ.get("LITELLM_URL") or "http://localhost:4000"
    return url.rstrip("/") + ("" if url.rstrip("/").endswith("/v1") else "/v1")


async def _run_environment(env: str, scenarios: list[dict]) -> None:
    ae.init(project="plant-operations", env=env, api_key=os.environ.get("LITELLM_MASTER_KEY", "sk-plant-operations"), gateway_url=_gateway_url(), langfuse_public_key=os.environ.get("LANGFUSE_PUBLIC_KEY"), langfuse_secret_key=os.environ.get("LANGFUSE_SECRET_KEY"), langfuse_host=os.environ.get("LANGFUSE_HOST", "https://us.cloud.langfuse.com"), default_tags={"team": "manufacturing-eng"})
    agent = ManufacturingOpsAgent()
    multi_agent = MultiAgentPatternsOrchestrator()
    pattern_repetitions = int(os.environ.get("MULTI_AGENT_PATTERN_REPETITIONS", "5"))
    logger.info("Starting %s workload with %d scenarios", env, len(scenarios))
    for scenario in scenarios:
        logger.info("Processing %s on %s asset %s", scenario["work_order_id"], scenario["line_id"], scenario["asset_id"])
        await agent.run(dict(scenario))
        await agent.safety_faq(scenario["faq_questions"], scenario["user_segment"])
        await agent.compliance_log(scenario)
        await _untagged_sensor_logger(scenario["work_order_id"])
        await _untagged_energy_audit(scenario["work_order_id"])
        for repetition in range(pattern_repetitions):
            logger.info(
                "Running optimization patterns work_order=%s repetition=%d/%d",
                scenario["work_order_id"],
                repetition + 1,
                pattern_repetitions,
            )
            await multi_agent.run(copy.deepcopy(scenario))
    ae.flush()


async def main() -> None:
    os.environ.setdefault("PROMPT_COMPRESS_MIN_OBS", "2")
    os.environ.setdefault("MODEL_DOWNGRADE_MIN_OBS", "2")
    os.environ.setdefault("BATCH_MIN_COUNT", "2")
    os.environ.setdefault("CACHE_MIN_VOLUME", "5")
    os.environ.setdefault("RUNAWAY_TAIL_RATIO_T", "1.3")
    os.environ.setdefault("RUNAWAY_P99_ITER_N", "2")
    os.environ.setdefault("MULTI_AGENT_CONTEXT_MIN_CHAINS", "2")
    os.environ.setdefault("MULTI_AGENT_ORCH_MIN_SPAWNS", "2")
    os.environ.setdefault("SWARM_DUPLICATE_MIN_GROUPS", "2")
    os.environ.setdefault("VERBOSE_OUTPUT_MIN_OBS", "2")
    for env in ["dev", "test", "prod"]:
        await _run_environment(env, SCENARIOS if env == "prod" else SCENARIOS[:1])
    logger.info("Manufacturing workload complete")


if __name__ == "__main__":
    asyncio.run(main())
