# AEP SDK — Raw OpenAI Integration Guide

How to instrument a **raw OpenAI** agent with the Agent Economics Platform (AEP)
SDK so every LLM call is routed through the proxy and carries the full AEP tag
set — with **per-method** attribution (one logical operation = one trace = one feature).

---

## TL;DR — three touch-points

A raw-OpenAI app needs exactly three SDK calls. Nothing else in your agent code changes.

| # | Call | Where | Stamps |
|---|------|-------|--------|
| 1 | `ae.init(...)` | once, at startup | **project-level** tags (`ae.project`, `ae.environment`, `ae.team`) |
| 2 | `ae.instrument(client)` | once, right after constructing `AsyncOpenAI` | the injection brain on the client's call seam |
| 3 | `async with ae.task(...)` | around **each** method's `chat.completions.create(...)` | **task-level** tags (`ae.feature`, `ae.usecase`, `ae.agent_name`) |

```python
import os
import ae
from openai import AsyncOpenAI
```

> Raw OpenAI is the **simplest pattern** because you own every call site directly.
> There is no framework adapter — `ae.instrument` patches the client and
> `ae.task` declares the task identity around each call you already write.

---

## Step 1 — `ae.init()`  → project-level tags

Call **once** before constructing the OpenAI client. It:

- rewrites `OPENAI_BASE_URL` / `OPENAI_API_KEY` to the proxy,
- sets the Langfuse env vars the proxy callback reads,
- injects `truststore` for corporate TLS-inspecting proxies (Zscaler etc.),
- stores the three project-level tags,
- best-effort registers the project with the control plane.

```python
ae.init(
    project="recruiting-demo",           # -> ae.project
    env="demo",                          # -> ae.environment
    api_key=os.environ["LITELLM_MASTER_KEY"],
    gateway_url=os.environ["AEP_GATEWAY_URL"],
    langfuse_public_key=os.environ.get("LANGFUSE_PUBLIC_KEY"),
    langfuse_secret_key=os.environ.get("LANGFUSE_SECRET_KEY"),
    langfuse_host=os.environ.get("LANGFUSE_HOST", "https://us.cloud.langfuse.com"),
    default_tags={"team": "talent-eng"}, # "team" -> ae.team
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

> **`/v1` suffix matters.** The OpenAI client appends paths like
> `/chat/completions` to the base URL. The gateway URL you hand `ae.init` must
> end in `/v1`. The reference runner normalises it:
> ```python
> if not gateway_url.rstrip("/").endswith("/v1"):
>     gateway_url = gateway_url.rstrip("/") + "/v1"
> ```

---

## Step 2 — build the client + instrument it **once**

Construct a single `AsyncOpenAI` client (shared across all agent classes) and
wrap it once with `ae.instrument`. The call is **idempotent**
(`__ae_instrumented__` guard) and returns the same client object. It raises
`RuntimeError` if `ae.init()` hasn't run yet.

```python
client = ae.instrument(AsyncOpenAI())
```

After this, every `await client.chat.completions.create(...)` call inside an
`ae.task()` boundary automatically carries the six AEP tags and is forwarded to
the proxy. Without a task boundary the call still goes through the proxy but has
no task-level tags.

### Sharing the client across classes

Pass the instrumented client into each agent class:

```python
class ResumeScreenAgent:
    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

class SkillAssessmentAgent:
    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

# In the runner:
client = ae.instrument(AsyncOpenAI())
screener = ResumeScreenAgent(client)
assessor = SkillAssessmentAgent(client)
```

One instrumented client, any number of agents sharing it.

---

## Step 3 — `async with ae.task()`  → task-level tags, per method

Wrap **each agent method's** `await client.chat.completions.create(...)` in an
`ae.task()` block. Give each method a **distinct** `feature`/`usecase` so
downstream per-feature analytics stay un-merged.
One logical operation = one task = one trace = one feature.

```python
class ResumeScreenAgent:
    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def screen(
        self,
        candidate_name: str,
        role: str,
        level: str,
        resume_summary: str,
        user_segment: str,
    ) -> dict:
        async with ae.task(
            feature="resume-screening",          # -> ae.feature
            usecase="candidate-cv-evaluation",   # -> ae.usecase
            agent="cv-parser",                   # -> ae.agent_name
            user_segment=user_segment,
        ) as task:
            messages = [
                {"role": "system", "content": "You are an expert technical recruiter ..."},
                {"role": "user", "content": f"Candidate: {candidate_name}, Role: {role} ..."},
            ]
            response = await self._client.chat.completions.create(
                model="gpt-4o-mini",
                messages=messages,
            )
            result = response.choices[0].message.content or ""
            task.set_outcome("success", 0.91)
            return {"task_id": task.task_id, "result": result}
