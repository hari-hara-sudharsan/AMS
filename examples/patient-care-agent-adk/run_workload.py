"""Run the patient-care ADK workload across AEP environments."""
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
from agent import PatientCareOrchestrator, INTAKE_PROTOCOL
from multi_agent_patterns import MultiAgentPatternsOrchestrator

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logging.getLogger("LiteLLM").setLevel(logging.CRITICAL)
logger = logging.getLogger("patient-care-agent")

SCENARIOS = [
    {"label": "Inpatient CHF exacerbation", "mrn": "MRN-4471902", "encounter_id": "ENC-2026-30117", "user_segment": "inpatient", "presentation": "72-year-old with heart failure with reduced ejection fraction admitted for dyspnea, orthopnea, six-pound weight gain, bibasilar crackles, and lower-extremity edema after missed diuretic doses.", "med_lists": {"home": ["furosemide 40mg daily", "sacubitril/valsartan 49/51mg twice daily", "metoprolol succinate 50mg daily", "apixaban 5mg twice daily"], "inpatient": ["IV furosemide 40mg twice daily", "potassium chloride 20mEq daily"]}, "lab_panel": {"BNP": "1420 pg/mL", "creatinine": "1.4 mg/dL", "potassium": "3.4 mmol/L", "sodium": "132 mmol/L", "troponin": "0.02 ng/mL"}, "faq_questions": ["Why do my legs swell when my breathing gets worse?", "Can heart fluid buildup cause swollen ankles and shortness of breath?", "What makes CHF cause weight gain so quickly?", "Is ankle swelling connected to heart failure symptoms?", "Why does lying flat make breathing harder with heart failure?"], "referral_context": "Cardiology follow-up request after inpatient diuresis for CHF exacerbation; include anticoagulation and renal monitoring context."},
    {"label": "Outpatient type-2-diabetes follow-up", "mrn": "MRN-5520188", "encounter_id": "ENC-2026-30204", "user_segment": "outpatient", "presentation": "58-year-old attending diabetes follow-up with rising home glucose, intermittent foot tingling, dietary changes after job schedule shift, and no acute distress.", "med_lists": {"current": ["metformin ER 1000mg twice daily", "semaglutide 1mg weekly", "atorvastatin 20mg nightly"], "considered": ["empagliflozin 10mg daily"]}, "lab_panel": {"A1c": "8.4%", "eGFR": "64 mL/min/1.73m2", "LDL": "88 mg/dL", "urine_albumin_creatinine": "42 mg/g"}, "faq_questions": ["Why is my blood sugar higher in the morning?", "What causes morning glucose readings to run high?", "Can overnight hormones raise my fasting sugar?", "Why do fasting diabetes numbers stay elevated?", "How should I think about repeated high morning glucose?"], "referral_context": "Endocrinology referral for worsening A1c and early albuminuria with medication access concerns."},
    {"label": "Urgent-care pediatric asthma", "mrn": "MRN-6632901", "encounter_id": "ENC-2026-30333", "user_segment": "urgent-care", "presentation": "9-year-old with wheezing after viral symptoms and soccer practice, speaking in full sentences but using mild accessory muscles; caregiver reports rescue inhaler use every four hours.", "med_lists": {"home": ["albuterol inhaler as needed", "fluticasone inhaler twice daily"], "given": ["albuterol nebulizer", "oral dexamethasone"]}, "lab_panel": {"SpO2": "94% room air", "peak_flow": "62% predicted", "respiratory_rate": "28/min", "temperature": "37.6 C"}, "faq_questions": ["How can I tell if wheezing needs urgent care?", "When is asthma breathing bad enough to be seen today?", "What signs show a child's asthma flare is serious?", "Does using albuterol often mean we should seek care?", "What asthma symptoms mean we should not wait?"], "referral_context": "Pediatric pulmonology referral for recurrent asthma flares and controller adherence review."},
]


def _gateway_url() -> str:
    url = os.environ.get("AEP_GATEWAY_URL") or os.environ.get("LITELLM_URL") or "http://localhost:4000"
    return url.rstrip("/") + "/v1" if not url.rstrip("/").endswith("/v1") else url


async def run_workload() -> None:
    os.environ.setdefault("PROMPT_COMPRESS_MIN_OBS", "2")
    os.environ.setdefault("MODEL_DOWNGRADE_MIN_OBS", "2")
    os.environ.setdefault("BATCH_MIN_COUNT", "2")
    os.environ.setdefault("CACHE_MIN_VOLUME", "5")
    os.environ.setdefault("RUNAWAY_TAIL_RATIO_T", "1.3")
    os.environ.setdefault("RUNAWAY_P99_ITER_N", "2")
    # New rule thresholds -- lower min-sample to fire with small workloads
    os.environ.setdefault("MULTI_AGENT_CONTEXT_MIN_CHAINS", "2")
    os.environ.setdefault("MULTI_AGENT_ORCH_MIN_SPAWNS", "2")
    os.environ.setdefault("SWARM_DUPLICATE_MIN_GROUPS", "2")
    os.environ.setdefault("VERBOSE_OUTPUT_MIN_OBS", "2")
    pattern_repetitions = int(os.environ.get("MULTI_AGENT_PATTERN_REPETITIONS", "5"))
    logger.info("INTAKE_PROTOCOL length: %d", len(INTAKE_PROTOCOL))
    for env in ["dev", "test", "prod"]:
        ae.init(project="patient-care", env=env, api_key=os.environ.get("LITELLM_MASTER_KEY", "sk-patient-care"), gateway_url=_gateway_url(), langfuse_public_key=os.environ.get("LANGFUSE_PUBLIC_KEY"), langfuse_secret_key=os.environ.get("LANGFUSE_SECRET_KEY"), langfuse_host=os.environ.get("LANGFUSE_HOST", "https://us.cloud.langfuse.com"), default_tags={"team": "clinical-informatics"})
        orchestrator = PatientCareOrchestrator()
        multi_agent = MultiAgentPatternsOrchestrator()
        selected = SCENARIOS if env == "prod" else SCENARIOS[:1]
        logger.info("environment=%s encounters=%d", env, len(selected))
        for scenario in selected:
            result = await orchestrator.run_encounter(scenario)
            logger.info("completed %s %s lab_iterations=%s", result["mrn"], scenario["encounter_id"], result["lab_result"]["iterations"])
            for repetition in range(pattern_repetitions):
                logger.info(
                    "Running optimization patterns encounter=%s repetition=%d/%d",
                    scenario["encounter_id"],
                    repetition + 1,
                    pattern_repetitions,
                )
                await multi_agent.run(scenario)
    ae.flush()
    wait_secs = int(os.environ.get("LANGFUSE_WAIT_SECS", "8"))
    if wait_secs:
        logger.info("waiting %ds for ingestion", wait_secs)
        await asyncio.sleep(wait_secs)


if __name__ == "__main__":
    asyncio.run(run_workload())
