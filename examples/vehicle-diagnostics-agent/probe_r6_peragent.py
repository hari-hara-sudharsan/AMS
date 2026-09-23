"""R6 probe — does each ADK sub-agent get its OWN task identity at the seam?

Option A validation. Uses the REAL wired agents from ``build_agents()`` (root +
two AgentTool sub-agents, each carrying its own ``ae.adk.agent_task(...)``
callbacks) and the REAL instrumented ``acompletion`` seam. We replace only the
network transport with an echo that records the metadata ``_prepare`` injected
plus the agent identity ``_CURRENT_TASK`` held at call time.

Rather than depend on a live LLM emitting the right tool-calls to route the
tree, we drive the agents' callbacks in the EXACT order ADK invokes them
(confirmed from ADK source: before_model_callback fires inline, same context,
immediately before generate_content_async; after_agent_callback on agent exit):

    root.before  -> seam   (root's 1st call)
    diag.before  -> seam   (delegated sub-agent #1)
    diag.after
    urg.before   -> seam   (delegated sub-agent #2)
    urg.after
    root.before  -> seam   (root synthesises; must RE-STAMP to root identity)
    root.after

Asserts each seam saw THAT agent's feature/usecase/agent tags, each agent has a
distinct task_id (=> its own Langfuse trace), the root's task_id is STABLE across
its two calls (iterations accrue 1 -> 2), and no ContextVar errors occur.

No network. Exits 0 on PASS, 1 on FAIL.

Run:
  cd examples/vehicle-diagnostics-agent
  uv run --active python probe_r6_peragent.py
"""
from __future__ import annotations

import asyncio
import types as _types

import ae
import ae.adk
import ae._baggage as _baggage
from ae._context import _CURRENT_TASK

from google.adk.models.lite_llm import LiteLlm

RECORDED: list[dict] = []


def _fake_response() -> object:
    # Only needs to satisfy _account(ctx, response): reads ._hidden_params.
    return _types.SimpleNamespace(_hidden_params={"response_cost": 0.0001})


async def _echo_acompletion(self, *args, **kwargs):
    ctx = _CURRENT_TASK.get()
    meta = (kwargs.get("extra_body") or {}).get("metadata")
    RECORDED.append(
        {
            "agent_name": ctx.agent_name if ctx else None,
            "task_id": ctx.task_id if ctx else None,
            "iterations": ctx.iterations if ctx else None,
            "meta": meta,
        }
    )
    return _fake_response()


def _tags(meta: dict | None) -> set[str]:
    return set((meta or {}).get("tags", []))


async def main() -> int:
    # Keep the probe hermetic: no control-plane upserts, no prompt-capture POSTs.
    ae.adk.register_agent = lambda *a, **k: None  # type: ignore[assignment]
    _baggage.capture_system_prompt = lambda *a, **k: None  # type: ignore[assignment]

    ae.init(project="vehicle-diagnostics-peragent", env="demo", api_key="sk-aep-probe")

    # Patch the LiteLLM client CLASS transport to our echo BEFORE build_agents(),
    # so the wiring's instrument_model() captures the echo as its `original`.
    client_cls = type(LiteLlm(model="openai/gpt-4o-mini").llm_client)
    client_cls.acompletion = _echo_acompletion  # type: ignore[assignment]

    from agent import build_agents

    root = build_agents()
    subs = {t.agent.name: t.agent for t in root.tools if hasattr(t, "agent")}
    diag = subs["diagnostic_agent"]
    urg = subs["urgency_assessor"]

    seam = root.model.llm_client.acompletion  # instrument_model wrapper (shared)
    cc = _types.SimpleNamespace(invocation_id="inv-r6")

    def sys(role_prompt: str, user: str) -> list[dict]:
        return [
            {"role": "system", "content": role_prompt},
            {"role": "user", "content": user},
        ]

    # ---- drive the tree in ADK's confirmed callback order -----------------
    root.before_model_callback(callback_context=cc, llm_request=None)
    await seam(model="openai/tier-auto", messages=sys("advisor", "brakes grinding"), tools=None)

    diag.before_model_callback(callback_context=cc, llm_request=None)
    await seam(model="openai/tier-auto", messages=sys("diagnostic", "brakes grinding"), tools=None)
    diag.after_agent_callback(callback_context=cc)

    urg.before_model_callback(callback_context=cc, llm_request=None)
    await seam(model="openai/tier-auto", messages=sys("urgency", "brakes/abs high"), tools=None)
    urg.after_agent_callback(callback_context=cc)

    root.before_model_callback(callback_context=cc, llm_request=None)
    await seam(model="openai/tier-auto", messages=sys("advisor synth", "final"), tools=None)
    root.after_agent_callback(callback_context=cc)

    # ---- assertions -------------------------------------------------------
    ok = True

    def check(name: str, cond: bool) -> None:
        nonlocal ok
        print(f"  [{'PASS' if cond else 'FAIL'}] {name}")
        ok = ok and bool(cond)

    print("=" * 68)
    print("R6 — per-sub-agent task identity through the real wired agents")
    print("=" * 68)

    check("four seam calls recorded", len(RECORDED) == 4)
    if len(RECORDED) != 4:
        print("RESULT: FAIL - unexpected call count", len(RECORDED))
        return 1

    r_root1, r_diag, r_urg, r_root2 = RECORDED

    check(
        f"root call#1 tagged service-advisor (agent={r_root1['agent_name']})",
        r_root1["agent_name"] == "service-advisor"
        and "ae.feature:vehicle-triage" in _tags(r_root1["meta"])
        and "ae.usecase:fault-triage" in _tags(r_root1["meta"]),
    )
    check(
        f"diagnostic call tagged diagnostic-agent (agent={r_diag['agent_name']})",
        r_diag["agent_name"] == "diagnostic-agent"
        and "ae.feature:fault-diagnosis" in _tags(r_diag["meta"])
        and "ae.usecase:dtc-lookup" in _tags(r_diag["meta"]),
    )
    check(
        f"urgency call tagged urgency-assessor (agent={r_urg['agent_name']})",
        r_urg["agent_name"] == "urgency-assessor"
        and "ae.feature:safety-assessment" in _tags(r_urg["meta"])
        and "ae.usecase:urgency-ruling" in _tags(r_urg["meta"]),
    )
    check(
        "root RE-STAMPED after sub-agents returned (call#2 == service-advisor)",
        r_root2["agent_name"] == "service-advisor"
        and "ae.feature:vehicle-triage" in _tags(r_root2["meta"]),
    )

    ids = {
        "root": r_root1["task_id"],
        "diagnostic": r_diag["task_id"],
        "urgency": r_urg["task_id"],
    }
    check(
        f"three DISTINCT task_ids (=> three Langfuse traces): {ids}",
        len({r_root1["task_id"], r_diag["task_id"], r_urg["task_id"]}) == 3
        and all(ids.values()),
    )
    check(
        "root task_id STABLE across its two calls",
        r_root1["task_id"] == r_root2["task_id"],
    )
    check(
        f"root iterations accrued 1 -> 2 (got {r_root1['iterations']} -> {r_root2['iterations']})",
        r_root1["iterations"] == 1 and r_root2["iterations"] == 2,
    )
    check(
        "each sub-agent's trace_id == its own task_id",
        (r_diag["meta"] or {}).get("trace_id") == r_diag["task_id"]
        and (r_urg["meta"] or {}).get("trace_id") == r_urg["task_id"],
    )

    print("-" * 68)
    print("RESULT:", "PASS" if ok else "FAIL")
    print("=" * 68)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
