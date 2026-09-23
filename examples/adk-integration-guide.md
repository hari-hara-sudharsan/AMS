# AEP SDK — Google ADK Integration Guide

How to instrument a **Google ADK** agent with the Agent Economics Platform (AEP)
SDK so every LLM call is routed through the proxy and carries the full AEP tag
set — with **per-sub-agent** attribution (one sub-agent = one trace = one feature).

---

## TL;DR — three touch-points

A Google ADK app needs exactly three SDK calls. Nothing else in your agent code changes.

| # | Call | Where | Stamps |
|---|------|-------|--------|
| 1 | `ae.init(...)` | once, at startup | **project-level** tags (`ae.project`, `ae.environment`, `ae.team`) |
| 2 | `ae.adk.instrument_model(model)` | once, on the shared `LiteLlm` | the injection brain on the single call seam |
| 3 | `**ae.adk.agent_task(...)` | spread into **each** `LlmAgent(...)` | **task-level** tags (`ae.feature`, `ae.usecase`, `ae.agent_name`) |

```python
import os
import ae
import ae.adk
from google.adk.agents import LlmAgent
from google.adk.models.lite_llm import LiteLlm
from google.adk.tools.agent_tool import AgentTool
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types
```

> Google ADK differs from raw-OpenAI / LangGraph because the **LLM orchestrates**
> the sub-agent calls — your Python never calls them directly. Because you don't
> own each call site, you cannot wrap it in `async with ae.task(...)`. Instead you
> instrument the *model* and declare the task identity *declaratively* on each
> agent at construction time, via callbacks that ADK invokes automatically.

---

## Step 1 — `ae.init()`  → project-level tags

Call **once** before building any agents. It:

- rewrites `OPENAI_BASE_URL` / `OPENAI_API_KEY` to the proxy,
- sets the Langfuse env vars the proxy callback reads,
- injects `truststore` for corporate TLS-inspecting proxies (Zscaler etc.),
- stores the three project-level tags,
- best-effort registers the project with the control plane.

```python
ae.init(
    project="loan-processing",           # -> ae.project
    env="prod",                          # -> ae.environment
    api_key=os.environ["LITELLM_MASTER_KEY"],
    gateway_url=os.environ["AEP_GATEWAY_URL"],
    langfuse_public_key=os.environ.get("LANGFUSE_PUBLIC_KEY"),
    langfuse_secret_key=os.environ.get("LANGFUSE_SECRET_KEY"),
    langfuse_host=os.environ.get("LANGFUSE_HOST", "https://us.cloud.langfuse.com"),
    default_tags={"team": "lending"},    # "team" -> ae.team
)
```

Full signature (see `packages/ae-sdk/ae/_init_impl.py`):

```text
init(project, env, api_key,
     gateway_url="http://localhost:4000",
     control_plane_url=None,
     langfuse_public_key=None, langfuse_secret_key=None,
     langfuse_host="https://cloud.langfuse.com",
     default_tags=None,
     guardrail=None) -> AEPConfig
```

---

## Step 2 — build the proxy model + instrument it **once**

All sub-agents share one `LiteLlm` instance. `ae.adk.instrument_model` wraps
`.llm_client.acompletion` — the single seam that fires for every agent's LLM
call inside `run_async()`. It is **idempotent** and raises `TypeError` if the
object doesn't expose that seam.

```python
MODEL = os.environ.get("AEP_ADK_MODEL", "openai/gpt-4o-mini")
# "openai/" prefix tells LiteLLM to treat the endpoint as OpenAI-compatible;
# the suffix is the LiteLLM proxy model_name alias.

shared_model = ae.adk.instrument_model(
    LiteLlm(
        model=MODEL,
        api_base=os.environ["AEP_GATEWAY_URL"],
        api_key=os.environ["LITELLM_MASTER_KEY"],
    )
)
```

All agents receive `model=shared_model`. Because it's the same object, it is
instrumented exactly once regardless of how many agents share it.

---

## Step 3 — `ae.adk.agent_task()`  → task-level tags, per agent

Spread the helper into **every** `LlmAgent` using `**`. Give each agent a
**distinct** `feature`/`usecase` so downstream per-feature analytics stay
un-merged. One sub-agent = one trace = one feature.

