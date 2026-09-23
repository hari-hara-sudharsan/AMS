"""Manufacturing operations agent using LangGraph and AEP."""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Literal, TypedDict

import ae
import ae._config
import httpx
from ae._baggage import build_metadata
from ae._context import _CURRENT_TASK
from ae._tool import _on_attempt
from langchain_openai import ChatOpenAI
from langgraph.graph import END, StateGraph
from openai import AsyncOpenAI, PermissionDeniedError

logger = logging.getLogger(__name__)

FLASH_MODEL = "tier-low"
FRONTIER_MODEL = "tier-high"
MID_MODEL = "tier-mid"
# tier-auto: gateway quality router classifies each prompt and picks the tier
AUTO_MODEL = "tier-auto"
_HTTP_CLIENT = httpx.AsyncClient(verify=False)

MAINTENANCE_SOP_GUIDELINES = 'TPM METHODOLOGY: autonomous maintenance starts with operator cleaning, inspection, lubrication, and tightening. Planned maintenance uses condition data, time intervals, and failure history. Focused improvement teams remove chronic losses, validate countermeasures, and document standard work. Early equipment management feeds maintainability learnings into capital projects. Training matrices must show qualified personnel for CNC, hydraulic, conveyor, robotics, and electrical work.\nPM SCHEDULES: CNC spindles require daily warmup observation, weekly drawbar force checks, monthly vibration trend review, quarterly coolant concentration review, and annual ball-screw backlash validation. Hydraulic presses require daily leak inspections, weekly filter differential pressure review, monthly pressure transducer calibration checks, quarterly oil analysis, and annual hose replacement planning. Conveyors require daily belt tracking checks, weekly pulley and idler inspection, monthly motor current trend review, quarterly gearbox oil review, and annual guarding audit. Robotics cells require daily teach pendant status checks, weekly cable dress inspection, monthly EOAT wear review, quarterly safety scanner validation, and annual mastering verification.\nLOTO: identify all energy sources, notify affected employees, shut down equipment, isolate electrical, pneumatic, hydraulic, thermal, gravity, and stored-energy sources, apply locks and tags, release stored energy, verify zero energy, perform work, inspect area, remove tools, restore guards, notify personnel, remove locks only by authorized employees, then restart under controlled conditions. Group LOTO requires a primary authorized employee and lock box sign-in.\nSPARES: classify parts as A critical line-stop, B controlled lead time, C consumable. Maintain min-max levels using consumption, supplier lead time, failure consequence, and shelf-life. Kitting should reserve bearings, belts, sensors, hydraulic seals, filters, lubricants, and safety-rated switches to the work order before technicians arrive. Expedite only when risk exceeds production plan tolerance.\nVIBRATION: ISO 10816-style bands separate good, satisfactory, unsatisfactory, and unacceptable severity by machine class. Track velocity RMS, acceleration envelope, bearing defect frequencies, imbalance at 1X, misalignment at 2X, looseness harmonics, and sidebands. Alarm when a trend changes by more than 25 percent week over week or crosses the line-specific control limit.\nLUBRICATION: verify lubricant identity, viscosity, compatibility, cleanliness, and application amount. Use color-coded transfer containers, sealed storage, filtration for bulk oil, grease quantity calculation by bearing dimensions, purge observation, and contamination controls. Never mix incompatible greases. Record lube route completion and abnormal findings.\nMTBF MTTR: MTBF equals operating time divided by failure count; MTTR equals repair time divided by repair count. Exclude planned downtime from failure calculations unless the PM was forced by degraded condition. Segment by asset class, failure mode, and line. Use rolling 90-day and 12-month windows.\nPRIORITY MATRIX: P1 immediate safety or environmental risk, P2 active line stop or quality escape, P3 degraded asset that threatens schedule, P4 planned reliability improvement, P5 administrative cleanup. Consider safety severity, production loss per hour, customer impact, defect containment, spare availability, technician skill, and permit requirements.\nOSHA REFERENCES: follow machine guarding, electrical safety, hazard communication, confined-space, powered industrial truck, walking-working surface, PPE, and control of hazardous energy obligations. Require permits for hot work and confined spaces. Stop work if guarding is bypassed, interlocks are defeated, or verification cannot prove zero energy.\nOUTPUT JSON SCHEMA: include work_order_id, asset_id, priority, safety_controls, suspected_failure_modes, diagnostic_steps, repair_plan, spare_parts, estimated_downtime_minutes, quality_hold_required, restart_checks, follow_up_metrics, confidence, and escalation_required. Return valid JSON only.\nTPM METHODOLOGY: autonomous maintenance starts with operator cleaning, inspection, lubrication, and tightening. Planned maintenance uses condition data, time intervals, and failure history. Focused improvement teams remove chronic losses, validate countermeasures, and document standard work. Early equipment management feeds maintainability learnings into capital projects. Training matrices must show qualified personnel for CNC, hydraulic, conveyor, robotics, and electrical work.\nPM SCHEDULES: CNC spindles require daily warmup observation, weekly drawbar force checks, monthly vibration trend review, quarterly coolant concentration review, and annual ball-screw backlash validation. Hydraulic presses require daily leak inspections, weekly filter differential pressure review, monthly pressure transducer calibration checks, quarterly oil analysis, and annual hose replacement planning. Conveyors require daily belt tracking checks, weekly pulley and idler inspection, monthly motor current trend review, quarterly gearbox oil review, and annual guarding audit. Robotics cells require daily teach pendant status checks, weekly cable dress inspection, monthly EOAT wear review, quarterly safety scanner validation, and annual mastering verification.\nLOTO: identify all energy sources, notify affected employees, shut down equipment, isolate electrical, pneumatic, hydraulic, thermal, gravity, and stored-energy sources, apply locks and tags, release stored energy, verify zero energy, perform work, inspect area, remove tools, restore guards, notify personnel, remove locks only by authorized employees, then restart under controlled conditions. Group LOTO requires a primary authorized employee and lock box sign-in.\nSPARES: classify parts as A critical line-stop, B controlled lead time, C consumable. Maintain min-max levels using consumption, supplier lead time, failure consequence, and shelf-life. Kitting should reserve bearings, belts, sensors, hydraulic seals, filters, lubricants, and safety-rated switches to the work order before technicians arrive. Expedite only when risk exceeds production plan tolerance.\nVIBRATION: ISO 10816-style bands separate good, satisfactory, unsatisfactory, and unacceptable severity by machine class. Track velocity RMS, acceleration envelope, bearing defect frequencies, imbalance at 1X, misalignment at 2X, looseness harmonics, and sidebands. Alarm when a trend changes by more than 25 percent week over week or crosses the line-specific control limit.\nLUBRICATION: verify lubricant identity, viscosity, compatibility, cleanliness, and application amount. Use color-coded transfer containers, sealed storage, filtration for bulk oil, grease quantity calculation by bearing dimensions, purge observation, and contamination controls. Never mix incompatible greases. Record lube route completion and abnormal findings.\nMTBF MTTR: MTBF equals operating time divided by failure count; MTTR equals repair time divided by repair count. Exclude planned downtime from failure calculations unless the PM was forced by degraded condition. Segment by asset class, failure mode, and line. Use rolling 90-day and 12-month windows.\nPRIORITY MATRIX: P1 immediate safety or environmental risk, P2 active line stop or quality escape, P3 degraded asset that threatens schedule, P4 planned reliability improvement, P5 administrative cleanup. Consider safety severity, production loss per hour, customer impact, defect containment, spare availability, technician skill, and permit requirements.\nOSHA REFERENCES: follow machine guarding, electrical safety, hazard communication, confined-space, powered industrial truck, walking-working surface, PPE, and control of hazardous energy obligations. Require permits for hot work and confined spaces. Stop work if guarding is bypassed, interlocks are defeated, or verification cannot prove zero energy.\nOUTPUT JSON SCHEMA: include work_order_id, asset_id, priority, safety_controls, suspected_failure_modes, diagnostic_steps, repair_plan, spare_parts, estimated_downtime_minutes, quality_hold_required, restart_checks, follow_up_metrics, confidence, and escalation_required. Return valid JSON only.\nTPM METHODOLOGY: autonomous maintenance starts with operator cleaning, inspection, lubrication, and tightening. Planned maintenance uses condition data, time intervals, and failure history. Focused improvement teams remove chronic losses, validate countermeasures, and document standard work. Early equipment management feeds maintainability learnings into capital projects. Training matrices must show qualified personnel for CNC, hydraulic, conveyor, robotics, and electrical work.\nPM SCHEDULES: CNC spindles require daily warmup observation, weekly drawbar force checks, monthly vibration trend review, quarterly coolant concentration review, and annual ball-screw backlash validation. Hydraulic presses require daily leak inspections, weekly filter differential pressure review, monthly pressure transducer calibration checks, quarterly oil analysis, and annual hose replacement planning. Conveyors require daily belt tracking checks, weekly pulley and idler inspection, monthly motor current trend review, quarterly gearbox oil review, and annual guarding audit. Robotics cells require daily teach pendant status checks, weekly cable dress inspection, monthly EOAT wear review, quarterly safety scanner validation, and annual mastering verification.\nLOTO: identify all energy sources, notify affected employees, shut down equipment, isolate electrical, pneumatic, hydraulic, thermal, gravity, and stored-energy sources, apply locks and tags, release stored energy, verify zero energy, perform work, inspect area, remove tools, restore guards, notify personnel, remove locks only by authorized employees, then restart under controlled conditions. Group LOTO requires a primary authorized employee and lock box sign-in.\nSPARES: classify parts as A critical line-stop, B controlled lead time, C consumable. Maintain min-max levels using consumption, supplier lead time, failure consequence, and shelf-life. Kitting should reserve bearings, belts, sensors, hydraulic seals, filters, lubricants, and safety-rated switches to the work order before technicians arrive. Expedite only when risk exceeds production plan tolerance.\nVIBRATION: ISO 10816-style bands separate good, satisfactory, unsatisfactory, and unacceptable severity by machine class. Track velocity RMS, acceleration envelope, bearing defect frequencies, imbalance at 1X, misalignment at 2X, looseness harmonics, and sidebands. Alarm when a trend changes by more than 25 percent week over week or crosses the line-specific control limit.\nLUBRICATION: verify lubricant identity, viscosity, compatibility, cleanliness, and application amount. Use color-coded transfer containers, sealed storage, filtration for bulk oil, grease quantity calculation by bearing dimensions, purge observation, and contamination controls. Never mix incompatible greases. Record lube route completion and abnormal findings.\nMTBF MTTR: MTBF equals operating time divided by failure count; MTTR equals repair time divided by repair count. Exclude planned downtime from failure calculations unless the PM was forced by degraded condition. Segment by asset class, failure mode, and line. Use rolling 90-day and 12-month windows.\nPRIORITY MATRIX: P1 immediate safety or environmental risk, P2 active line stop or quality escape, P3 degraded asset that threatens schedule, P4 planned reliability improvement, P5 administrative cleanup. Consider safety severity, production loss per hour, customer impact, defect containment, spare availability, technician skill, and permit requirements.\nOSHA REFERENCES: follow machine guarding, electrical safety, hazard communication, confined-space, powered industrial truck, walking-working surface, PPE, and control of hazardous energy obligations. Require permits for hot work and confined spaces. Stop work if guarding is bypassed, interlocks are defeated, or verification cannot prove zero energy.\nOUTPUT JSON SCHEMA: include work_order_id, asset_id, priority, safety_controls, suspected_failure_modes, diagnostic_steps, repair_plan, spare_parts, estimated_downtime_minutes, quality_hold_required, restart_checks, follow_up_metrics, confidence, and escalation_required. Return valid JSON only.\nTPM METHODOLOGY: autonomous maintenance starts with operator cleaning, inspection, lubrication, and tightening. Planned maintenance uses condition data, time intervals, and failure history. Focused improvement teams remove chronic losses, validate countermeasures, and document standard work. Early equipment management feeds maintainability learnings into capital projects. Training matrices must show qualified personnel for CNC, hydraulic, conveyor, robotics, and electrical work.\nPM SCHEDULES: CNC spindles require daily warmup observation, weekly drawbar force checks, monthly vibration trend review, quarterly coolant concentration review, and annual ball-screw backlash validation. Hydraulic presses require daily leak inspections, weekly filter differential pressure review, monthly pressure transducer calibration checks, quarterly oil analysis, and annual hose replacement planning. Conveyors require daily belt tracking checks, weekly pulley and idler inspection, monthly motor current trend review, quarterly gearbox oil review, and annual guarding audit. Robotics cells require daily teach pendant status checks, weekly cable dress inspection, monthly EOAT wear review, quarterly safety scanner validation, and annual mastering verification.\nLOTO: identify all energy sources, notify affected employees, shut down equipment, isolate electrical, pneumatic, hydraulic, thermal, gravity, and stored-energy sources, apply locks and tags, release stored energy, verify zero energy, perform work, inspect area, remove tools, restore guards, notify personnel, remove locks only by authorized employees, then restart under controlled conditions. Group LOTO requires a primary authorized employee and lock box sign-in.\nSPARES: classify parts as A critical line-stop, B controlled lead time, C consumable. Maintain min-max levels using consumption, supplier lead time, failure consequence, and shelf-life. Kitting should reserve bearings, belts, sensors, hydraulic seals, filters, lubricants, and safety-rated switches to the work order before technicians arrive. Expedite only when risk exceeds production plan tolerance.\nVIBRATION: ISO 10816-style bands separate good, satisfactory, unsatisfactory, and unacceptable severity by machine class. Track velocity RMS, acceleration envelope, bearing defect frequencies, imbalance at 1X, misalignment at 2X, looseness harmonics, and sidebands. Alarm when a trend changes by more than 25 percent week over week or crosses the line-specific control limit.\nLUBRICATION: verify lubricant identity, viscosity, compatibility, cleanliness, and application amount. Use color-coded transfer containers, sealed storage, filtration for bulk oil, grease quantity calculation by bearing dimensions, purge observation, and contamination controls. Never mix incompatible greases. Record lube route completion and abnormal findings.\nMTBF MTTR: MTBF equals operating time divided by failure count; MTTR equals repair time divided by repair count. Exclude planned downtime from failure calculations unless the PM was forced by degraded condition. Segment by asset class, failure mode, and line. Use rolling 90-day and 12-month windows.\nPRIORITY MATRIX: P1 immediate safety or environmental risk, P2 active line stop or quality escape, P3 degraded asset that threatens schedule, P4 planned reliability improvement, P5 administrative cleanup. Consider safety severity, production loss per hour, customer impact, defect containment, spare availability, technic'


