# AEP SDK — LangGraph Integration Guide

How to instrument a **LangGraph** agent with the Agent Economics Platform (AEP)
SDK so every node's LLM call is routed through the proxy and carries the full
AEP tag set — with **per-node** attribution (one node = one trace = one feature).

---

## TL;DR — three touch-points

A LangGraph app needs exactly three SDK calls. Nothing else in your graph changes.

| # | Call | Where | Stamps |
|---|------|-------|--------|
| 1 | `ae.init(...)` | once, at startup (**before** `build_graph()`) | **project-level** tags (`ae.project`, `ae.environment`, `ae.team`) |
| 2 | `ae.instrument(llm.root_async_client)` | once, right after constructing `ChatOpenAI` | the injection brain on the client's call seam |
| 3 | `async with ae.task(...)` | around **each** node's `await llm.ainvoke(...)` | **task-level** tags (`ae.feature`, `ae.usecase`, `ae.agent_name`) |

```python
import os
import ae
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, StateGraph
```

> LangGraph uses the **same pattern as raw OpenAI**, because in LangGraph *you*
> own each node's call site (`await llm.ainvoke(...)`). There is **no**
> `ae.langgraph` adapter and **no** SDK change — it is pure usage. (Contrast with
> Google ADK, where the LLM orchestrates hidden sub-calls and you must instrument
> the *model* via callbacks.)

---

## Step 1 — `ae.init()`  → project-level tags

Call **once** before building the graph. It:

- rewrites `OPENAI_BASE_URL` / `OPENAI_API_KEY` to the proxy (this is what makes
  a plain `ChatOpenAI()` route through the gateway with **no** explicit
  `base_url`/`api_key`),
- sets the Langfuse env vars the proxy callback reads,
- injects `truststore` for corporate TLS-inspecting proxies (Zscaler etc.),
- stores the three project-level tags,
- best-effort registers the project with the control plane.

```python
ae.init(
    project="student-tutor-demo",        # -> ae.project
    env="demo",                          # -> ae.environment
    api_key=os.environ["LITELLM_MASTER_KEY"],
    gateway_url=gateway_url,             # MUST end in /v1 for ChatOpenAI (see below)
    langfuse_public_key=os.environ.get("LANGFUSE_PUBLIC_KEY"),
    langfuse_secret_key=os.environ.get("LANGFUSE_SECRET_KEY"),
    langfuse_host=os.environ.get("LANGFUSE_HOST", "https://us.cloud.langfuse.com"),
    default_tags={"team": "education"},  # "team" -> ae.team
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

> **`/v1` suffix matters.** `ChatOpenAI` talks the OpenAI REST dialect and appends
> paths like `/chat/completions` to its base URL, so the gateway URL you hand
> `ae.init` must end in `/v1`. The reference runner normalises it:
> ```python
> if not gateway_url.rstrip("/").endswith("/v1"):
>     gateway_url = gateway_url.rstrip("/") + "/v1"
> ```

---

## Step 2 — build the proxy model + instrument it **once**

`ChatOpenAI` wraps an `AsyncOpenAI` client internally and exposes it as
`llm.root_async_client`. That client's `chat.completions.create` is exactly what
`await llm.ainvoke(...)` calls under the hood — so that's the seam to wrap.

```python
MODEL = os.environ.get("AEP_MODEL", "gpt-4o-mini")   # a LiteLLM proxy alias

