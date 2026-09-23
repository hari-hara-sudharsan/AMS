"""Patient Care Agent — AEP Google ADK integration."""
from __future__ import annotations

import json
import logging
import os
import uuid
from typing import Any

import ae
import ae.adk
import ae._config
import httpx
import litellm
from google.adk.agents import LlmAgent
from google.adk.models.lite_llm import LiteLlm
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types
from openai import AsyncOpenAI, PermissionDeniedError

logger = logging.getLogger(__name__)

FLASH_MODEL = "tier-low"
FRONTIER_MODEL = "tier-high"
MID_MODEL = "tier-mid"
# tier-auto: gateway quality router classifies each prompt and picks the tier
AUTO_MODEL = "tier-auto"
APP_NAME = "patient-care-agent"
USER_ID = "clinical-informatics-user"
_HTTP_CLIENT = httpx.AsyncClient(verify=False)

# The gateway returns bare model names (e.g. "tier-high") that local litellm
# cannot map to a provider when computing client-side cost estimates. Cost is
# tracked authoritatively at the gateway, so suppress litellm's repeated
# "Provider List: ..." help-text prints — they are noise, not failures.
litellm.suppress_debug_info = True

INTAKE_PROTOCOL = "CLINICAL INTAKE OPERATING STANDARD 2026. This protocol supports fictional patient-care workflow training. Capture chief concern in the patient or caregiver's words, then convert it into structured facts without inventing diagnoses. Verify identity using medical record number and encounter identifier, document source reliability, arrival mode, current location, and whether the patient can participate in history taking. \n\nTRIAGE SCALES. Emergency Severity Index level one means immediate life-saving intervention is needed: absent airway, pulselessness, severe respiratory failure, unresponsive state, active major bleeding, anaphylaxis with airway compromise, or persistent seizure. Level two means high-risk clinical situation, new confusion, lethargy, severe distress, chest pressure with diaphoresis, stroke symptoms, ectopic pregnancy concern, sepsis screen positive, suicidal intent with plan, or severe pediatric work of breathing. Level three usually needs multiple resources with stable physiology. Level four usually needs one resource. Level five needs no acute resources. \n\nVITAL SIGN RANGES. Adults: heart rate 60 to 100, respiratory rate 12 to 20, systolic blood pressure 90 to 140, oxygen saturation at least 95 percent on room air, temperature 36.1 to 37.2 Celsius. Critical adult flags include heart rate above 130 or below 45, respiratory rate above 30 or below 8, systolic pressure below 90, oxygen saturation below 90, fever above 39.5, hypothermia below 35, or new altered mental status. Pediatric ranges must be age-adjusted, weight in kilograms is mandatory, and caregiver report should be separated from observed findings. \n\nHISTORY METHOD. Use OPQRST for pain and OLDCARTS for other symptoms: onset, location, duration, character, aggravating factors, relieving factors, timing, and severity. Include pertinent negatives that materially change urgency. Ask about pregnancy possibility when clinically relevant. For respiratory complaints record baseline oxygen requirement, inhaler use, trigger exposure, speech limitation, accessory muscle use, and prior intubation. For heart failure record dry weight, recent weight change, orthopnea, edema, diuretic adherence, salt intake, and device history. \n\nMEDICATION RECONCILIATION. Record medication name, dose, route, frequency, last taken time, adherence barriers, source of truth, and whether each medicine was continued, held, or changed. High-alert groups require explicit handling: anticoagulants, antiplatelets, insulin, sulfonylureas, opioids, benzodiazepines, antiepileptics, digoxin, antiarrhythmics, immunosuppressants, chemotherapy, and concentrated electrolytes. Flag duplicate therapy, renal dosing concerns, hypoglycemia risk, bleeding risk, QT prolongation combinations, serotonin toxicity combinations, and medicines needing therapeutic monitoring. \n\nALLERGIES AND ADVERSE REACTIONS. Separate true allergy from intolerance. Document culprit, reaction, severity, date or age at reaction, treatment required, and whether rechallenge occurred. Do not convert nausea into anaphylaxis. If unknown reaction is reported, keep it as unknown and recommend verification. Include contrast, latex, food, and vaccine reactions only when relevant to current care. \n\nDOCUMENTATION STANDARDS. Output must be concise but complete, suitable for EHR review. Do not include full street addresses, government identifiers, insurance numbers, or nonessential family details. Use neutral clinical language. Quote statements only when clinically useful. Distinguish patient-reported, caregiver-reported, chart-derived, and observed information. Mark uncertainty explicitly. Never fabricate lab values, imaging results, physical findings, consent status, or clinician orders. \n\nCONSENT AND CAPACITY. Document verbal consent for intake assistance when present. If capacity is uncertain, note reason: intoxication, delirium, severe pain, language barrier, cognitive impairment, or age. Identify surrogate relationship when caregiver speaks for patient. For minors, record guardian presence and emergency exception if applicable. Interpreter services must be offered for preferred language other than English; record modality and interpreter identifier when provided. Do not use minor children as interpreters. \n\nSAFETY SCREENING. Screen for fall risk, suicide risk, violence risk, neglect, abuse, trafficking, food insecurity, housing instability, transportation barriers, and inability to obtain medicines. Escalate immediate safety concerns. For suicidal ideation record passive thoughts, active thoughts, plan, intent, means, prior attempts, protective factors, and current supervision. For abuse concerns describe objective findings and reporting pathway without accusatory language. \n\nCARE CONTEXT. For inpatient encounters capture admission reason, service, code status if known, isolation status, lines, drains, oxygen delivery, diet, mobility baseline, discharge barriers, and pending consults. For outpatient encounters capture visit goal, chronic disease control, home monitoring, adherence, preventive care gaps, and follow-up capacity. For urgent-care encounters capture immediate red flags, transfer criteria, return precautions, and whether same-day emergency evaluation is needed. \n\nOUTPUT JSON SCHEMA. Return valid JSON only with keys: mrn, encounter_id, source_reliability, chief_concern, user_segment, triage_level, triage_rationale, abnormal_vitals, red_flags, history_summary, medication_reconciliation, allergies, consent_status, interpreter_services, safety_screen, documentation_gaps, immediate_actions, follow_up_questions, and confidence. Lists must be arrays. Unknown values must be null rather than invented. Confidence is a number from 0 to 1. \n\nCLINICAL INTAKE OPERATING STANDARD 2026. This protocol supports fictional patient-care workflow training. Capture chief concern in the patient or caregiver's words, then convert it into structured facts without inventing diagnoses. Verify identity using medical record number and encounter identifier, document source reliability, arrival mode, current location, and whether the patient can participate in history taking. \n\nTRIAGE SCALES. Emergency Severity Index level one means immediate life-saving intervention is needed: absent airway, pulselessness, severe respiratory failure, unresponsive state, active major bleeding, anaphylaxis with airway compromise, or persistent seizure. Level two means high-risk clinical situation, new confusion, lethargy, severe distress, chest pressure with diaphoresis, stroke symptoms, ectopic pregnancy concern, sepsis screen positive, suicidal intent with plan, or severe pediatric work of breathing. Level three usually needs multiple resources with stable physiology. Level four usually needs one resource. Level five needs no acute resources. \n\nVITAL SIGN RANGES. Adults: heart rate 60 to 100, respiratory rate 12 to 20, systolic blood pressure 90 to 140, oxygen saturation at least 95 percent on room air, temperature 36.1 to 37.2 Celsius. Critical adult flags include heart rate above 130 or below 45, respiratory rate above 30 or below 8, systolic pressure below 90, oxygen saturation below 90, fever above 39.5, hypothermia below 35, or new altered mental status. Pediatric ranges must be age-adjusted, weight in kilograms is mandatory, and caregiver report should be separated from observed findings. \n\nHISTORY METHOD. Use OPQRST for pain and OLDCARTS for other symptoms: onset, location, duration, character, aggravating factors, relieving factors, timing, and severity. Include pertinent negatives that materially change urgency. Ask about pregnancy possibility when clinically relevant. For respiratory complaints record baseline oxygen requirement, inhaler use, trigger exposure, speech limitation, accessory muscle use, and prior intubation. For heart failure record dry weight, recent weight change, orthopnea, edema, diuretic adherence, salt intake, and device history. \n\nMEDICATION RECONCILIATION. Record medication name, dose, route, frequency, last taken time, adherence barriers, source of truth, and whether each medicine was continued, held, or changed. High-alert groups require explicit handling: anticoagulants, antiplatelets, insulin, sulfonylureas, opioids, benzodiazepines, antiepileptics, digoxin, antiarrhythmics, immunosuppressants, chemotherapy, and concentrated electrolytes. Flag duplicate therapy, renal dosing concerns, hypoglycemia risk, bleeding risk, QT prolongation combinations, serotonin toxicity combinations, and medicines needing therapeutic monitoring. \n\nALLERGIES AND ADVERSE REACTIONS. Separate true allergy from intolerance. Document culprit, reaction, severity, date or age at reaction, treatment required, and whether rechallenge occurred. Do not convert nausea into anaphylaxis. If unknown reaction is reported, keep it as unknown and recommend verification. Include contrast, latex, food, and vaccine reactions only when relevant to current care. \n\nDOCUMENTATION STANDARDS. Output must be concise but complete, suitable for EHR review. Do not include full street addresses, government identifiers, insurance numbers, or nonessential family details. Use neutral clinical language. Quote statements only when clinically useful. Distinguish patient-reported, caregiver-reported, chart-derived, and observed information. Mark uncertainty explicitly. Never fabricate lab values, imaging results, physical findings, consent status, or clinician orders. \n\nCONSENT AND CAPACITY. Document verbal consent for intake assistance when present. If capacity is uncertain, note reason: intoxication, delirium, severe pain, language barrier, cognitive impairment, or age. Identify surrogate relationship when caregiver speaks for patient. For minors, record guardian presence and emergency exception if applicable. Interpreter services must be offered for preferred language other than English; record modality and interpreter identifier when provided. Do not use minor children as interpreters. \n\nSAFETY SCREENING. Screen for fall risk, suicide risk, violence risk, neglect, abuse, trafficking, food insecurity, housing instability, transportation barriers, and inability to obtain medicines. Escalate immediate safety concerns. For suicidal ideation record passive thoughts, active thoughts, plan, intent, means, prior attempts, protective factors, and current supervision. For abuse concerns describe objective findings and reporting pathway without accusatory language. \n\nCARE CONTEXT. For inpatient encounters capture admission reason, service, code status if known, isolation status, lines, drains, oxygen delivery, diet, mobility baseline, discharge barriers, and pending consults. For outpatient encounters capture visit goal, chronic disease control, home monitoring, adherence, preventive care gaps, and follow-up capacity. For urgent-care encounters capture immediate red flags, transfer criteria, return precautions, and whether same-day emergency evaluation is needed. \n\nOUTPUT JSON SCHEMA. Return valid JSON only with keys: mrn, encounter_id, source_reliability, chief_concern, user_segment, triage_level, triage_rationale, abnormal_vitals, red_flags, history_summary, medication_reconciliation, allergies, consent_status, interpreter_services, safety_screen, documentation_gaps, immediate_actions, follow_up_questions, and confidence. Lists must be arrays. Unknown values must be null rather than invented. Confidence is a number from 0 to 1. \n\nCLINICAL INTAKE OPERATING STANDARD 2026. This protocol supports fictional patient-care workflow training. Capture chief concern in the patient or caregiver's words, then convert it into structured facts without inventing diagnoses. Verify identity using medical record number and encounter identifier, document source reliability, arrival mode, current location, and whether the patient can participate in history taking. \n\nTRIAGE SCALES. Emergency Severity Index level one means immediate life-saving intervention is needed: absent airway, pulselessness, severe respiratory failure, unresponsive state, active major bleeding, anaphylaxis with airway compromise, or persistent seizure. Level two means high-risk clinical situation, new confusion, lethargy, severe distress, chest pressure with diaphoresis, stroke symptoms, ectopic pregnancy concern, sepsis screen positive, suicidal intent with plan, or severe pediatric work of breathing. Level three usually needs multiple resources with stable physiology. Level four usually needs one resource. Level five needs no acute resources. \n\nVITAL SIGN RANGES. Adults: heart rate 60 to 100, respiratory rate 12 to 20, systolic blood pressure 90 to 140, oxygen saturation at least 95 percent on room air, temperature 36.1 to 37.2 Celsius. Critical adult flags include heart rate above 130 or below 45, respiratory rate above 30 or below 8, systolic pressure below 90, oxygen saturation below 90, fever above 39.5, hypothermia below 35, or new altered mental status. Pediatric ranges must be age-adjusted, weight in kilograms is mandatory, and caregiver report should be separated from observed findings. \n\nHISTORY METHOD. Use OPQRST for pain and OLDCARTS for other symptoms: onset, location, duration, character, aggravating factors, relieving factors, timing, and severity. Include pertinent negatives that materially change urgency. Ask about pregnancy possibility when clinically relevant. For respiratory complaints record baseline oxygen requirement, inhaler use, trigger exposure, speech limitation, accessory muscle use, and prior intubation. For heart failure record dry weight, recent weight change, orthopnea, edema, diuretic adherence, salt intake, and device history. \n\nMEDICATION RECONCILIATION. Record medication name, dose, route, frequency, last taken time, adherence barriers, source of truth, and whether each medicine was continued, held, or changed. High-alert groups require explicit handling: anticoagulants, antiplatelets, insulin, sulfonylureas, opioids, benzodiazepines, antiepileptics, digoxin, antiarrhythmics, immunosuppressants, chemotherapy, and concentrated electrolytes. Flag duplicate therapy, renal dosing concerns, hypoglycemia risk, bleeding risk, QT prolongation combinations, serotonin toxicity combinations, and medicines needing therapeutic monitoring. \n\nALLERGIES AND ADVERSE REACTIONS. Separate true allergy from intolerance. Document culprit, reaction, severity, date or age at reaction, treatment required, and whether rechallenge occurred. Do not convert nausea into anaphylaxis. If unknown reaction is reported, keep it as unknown and recommend verification. Include contrast, latex, food, and vaccine reactions only when relevant to current care. \n\nDOCUMENTATION STANDARDS. Output must be concise but complete, suitable for EHR review. Do not include full street addresses, government identifiers, insurance numbers, or nonessential family details. Use neutral clinical language. Quote statements only when clinically useful. Distinguish patient-reported, caregiver-reported, chart-derived, and observed information. Mark uncertainty explicitly. Never fabricate lab values, imaging results, physical findings, consent status, or clinician orders. \n\nCONSENT AND CAPACITY. Document verbal consent for intake assistance when present. If capacity is uncertain, note reason: intoxication, delirium, severe pain, language barrier, cognitive impairment, or age. Identify surrogate relationship when caregiver speaks for patient. For minors, record guardian presence and emergency exception if applicable. Interpreter services must be offered for preferred language other than English; record modality and interpreter identifier when provided. Do not use minor children as interpreters. \n\nSAFETY SCREENING. Screen for fall risk, suicide risk, violence risk, neglect, abuse, trafficking, food insecurity, housing instability, transportation barriers, and inability to obtain medicines. Escalate immediate safety concerns. For suicidal ideation record passive thoughts, active thoughts, plan, intent, means, prior attempts, protective factors, and current supervision. For abuse concerns describe objective findings and reporting pathway without accusatory language. \n\nCARE CONTEXT. For inpatient encounters capture admission reason, service, code status if known, isolation status, lines, drains, oxygen delivery, diet, mobility baseline, discharge barriers, and pending consults. For outpatient encounters capture visit goal, chronic disease cont"