def _meta() -> dict[str, Any]:
    """6-tag LiteLLM metadata from the active ae.task() context."""
    ctx, cfg = _CURRENT_TASK.get(), ae._config.get_config()
    if ctx is None or cfg is None:
        return {}
    # Mirror ae.instrument's _prepare: these raw LangChain calls bypass the
    # instrumented client, so consume a pending failure here — this call is the
    # re-attempt after a task.report_failure(), and must carry the incremented
    # ae.retries stamp (Economics reads MAX per task).
    _on_attempt(ctx)
    return build_metadata(ctx, {
        "project": cfg.project,
        "environment": cfg.env,
        "team": cfg.default_tags.get("team", "default"),
    })


def _messages(system: str, user: str) -> list[tuple[str, str]]:
    return [("system", system), ("human", user)]


def _jsonish(content: Any) -> dict[str, Any]:
    text = str(content or "{}").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else {"items": parsed}
    except json.JSONDecodeError:
        return {"raw": text}


class OpsState(TypedDict, total=False):
    work_order_id: str
    line_id: str
    asset_id: str
    user_segment: Literal["assembly", "machining", "packaging"]
    incident_description: str
    downtime_minutes: int
    defect_samples: list[str]
    shift_notes: str
    intake: dict[str, Any]
    quality: dict[str, Any]
    downtime: dict[str, Any]
    schedule: dict[str, Any]
    maintenance: dict[str, Any]
    report: dict[str, Any]