```

Only the `create` call needs to be inside the block — build messages before and
parse the response after the `with` if you prefer; the tags are captured at the
call site.

### Multiple LLM calls inside one task

If a single logical operation needs multiple LLM calls (e.g. a retry loop or a
multi-pass pipeline), keep them **inside the same `ae.task()` block**. Each call
increments `ae.iterations` automatically:

```python
async with ae.task(
    feature="comp-benchmarking",
    usecase="compensation-market-analysis",
    agent="pay-analyst",
    user_segment=user_segment,
) as task:
    for pass_idx in range(num_passes):
        response = await self._client.chat.completions.create(
            model="gpt-4o-mini", messages=messages_for_pass(pass_idx),
        )
        # task.iterations increments here automatically
    # at exit: ae.iterations = num_passes
```

The final `ae.iterations:N` tag at the proxy reflects the total call count for
that logical unit, which feeds the tail-risk analysis.

### Feature map example

| Agent class | Method | `feature` | `usecase` | `agent` |
|-------------|--------|-----------|-----------|---------|
| `RoleProfileAgent` | `.profile()` | `job-scoping` | `role-requirements-generation` | `requirements-builder` |
| `ResumeScreenAgent` | `.screen()` | `resume-screening` | `candidate-cv-evaluation` | `cv-parser` |
| `SkillAssessmentAgent` | `.assess()` | `skill-matching` | `competency-gap-analysis` | `competency-grader` |
| `CandidateFAQAgent` | `.answer()` | `candidate-faq` | `applicant-question-response` | `recruiter-bot` |
| `InterviewPackAgent` | `.generate()` | `interview-prep` | `async-interview-pack-generation` | `question-generator` |
| `HiringDecisionAgent` | `.decide()` | `hiring-summary` | `offer-decision-draft` | `offer-drafter` |

### Signature

```text
task(feature, usecase, agent, guardrail=None, user_segment="")
```

- Raises `AEPMissingTagError` if any of `feature` / `usecase` / `agent` is empty.
- Used here as an **async context manager**; it can also decorate a whole async
  function (`@ae.task(...)`) if the entire method body is a single task.
- A fresh `task_id` (uuid7) is minted per `with` block and becomes both the
  Langfuse `trace_id` and the `ae.task_id` tag on spend-log entries.

---

## Step 4 — run it + flush

The runner calls `ae.init()` before constructing the client, runs the agent
calls, and flushes at the end.

```python
async def run_demo() -> None:
    gateway_url = os.environ.get("AEP_GATEWAY_URL") or "http://localhost:4000"
    if not gateway_url.rstrip("/").endswith("/v1"):
        gateway_url = gateway_url.rstrip("/") + "/v1"
    api_key = os.environ.get("LITELLM_MASTER_KEY", "sk-demo")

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

    client = ae.instrument(AsyncOpenAI())
    screener = ResumeScreenAgent(client)
    assessor = SkillAssessmentAgent(client)

    result = await screener.screen(
        candidate_name="Alex Rivera",
        role="Software Engineer", level="L3",
        resume_summary="CS senior, two internships ...",
        user_segment="campus-hire",
    )
    print(result)

    ae.flush()   # flushes SDK-side Langfuse scores; generation traces are posted by the proxy

if __name__ == "__main__":
    import asyncio
    asyncio.run(run_demo())
```

To make `import ae` resolve from an example folder, prepend the SDK to
`sys.path` in the runner:

```python
ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(ROOT / "packages" / "ae-sdk"))
```

…and declare the workspace dependency in `pyproject.toml`:

```toml
[project]
dependencies = ["ae", "openai>=2.0.0", ...]

[tool.uv.sources]
ae = { workspace = true }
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
| `ae.feature` | `ae.task(feature=)` | ✅ |
| `ae.usecase` | `ae.task(usecase=)` | ✅ |
| `ae.agent_name` | `ae.task(agent=)` | ✅ |
| `ae.user_segment` | `ae.task(user_segment=)` | optional |
| `ae.iterations:N` | auto — LLM-call count inside the `with` block | auto |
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

Or override per task:

```python
async with ae.task(feature=..., usecase=..., agent=...,
                   guardrail=GuardrailConfig(max_cost_usd=0.05)):
    response = await client.chat.completions.create(...)
```

### User-segment cohort tag

```python
async with ae.task(
    feature="resume-screening",
    usecase="candidate-cv-evaluation",
    agent="cv-parser",
    user_segment="executive-hire",   # -> ae.user_segment (filterable in Langfuse)
) as task:
    ...
```

### Late-bound metadata tags

Use `task.tag(...)` to attach extra metadata discovered mid-task:

```python
async with ae.task(feature="interview-prep", usecase="async-pack", agent="question-gen") as task:
    task.tag(latency_tier="batch", priority="low")   # -> extra_tags on the trace
    response = await client.chat.completions.create(...)
```

### Inline outcome scores

```python
async with ae.task(feature=..., usecase=..., agent=...) as task:
    response = await client.chat.completions.create(...)
    task.set_outcome(status="success", score=0.91)
```

### Out-of-band outcome scores

Use `ae.outcome` when the result arrives after the task has closed:

```python
result = await screener.screen(...)
task_id = result["task_id"]   # returned from the task block
ae.outcome(task_id, status="success", score=0.91)
```

---

## Common pitfalls

| Symptom | Cause | Fix |
|---------|-------|-----|
| `RuntimeError: ae.init() must be called before ae.instrument()` | client constructed before `ae.init()` | call `ae.init()` **before** constructing the `AsyncOpenAI` client |
| Calls hit OpenAI directly / 404 on the gateway | gateway URL missing `/v1` | append `/v1` before passing to `ae.init` |
| No tags at the proxy / traces missing | forgot `ae.instrument(client)`, or passed a different client instance to `create` | ensure the instrumented client is the one every agent method uses |
| `AEPMissingTagError` | empty `feature`/`usecase`/`agent` in `ae.task` | all three are mandatory |
| Two methods merge into one feature in Langfuse | shared `feature` value | give each distinct operation a **distinct** feature/usecase |
| Untagged calls appear in spend logs | calls made outside any `ae.task()` block | wrap every `create` call in an `ae.task` boundary; or intentionally leave bare to surface `untagged_spend` signals |
| `ae.iterations` always `1` despite a retry loop | each retry opens a new `ae.task()` | put the entire retry loop inside **one** `ae.task()` block |

---

## Scope / notes

- **Sync client** (`OpenAI`, not `AsyncOpenAI`) is also supported.
  `ae.instrument` detects whether `chat.completions.create` is a coroutine
  function and patches the sync or async path accordingly.
- **Parallel calls** (`asyncio.gather`) are safe. `asyncio.create_task` copies
  the current `contextvars` snapshot (PEP 567), so each parallel branch sees its
  own `ae.task()` context independently.
- **Streaming** (`stream=True`) still goes through the wrapped `create`, so the
  six tags are stamped and the trace lands; token/cost accounting on streamed
  responses depends on whether the proxy streams usage back in the final chunk.
- The `openai` package is **not** a dependency of the SDK — `ae.instrument`
  duck-types the client, so importing `ae` never requires `openai` to be installed.

---

## How raw-OpenAI differs from LangGraph and ADK

| | **raw-OpenAI** | LangGraph | Google ADK |
|--|----------------|-----------|------------|
| Who calls each step | *your Python* (`await client.chat...create()`) | *your Python* (each node calls `await llm.ainvoke()`) | *the LLM* (inside `run_async()`) |
| Instrument what | the **client** directly: `ae.instrument(AsyncOpenAI())` | the **client** inside LangChain: `ae.instrument(llm.root_async_client)` | the **model**: `ae.adk.instrument_model(LiteLlm(...))` |
| Declare tags | `async with ae.task(...)` per method | `async with ae.task(...)` per node | `**ae.adk.agent_task(...)` per `LlmAgent` at construction |
| Client to instrument | `AsyncOpenAI()` directly | `llm.root_async_client` (hidden inside `ChatOpenAI`) | n/a — model seam, not client |
| `task_id` in hand? | yes — `t.task_id` | yes — `t.task_id` | no — minted internally |
| Adapter module | none | none | `ae.adk` |
| Parallel-safe | yes | yes | sequential sub-agents only |

All three converge on the **same wire shape**: one logical unit = one trace = one
feature = one `task_id`. The tag bytes at the proxy are identical — the only
difference is *where* you reach in to attach the client wrapper and *how* you
open the task boundary.