def _gateway_url() -> str:
    return os.environ.get("AEP_GATEWAY_URL") or os.environ.get("LITELLM_URL") or "http://localhost:4000"


def _gateway_key() -> str:
    return os.environ.get("LITELLM_MASTER_KEY") or os.environ.get("OPENAI_API_KEY") or "sk-patient-care"


def _jsonish(text: str) -> dict[str, Any]:
    body = (text or "").strip()
    if body.startswith("```"):
        lines = body.splitlines()[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        body = "\n".join(lines).strip()
    try:
        return json.loads(body)
    except Exception:
        return {"raw": body}


class AepLiteLlm(LiteLlm):
    """LiteLlm subclass kept thin; ae.adk.instrument_model injects dynamic task metadata."""


def _model(name: str) -> AepLiteLlm:
    return ae.adk.instrument_model(AepLiteLlm(model=f"openai/{name}", api_base=_gateway_url(), api_key=_gateway_key()))


def build_agents() -> dict[str, LlmAgent]:
    return {
        "patient-intake-agent": LlmAgent(name="patient_intake_agent", model=_model(FLASH_MODEL), instruction=INTAKE_PROTOCOL),
        "discharge-summary-agent": LlmAgent(name="discharge_summary_agent", model=_model(FRONTIER_MODEL), instruction="Write discharge summaries with diagnoses, hospital course, medicines, follow-up, and return precautions. Return JSON."),
        "med-reconciliation-agent": LlmAgent(name="med_reconciliation_agent", model=_model(FRONTIER_MODEL), instruction="Reconcile admission and discharge medicines, identify safety concerns, renal-dose issues, duplicates, and monitoring needs. Return JSON."),
        "lab-result-agent": LlmAgent(name="lab_result_agent", model=_model(FRONTIER_MODEL), instruction="Interpret lab panels for care-team review. Address abnormality, urgency, trend, medicine implications, and follow-up. Return JSON."),
    }


async def _run_adk(agent: LlmAgent, payload: str) -> str:
    service = InMemorySessionService()
    session_id = str(uuid.uuid4())
    await service.create_session(app_name=APP_NAME, user_id=USER_ID, session_id=session_id)
    runner = Runner(agent=agent, app_name=APP_NAME, session_service=service)
    message = types.Content(role="user", parts=[types.Part(text=payload)])
    final_text = ""
    async for event in runner.run_async(user_id=USER_ID, session_id=session_id, new_message=message):
        if event.is_final_response() and event.content and event.content.parts:
            final_text = " ".join(part.text for part in event.content.parts if part.text).strip()
    return final_text


class PatientCareOrchestrator:
    def __init__(self) -> None:
        self.agents = build_agents()
        self.client = ae.instrument(AsyncOpenAI(http_client=_HTTP_CLIENT))

    async def patient_intake(self, scenario: dict[str, Any]) -> dict[str, Any]:
        async with ae.task(feature="patient-intake", usecase="structured-clinical-intake", agent="clinical-coordinator", user_segment=scenario["user_segment"]) as task:
            text = await _run_adk(self.agents["patient-intake-agent"], json.dumps(scenario, indent=2))
            task.set_outcome("success", 0.94)
            return {"task_id": task.task_id, "content": _jsonish(text)}

    async def discharge_summary(self, scenario: dict[str, Any]) -> dict[str, Any]:
        async with ae.task(feature="discharge-summary", usecase="discharge-summary-generation", agent="documentation-specialist", user_segment=scenario["user_segment"]) as task:
            text = await _run_adk(self.agents["discharge-summary-agent"], json.dumps(scenario, indent=2))
            task.set_outcome("success", 0.98)
            return {"task_id": task.task_id, "content": _jsonish(text)}

    async def med_reconciliation(self, scenario: dict[str, Any]) -> dict[str, Any]:
        async with ae.task(feature="med-reconciliation", usecase="medication-safety-review", agent="pharmacy-consultant", user_segment=scenario["user_segment"]) as task:
            text = await _run_adk(self.agents["med-reconciliation-agent"], json.dumps({"mrn": scenario["mrn"], "medications": scenario["med_lists"]}, indent=2))
            task.set_outcome("success", 0.97)
            return {"task_id": task.task_id, "content": _jsonish(text)}

    async def symptom_faq(self, scenario: dict[str, Any]) -> list[str]:
        answers: list[str] = []
        for question in scenario["faq_questions"]:
            async with ae.task(feature="symptom-faq", usecase="repeated-symptom-guidance", agent="clinical-navigator", user_segment=scenario["user_segment"]) as task:
                response = await self.client.chat.completions.create(model=AUTO_MODEL, messages=[{"role": "system", "content": "Answer symptom questions briefly and advise contacting the care team for personal guidance."}, {"role": "user", "content": question}])
                task.set_outcome("success", 0.91)
                answers.append(response.choices[0].message.content or "")
        return answers

    async def coding_backlog(self, scenario: dict[str, Any]) -> str:
        async with ae.task(feature="coding-backlog", usecase="nightly-batch-icd10-coding", agent="medical-coder", user_segment=scenario["user_segment"]) as task:
            task.tag(latency_tier="batch", priority="low")
            response = await self.client.chat.completions.create(model=MID_MODEL, messages=[{"role": "system", "content": "Assign provisional ICD-10 coding work queue categories for later coder review."}, {"role": "user", "content": json.dumps(scenario)}])
            task.set_outcome("success", 0.89)
            return response.choices[0].message.content or ""

    async def referral_letter(self, scenario: dict[str, Any]) -> str:
        async with ae.task(feature="referral-letter", usecase="async-specialist-referral-letter", agent="referral-coordinator") as task:
            task.tag(latency_tier="batch", priority="low")
            response = await self.client.chat.completions.create(model=MID_MODEL, messages=[{"role": "system", "content": "Draft a specialist referral letter from fictional encounter details."}, {"role": "user", "content": scenario["referral_context"]}])
            task.set_outcome("success", 0.9)
            return response.choices[0].message.content or ""

    async def lab_result_loop(self, scenario: dict[str, Any]) -> dict[str, Any]:
        """Interpret a lab panel with a real failure→re-attempt retry loop.

        One ae.task encloses every attempt. A local completeness gate (plain
        Python, no LLM judge) deterministically rejects the first N drafts
        per segment. task.report_failure() is called BEFORE each re-attempt,
        so the very next ADK run (`_run_adk`, whose model is wrapped by
        ae.adk.instrument_model -> the shared `_prepare` seam) consumes the
        pending failure and increments ae.retries. Segment failures
        outpatient=2, inpatient=3, urgent-care=4 keep total LLM calls at
        3/4/5 and give the p99/p50 tail that surfaces as runaway_risk.
        """
        forced_failures = {"outpatient": 2, "inpatient": 3, "urgent-care": 4}[scenario["user_segment"]]
        async with ae.task(feature="lab-result", usecase="lab-panel-self-critique", agent="diagnostic-reviewer", user_segment=scenario["user_segment"]) as task:
            payload = json.dumps({"lab_panel": scenario["lab_panel"], "presentation": scenario["presentation"]}, indent=2)
            text = ""
            for attempt in range(forced_failures + 1):
                if attempt > 0:
                    # Completeness gate rejected the previous draft -- the
                    # upcoming ADK run is the corrective re-attempt.
                    task.report_failure()
                text = await _run_adk(self.agents["lab-result-agent"], payload)
                if attempt < forced_failures:
                    logger.info("lab-result draft rejected for %s (attempt %d/%d)", scenario["user_segment"], attempt + 1, forced_failures + 1)
            task.set_outcome("success", 0.92)
            return {"task_id": task.task_id, "iterations": task.iterations, "retries": task.retries, "content": _jsonish(text)}

    async def run_encounter(self, scenario: dict[str, Any]) -> dict[str, Any]:
        return {
            "mrn": scenario["mrn"],
            "intake": await self.patient_intake(scenario),
            "discharge": await self.discharge_summary(scenario),
            "med_reconciliation": await self.med_reconciliation(scenario),
            "faq": await self.symptom_faq(scenario),
            "coding_backlog": await self.coding_backlog(scenario),
            "referral_letter": await self.referral_letter(scenario),
            "lab_result": await self.lab_result_loop(scenario),
            "chart_audit": await _untagged_chart_audit(scenario["mrn"]),
            "formulary_check": await _untagged_formulary_check(scenario["mrn"]),
        }


async def _untagged_chart_audit(mrn: str) -> str:
    """Legacy chart audit call. An OPA 403 is expected governance enforcement, not a workload failure."""
    cfg = ae._config.get_config()
    project_key = cfg.project if cfg else "patient-care"
    raw_client = AsyncOpenAI(http_client=_HTTP_CLIENT)
    try:
        response = await raw_client.chat.completions.create(model=FRONTIER_MODEL, messages=[{"role": "system", "content": "Review chart-access events and write a concise audit note."}, {"role": "user", "content": f"MRN: {mrn}"}], extra_body={"metadata": {"tags": [f"ae.project:{project_key}"]}})
    except PermissionDeniedError as exc:
        logger.warning(
            "untagged chart audit blocked by AEP policy (expected when OPA is up: "
            "missing ae.team/ae.feature): %s", exc,
        )
        return ""
    return response.choices[0].message.content or ""


async def _untagged_formulary_check(mrn: str) -> str:
    """Legacy formulary check. An OPA 403 is expected governance enforcement, not a workload failure."""
    cfg = ae._config.get_config()
    project_key = cfg.project if cfg else "patient-care"
    raw_client = AsyncOpenAI(http_client=_HTTP_CLIENT)
    try:
        response = await raw_client.chat.completions.create(model=FRONTIER_MODEL, messages=[{"role": "system", "content": "Check formulary review status and produce a short operations note."}, {"role": "user", "content": f"MRN: {mrn}"}], extra_body={"metadata": {"tags": [f"ae.project:{project_key}"]}})
    except PermissionDeniedError as exc:
        logger.warning(
            "untagged formulary check blocked by AEP policy (expected when OPA is up: "
            "missing ae.team/ae.feature): %s", exc,
        )
        return ""
    return response.choices[0].message.content or ""