class ManufacturingOpsAgent:
    def __init__(self) -> None:
        self.flash = ChatOpenAI(model=FLASH_MODEL, base_url=os.environ["OPENAI_BASE_URL"], api_key=os.environ["OPENAI_API_KEY"], temperature=0)
        self.frontier = ChatOpenAI(model=FRONTIER_MODEL, base_url=os.environ["OPENAI_BASE_URL"], api_key=os.environ["OPENAI_API_KEY"], temperature=0)
        self.mid = ChatOpenAI(model=MID_MODEL, base_url=os.environ["OPENAI_BASE_URL"], api_key=os.environ["OPENAI_API_KEY"], temperature=0)
        self.auto = ChatOpenAI(model=AUTO_MODEL, base_url=os.environ["OPENAI_BASE_URL"], api_key=os.environ["OPENAI_API_KEY"], temperature=0)
        self.graph = self._build_graph()

    def _build_graph(self):
        graph = StateGraph(OpsState)
        graph.add_node("intake", self.intake)
        graph.add_node("quality_inspection", self.quality_inspection)
        graph.add_node("downtime_analysis", self.downtime_analysis)
        graph.add_node("production_scheduler", self.production_scheduler)
        graph.add_node("maintenance_plan", self.maintenance_plan)
        graph.add_node("shift_report", self.shift_report)
        graph.set_entry_point("intake")
        graph.add_edge("intake", "quality_inspection")
        graph.add_edge("quality_inspection", "downtime_analysis")
        graph.add_edge("downtime_analysis", "production_scheduler")
        graph.add_edge("production_scheduler", "maintenance_plan")
        graph.add_edge("maintenance_plan", "shift_report")
        graph.add_edge("shift_report", END)
        return graph.compile()

    async def run(self, scenario: dict[str, Any]) -> dict[str, Any]:
        return await self.graph.ainvoke(scenario)

    async def intake(self, state: OpsState) -> dict[str, Any]:
        async with ae.task(feature="work-order-intake", usecase="structured-incident-routing", agent="maintenance-dispatcher", user_segment=state["user_segment"]) as task:
            resp = await self.flash.ainvoke(_messages("Convert the plant incident into compact JSON with severity, asset context, and next action.", state["incident_description"]), extra_body={"metadata": _meta()})
            task.set_outcome("success", 0.94)
            return {"intake": _jsonish(resp.content)}

    async def quality_inspection(self, state: OpsState) -> dict[str, Any]:
        """Classify defects with a real failure→re-attempt retry loop.

        One ae.task encloses every attempt. A local QA gate (plain Python, no
        LLM judge) deterministically rejects the first N passes per segment.
        task.report_failure() is called BEFORE each re-attempt, so the very
        next LangChain call -- which reports its own metadata via _meta(),
        and _meta() calls _on_attempt(ctx) since these raw LangChain calls
        bypass ae.instrument() -- consumes the pending failure and increments
        ae.retries. With segment failures assembly=1, machining=2,
        packaging=3 the total LLM calls stay 2/3/4 and Economics
        (MAX(ae.retries) per task) surfaces the long tail as runaway_risk in
        the retry-sessions view.
        """
        forced_failures = {"assembly": 1, "machining": 2, "packaging": 3}[state["user_segment"]]
        async with ae.task(feature="quality-inspection", usecase="defect-classification-loop", agent="qa-controller", user_segment=state["user_segment"]) as task:
            result: dict[str, Any] = {"defect_samples": state["defect_samples"]}
            for attempt in range(forced_failures + 1):
                if attempt > 0:
                    # QA gate rejected the previous pass -- the upcoming
                    # ainvoke() call is the corrective re-attempt.
                    task.report_failure()
                prompt = f"Inspection pass for {state['asset_id']}. Classify defects, critique against checklist, revise containment. Prior result: {json.dumps(result)}"
                resp = await self.frontier.ainvoke(_messages("You are a manufacturing quality engineer. Return JSON only.", prompt), extra_body={"metadata": _meta()})
                result = _jsonish(resp.content)
                if attempt < forced_failures:
                    logger.debug("quality-inspection pass %d/%d rejected [%s]", attempt + 1, forced_failures + 1, state["user_segment"])
            task.set_outcome("success", 0.91)
            return {"quality": result}

    async def downtime_analysis(self, state: OpsState) -> dict[str, Any]:
        async with ae.task(feature="downtime-analysis", usecase="line-root-cause-analysis", agent="reliability-engineer", user_segment=state["user_segment"]) as task:
            resp = await self.frontier.ainvoke(_messages("Find the most likely root cause and confidence. Return JSON.", json.dumps(dict(state), default=str)), extra_body={"metadata": _meta()})
            task.set_outcome("success", 0.97)
            return {"downtime": _jsonish(resp.content)}

    async def production_scheduler(self, state: OpsState) -> dict[str, Any]:
        async with ae.task(feature="production-scheduling", usecase="frontier-recovery-sequencing", agent="schedule-optimizer", user_segment=state["user_segment"]) as task:
            resp = await self.frontier.ainvoke(_messages("Sequence recovery actions for a constrained production line. Return JSON.", json.dumps(dict(state), default=str)), extra_body={"metadata": _meta()})
            task.set_outcome("success", 0.96)
            return {"schedule": _jsonish(resp.content)}

    async def maintenance_plan(self, state: OpsState) -> dict[str, Any]:
        async with ae.task(feature="maintenance-planning", usecase="sop-backed-repair-plan", agent="maintenance-engineer", user_segment=state["user_segment"]) as task:
            resp = await self.flash.ainvoke(_messages(MAINTENANCE_SOP_GUIDELINES, json.dumps(dict(state), default=str)), extra_body={"metadata": _meta()})
            task.set_outcome("success", 0.92)
            return {"maintenance": _jsonish(resp.content)}

    async def shift_report(self, state: OpsState) -> dict[str, Any]:
        async with ae.task(feature="shift-reporting", usecase="batch-shift-summary", agent="operations-analyst", user_segment=state["user_segment"]) as task:
            task.tag(latency_tier="batch", priority="low")
            resp = await self.mid.ainvoke(_messages("Summarize the shift handoff for supervisors. Return JSON.", state["shift_notes"]), extra_body={"metadata": _meta()})
            task.set_outcome("success", 0.9)
            return {"report": _jsonish(resp.content)}

    async def safety_faq(self, questions: list[str], user_segment: str) -> list[str]:
        answers: list[str] = []
        for question in questions:
            async with ae.task(feature="safety-faq", usecase="repeated-safety-guidance", agent="safety-advisor", user_segment=user_segment) as task:
                resp = await self.auto.ainvoke(_messages("Answer plant safety questions in two concise paragraphs.", question), extra_body={"metadata": _meta()})
                task.set_outcome("success", 0.93)
                answers.append(str(resp.content))
        return answers

    async def compliance_log(self, scenario: dict[str, Any]) -> dict[str, Any]:
        async with ae.task(feature="compliance-logging", usecase="batch-compliance-summary", agent="compliance-auditor") as task:
            task.tag(latency_tier="batch", priority="low")
            resp = await self.mid.ainvoke(_messages("Summarize OSHA and quality compliance evidence. Return JSON.", json.dumps(scenario, default=str)), extra_body={"metadata": _meta()})
            task.set_outcome("success", 0.88)
            return _jsonish(resp.content)