```python
credit_agent = LlmAgent(
    name="credit_check",
    model=shared_model,
    description="Pulls and scores the applicant's credit profile.",
    tools=[fetch_credit_score],
    instruction="You are a credit analyst ...",
    **ae.adk.agent_task(
        feature="credit-assessment",   # -> ae.feature
        usecase="score-lookup",        # -> ae.usecase
        agent="credit-checker",        # -> ae.agent_name
    ),
)

risk_agent = LlmAgent(
    name="risk_rules",
    model=shared_model,
    description="Applies lending policy to decide approve/refer/decline.",
    tools=[apply_policy_rules],
    instruction="You are a lending risk officer ...",
    **ae.adk.agent_task(
        feature="risk-decision",
        usecase="policy-ruling",
        agent="risk-officer",
    ),
)

root_agent = LlmAgent(
    name="loan_officer",
    model=shared_model,
    description="Root loan officer orchestrating credit and risk.",
    tools=[AgentTool(agent=credit_agent), AgentTool(agent=risk_agent)],
    instruction="Call credit_check, then risk_rules, then summarise ...",
    **ae.adk.agent_task(
        feature="loan-intake",
        usecase="application-triage",
        agent="loan-officer",
    ),
)
```

### What the `**` does

`ae.adk.agent_task(...)` returns a plain Python dict:

```python
{"before_model_callback": <fn>, "after_agent_callback": <fn>}
```

The `**` unpacks that dict into keyword arguments on `LlmAgent(...)`. ADK then
invokes these callbacks automatically at the right points in its execution loop:

- **`before_model_callback`** — fires immediately before `generate_content_async`
  in the same coroutine context. It sets this agent's feature/usecase/agent tags
  and mints a fresh `task_id` (uuid7) onto the ContextVar that the instrumented
  `acompletion` seam reads.
- **`after_agent_callback`** — fires when the agent's turn ends. It evicts the
  per-invocation cache entry so the next invocation gets a fresh `task_id`.

Because the callback fires **inline** (not in an isolated task/thread), the
ContextVar set is visible to `acompletion` in the same coroutine — no context
isolation issues.

### Signature

```text
ae.adk.agent_task(feature, usecase, agent, user_segment="") -> dict
```

- Raises `AEPMissingTagError` if any of `feature` / `usecase` / `agent` is empty.
- `task_id` (uuid7) is minted **once per agent per ADK invocation** and reused
  across that agent's LLM calls within that invocation, so `ae.iterations` counts
  that agent's calls correctly.

---

## Step 4 — run it (no `ae.task()` in the runner)

Each agent owns its identity via the callbacks, so the runner is plain ADK — no
`ae.task()` needed there.

```python
async def run(user_input: str) -> str:
    session_service = InMemorySessionService()
    sid = "sess-1"
    await session_service.create_session(
        app_name="loans", user_id="u", session_id=sid
    )
    runner = Runner(
        agent=root_agent, app_name="loans", session_service=session_service
    )
    msg = types.Content(role="user", parts=[types.Part(text=user_input)])

    final = ""
    async for event in runner.run_async(user_id="u", session_id=sid, new_message=msg):
        if event.is_final_response() and event.content and event.content.parts:
            final = " ".join(p.text for p in event.content.parts if p.text).strip()
    return final

# after all runs:
ae.flush()   # flushes SDK-side Langfuse scores; generation traces are posted by the proxy
```

---

## The complete tag reference

Every LLM call carries the following, assembled by `build_metadata`
(`packages/ae-sdk/ae/_baggage.py`):

| Tag | Source | Mandatory |
|-----|--------|-----------|
| `ae.project` | `ae.init(project=)` | ✅ |
| `ae.environment` | `ae.init(env=)` | ✅ |
| `ae.team` | `ae.init(default_tags={"team": ...})` (else `"default"`) | ✅ |
| `ae.feature` | `agent_task(feature=)` | ✅ |
| `ae.usecase` | `agent_task(usecase=)` | ✅ |
| `ae.agent_name` | `agent_task(agent=)` | ✅ |
| `ae.user_segment` | `agent_task(user_segment=)` | optional |
| `ae.iterations:N` | auto — LLM-call count for that agent's invocation | auto |
| `ae.task_id:<uuid7>` | auto — lands in spend-log `request_tags` | auto |
| `trace_id` / `session_id` | auto — **both equal `task_id`** (so `trace_id == task_id`) | auto |
| `generation_name` | auto — equals `usecase` | auto |