llm = ChatOpenAI(model=MODEL, temperature=0)   # no base_url/api_key — ae.init set them
ae.instrument(llm.root_async_client)           # patch the async call seam
```

`ae.instrument` mutates the client **in place**, is **idempotent**
(`__ae_instrumented__` guard), and returns the same object. It raises
`RuntimeError` if `ae.init()` hasn't run yet — hence the ordering rule below.

> **Verified seam identity:** `llm.async_client is llm.root_async_client.chat.completions`
> is `True`, so wrapping `root_async_client` patches precisely the object
> `.ainvoke()` uses.

### If any node uses the **sync** `.invoke()`

`.invoke()` (no `a`) goes through a *different* client, `llm.root_client`
(`OpenAI`, not `AsyncOpenAI`). Instrument both to be safe:

```python
ae.instrument(llm.root_async_client)   # for await llm.ainvoke(...)
ae.instrument(llm.root_client)         # for llm.invoke(...)   — only if you use it
```

The reference agent is async-only, so it instruments just `root_async_client`.

### Ordering footgun

`ae.instrument()` requires an active config, so **`ae.init()` must run before the
model is constructed and instrumented**. Since `build_graph()` constructs the
model, call `ae.init()` *before* `build_graph()`:

```python
ae.init(...)          # 1. routes + configures
graph = build_graph() # 2. constructs ChatOpenAI + ae.instrument(...) inside
```

Get this backwards and you'll see `RuntimeError: ae.init() must be called before
ae.instrument()`.

---

## Step 3 — `async with ae.task()`  → task-level tags, per node

Wrap **each node's** `await llm.ainvoke(...)` in an `ae.task()` block. Give each
node a **distinct** `feature`/`usecase` so downstream per-feature analytics stay
un-merged. One node = one task = one trace = one feature.

```python
async def classify_question(state: TutorState) -> dict:
    messages = [SystemMessage(content=...), HumanMessage(content=...)]
    async with ae.task(
        feature="question-classification",   # -> ae.feature
        usecase="intent-and-concepts",       # -> ae.usecase
        agent="tutor-classifier",            # -> ae.agent_name
    ):
        response = await llm.ainvoke(messages)
    return _parse(response)
```

Only the `ainvoke` call needs to be inside the block — build your messages and
parse the response outside it if you like; the tags are captured at the call.

### The feature map used by the reference agent

| Node (graph key) | `feature` | `usecase` | `agent` |
|------------------|-----------|-----------|---------|
| `classifier` | `question-classification` | `intent-and-concepts` | `tutor-classifier` |
| `concept_explainer` | `concept-explanation` | `intuition-first` | `tutor-explainer` |
| `problem_solver` | `problem-solving` | `worked-solution` | `tutor-solver` |
| `packager` | `response-packaging` | `study-response` | `tutor-packager` |

Each student question flows through the classifier, exactly one of the two
branch nodes, then the packager — producing **3 traces per run**, one per node
that executed, each under its own feature.

### Signature

```text
task(feature, usecase, agent, guardrail=None, user_segment="")
```

- Raises `AEPMissingTagError` if any of `feature` / `usecase` / `agent` is empty.
- Used here as an **async context manager**; it can also decorate a whole async
  function (`@ae.task(...)`) if a node is a single coroutine.
- A fresh `task_id` (uuid7) is minted per `with` block and becomes the Langfuse
  `trace_id`; repeated `ainvoke`s inside one block increment `ae.iterations`.

---

## Step 4 — run it + flush

The runner just calls `ae.init()` before `build_graph()`, runs the graph, and
flushes at the end.

```python
async def run_demo() -> None:
    gateway_url = os.environ["AEP_GATEWAY_URL"]
    if not gateway_url.rstrip("/").endswith("/v1"):
        gateway_url = gateway_url.rstrip("/") + "/v1"

    ae.init(
        project="student-tutor-demo", env="demo",
        api_key=os.environ["LITELLM_MASTER_KEY"],
        gateway_url=gateway_url,
        langfuse_public_key=os.environ.get("LANGFUSE_PUBLIC_KEY"),
        langfuse_secret_key=os.environ.get("LANGFUSE_SECRET_KEY"),
        langfuse_host=os.environ.get("LANGFUSE_HOST", "https://us.cloud.langfuse.com"),
        default_tags={"team": "education"},
    )

    graph = build_graph()   # constructs + instruments the model

    result = await graph.ainvoke({
        "student_question": "I don't understand recursion. What is it?",
        "level": "beginner",
        "question_type": "", "key_concepts": [], "explanation": "", "final_response": {},
    })

    ae.flush()   # flushes SDK-side Langfuse scores; generation traces are posted by the proxy
```

To make `import ae` resolve from an example folder, the runner prepends the SDK
to `sys.path` (mirrors the other examples):

```python
ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(ROOT / "packages" / "ae-sdk"))
```

…and the example declares the workspace dependency in its `pyproject.toml`:

```toml
[project]
dependencies = ["ae", "langgraph>=0.2.0", "langchain-openai>=0.2.0", ...]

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

Or override per node:

```python
async with ae.task(feature=..., usecase=..., agent=...,
                    guardrail=GuardrailConfig(max_cost_usd=0.10)):
    response = await llm.ainvoke(messages)
```

### User-segment cohort tag

```python
async with ae.task(feature="concept-explanation", usecase="intuition-first",
                   agent="tutor-explainer", user_segment="k12"):
    response = await llm.ainvoke(messages)
```

### Outcome scores

The context manager yields the `TaskContext`, so you can score inline:

```python
async with ae.task(feature=..., usecase=..., agent=...) as t:
    response = await llm.ainvoke(messages)
    t.set_outcome(status="success", score=0.9)
```

…or post out-of-band later with the `task_id` (equals the Langfuse `trace_id`):

```python
ae.outcome(task_id, status="success", score=0.95)
```

---

## Common pitfalls

| Symptom | Cause | Fix |
|---------|-------|-----|
| `RuntimeError: ae.init() must be called before ae.instrument()` | model built before `ae.init()` | call `ae.init()` **before** `build_graph()` |
| Calls hit OpenAI directly / 404 on the gateway | gateway URL missing `/v1` | append `/v1` before passing to `ae.init` |
| No tags at the proxy, traces missing | forgot `ae.instrument(...)`, or instrumented the wrong object | instrument `llm.root_async_client` (async) — the client `.ainvoke()` actually uses |
| Tags set via `config={"metadata": {...}}` never appear | LangChain's `config.metadata` feeds LangChain **callbacks**, not the HTTP body | use `ae.instrument` + `ae.task`; don't hand-roll metadata |
| `AEPMissingTagError` | empty `feature`/`usecase`/`agent` in `ae.task` | all three are mandatory |
| Two nodes merge into one feature | shared `feature` value | give each node a **distinct** feature/usecase |
| Sync `llm.invoke()` calls are untagged | only the async client was instrumented | also `ae.instrument(llm.root_client)` |

---

## Scope / notes

- **Parallel nodes are safe.** LangGraph runs each node in its own asyncio task,
  and `contextvars` are copied per task (PEP 567), so concurrent fan-out nodes
  each get an isolated `ae.task` context. (This is the raw-OpenAI concurrency
  model — and a real difference from ADK, whose shared-model callback path is
  sequential-only.)
- **Streaming** (`llm.astream(...)`) still goes through the wrapped
  `chat.completions.create`, so the six tags are stamped and the trace lands;
  just confirm token/cost accounting on streamed responses for your model.
- `langgraph` / `langchain-openai` are **not** dependencies of the SDK — `ae`
  only touches the underlying OpenAI client, so importing `ae` never requires
  LangGraph to be installed.

---

## How LangGraph differs from ADK (and matches raw-OpenAI)

The only thing that really changes between frameworks is **who orchestrates the
calls** — everything else follows from that.

| | raw-OpenAI | **LangGraph** | Google ADK |
|--|-----------|---------------|------------|
| Who calls each step | *your Python* | *your Python* (each node) | *the LLM* (inside `run_async()`) |
| Instrument what | the **client** (`ae.instrument(AsyncOpenAI())`) | the **client** (`ae.instrument(llm.root_async_client)`) | the **model** (`ae.adk.instrument_model(LiteLlm(...))`) |
| Declare tags | **imperatively** (`async with ae.task(...)`) | **imperatively** (`async with ae.task(...)`) | **declaratively** (`**ae.adk.agent_task(...)`) |
| Who opens/closes the boundary | you (the `with` block) | you (the `with` block, per node) | the ADK runtime (callback per call) |
| `task_id` in hand? | yes (`t.task_id`) | yes (`t.task_id`) | no — minted internally; read back by tag |
| Adapter module needed | none | none | `ae.adk` (callback shims) |
| Parallel-safe | yes (contextvars) | yes (contextvars) | sequential sub-agents only |

**Bottom line:** LangGraph *is* the raw-OpenAI pattern. The single
LangGraph-specific wrinkle is *finding* the client to instrument — `ChatOpenAI`
hides its `AsyncOpenAI` as `llm.root_async_client`. Once you've wrapped that,
per-node `async with ae.task(...)` is identical to the raw-OpenAI per-method
pattern, and all frameworks converge on the same wire shape: one logical unit =
one trace = one feature = one `task_id`.