async def _untagged_sensor_logger(work_order_id: str, project_key: str = "plant-operations") -> str:
    """Legacy sensor logger. An OPA 403 is expected governance enforcement, not a workload failure."""
    client = AsyncOpenAI(http_client=_HTTP_CLIENT, base_url=os.environ["OPENAI_BASE_URL"], api_key=os.environ["OPENAI_API_KEY"])
    try:
        resp = await client.chat.completions.create(model=FRONTIER_MODEL, messages=[{"role": "system", "content": "Summarize raw sensor anomalies."}, {"role": "user", "content": f"Work order {work_order_id} vibration, current, and temperature anomalies."}], extra_body={"metadata": {"tags": [f"ae.project:{project_key}"]}})
    except PermissionDeniedError as exc:
        logger.warning(
            "untagged sensor logger blocked by AEP policy (expected when OPA is up: "
            "missing ae.team/ae.feature): %s", exc,
        )
        return ""
    return resp.choices[0].message.content or ""


async def _untagged_energy_audit(work_order_id: str, project_key: str = "plant-operations") -> str:
    """Legacy energy audit. An OPA 403 is expected governance enforcement, not a workload failure."""
    client = AsyncOpenAI(http_client=_HTTP_CLIENT, base_url=os.environ["OPENAI_BASE_URL"], api_key=os.environ["OPENAI_API_KEY"])
    try:
        resp = await client.chat.completions.create(model=FRONTIER_MODEL, messages=[{"role": "system", "content": "Review compressed air and motor-load anomalies."}, {"role": "user", "content": f"Work order {work_order_id} energy audit notes for idle motors and air leaks."}], extra_body={"metadata": {"tags": [f"ae.project:{project_key}"]}})
    except PermissionDeniedError as exc:
        logger.warning(
            "untagged energy audit blocked by AEP policy (expected when OPA is up: "
            "missing ae.team/ae.feature): %s", exc,
        )
        return ""
    return resp.choices[0].message.content or ""