If any of the six mandatory tags is empty, the call raises `AEPMissingTagError`
**before** it hits the network.

---

## Optional extras

### Guardrails (per-task cost / iteration ceilings)

```python
from ae._config import GuardrailConfig

ae.init(..., guardrail=GuardrailConfig(max_iterations=8, max_cost_usd=0.50))
```

Enforced per task at each LLM call.

### User-segment cohort tag

```python
**ae.adk.agent_task(
    feature="credit-assessment",
    usecase="score-lookup",
    agent="credit-checker",
    user_segment="premium",          # -> ae.user_segment (filterable in Langfuse)
),
```

### Outcome scores

`agent_task` doesn't hand you the `TaskContext` directly. Post out-of-band once
you know the business result, using the `task_id` you can recover from the
Langfuse trace or spend-log tags:

```python
ae.outcome(task_id, status="success", score=0.95)
```

---

## Common pitfalls

| Symptom | Cause | Fix |
|---------|-------|-----|
| `TypeError: ae.adk.instrument_model expects a LiteLlm-style model` | passed a non-`LiteLlm` object | only `LiteLlm` exposes `.llm_client.acompletion`; ADK's other model classes are not supported |
| `AEPMissingTagError` | empty `feature`/`usecase`/`agent` in `agent_task` | all three are mandatory |
| Two sub-agents merge into one feature in Langfuse | both agents share the same `feature` value | give each agent a **distinct** `feature`/`usecase` pair |
| No tags at the proxy / traces missing | forgot `ae.init()` **or** forgot `instrument_model()` | both are required — `init` routes, `instrument_model` tags |
| `TypeError: got multiple values for 'before_model_callback'` | passed a callback argument **and** the `**agent_task(...)` | let `agent_task` own the callbacks; remove any manually-passed callback |
| Root agent and sub-agents land on the same trace | root agent shares `feature` with a sub-agent | ensure the root agent has its own distinct `feature`/`usecase` |

---

## Scope / limitations

- **Sequential sub-agent execution only.** Sub-agents share the model instance
  and a ContextVar. Running sub-agents sequentially (the default ADK
  orchestration pattern) is safe: each agent's `before_model_callback` fires,
  sets the ContextVar, the call executes, and `after_agent_callback` cleans up.
- **`ParallelAgent` is out of scope.** Concurrent awaits on the shared seam would
  race on the ContextVar. Validate separately before using parallel ADK agents.
- **`google-adk` is not a dependency of the SDK.** `ae.adk` duck-types the ADK
  callback interface, so importing `ae` never requires ADK to be installed.

---

## How ADK differs from raw-OpenAI / LangGraph

The only real difference is **who orchestrates the calls**, and everything else
follows from that.

| | raw-OpenAI / LangGraph | **Google ADK** |
|--|------------------------|----------------|
| Who calls each step | *your Python* (`await agent.method()` / node body) | *the LLM* (inside `run_async()`) |
| Instrument what | the **client**: `ae.instrument(AsyncOpenAI())` | the **model**: `ae.adk.instrument_model(LiteLlm(...))` |
| Declare tags | **imperatively**: `async with ae.task(feature=…)` | **declaratively**: `**ae.adk.agent_task(feature=…)` |
| Who opens/closes the boundary | you (the `with` block) | the ADK runtime (callbacks per agent invocation) |
| `task_id` in hand? | yes — `t.task_id` | no — minted internally; recover from Langfuse/spend-log tags |
| Parallel-safe | yes (asyncio ContextVar copy) | sequential sub-agents only |
| Adapter module | none | `ae.adk` (callback shims) |

Both converge on the **same wire shape**: one logical agent = one trace = one
feature = one `task_id`. The tag bytes at the proxy are identical — only *where
you declare* the task identity changes.
