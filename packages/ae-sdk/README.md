# AEP Python SDK

The Agent Economics Platform (AEP) SDK is a lightweight Python library that instruments LLM agents with cost attribution, budget enforcement, tail-risk control, and closed-loop optimization.

## Quick Start

### 1. Install

```bash
pip install -e .
```

### 2. Initialize

Before your first LLM client instantiation:

```python
import ae

# Initialize SDK with LiteLLM proxy and Langfuse credentials
ae.init(
    project="my-agent",
    env="dev",
    api_key="your-litellm-virtual-key",
    gateway_url="http://localhost:4000",
    langfuse_public_key="pk-lf-...",
    langfuse_secret_key="sk-lf-...",
)
```

### 3. Wrap Tasks

Use `@ae.task` decorator or async context manager:

```python
import openai

@ae.task(feature="search", usecase="query", agent="retriever")
async def search(query: str):
    client = openai.AsyncOpenAI()  # Uses proxy via ae.init()
    result = await client.chat.completions.create(
        model="gpt-4",
        messages=[{"role": "user", "content": query}]
    )
    return result.choices[0].message.content

# Or as context manager:
async with ae.task(feature="chat", usecase="completion", agent="bot") as t:
    client = openai.AsyncOpenAI()
    result = await client.chat.completions.create(...)
    t.tag(user_segment="premium")  # Late-bound tags
```

## Configuration

All configuration is done via `ae.init()`:

| Parameter | Type | Required | Default | Notes |
|-----------|------|----------|---------|-------|
| `project` | str | ✓ | — | Tenant/project ID (becomes ae.project tag) |
| `env` | str | ✓ | — | Environment: prod, staging, dev (becomes ae.environment tag) |
| `api_key` | str | ✓ | — | LiteLLM virtual key (scoped per project) |
| `gateway_url` | str |  | http://localhost:4000 | LiteLLM proxy base URL |
| `langfuse_public_key` | str |  | None | Langfuse Cloud public key (pk-lf-...) |
| `langfuse_secret_key` | str |  | None | Langfuse Cloud secret key (sk-lf-...) |
| `langfuse_host` | str |  | https://cloud.langfuse.com | Langfuse instance URL |
| `default_tags` | dict |  | {} | Default tags applied to all tasks (e.g., {"team": "foo"}) |
| `guardrail` | GuardrailConfig |  | None | Per-task cost/iteration limits |

### Environment Variables

Set via environment instead of code:

```bash
export OPENAI_BASE_URL=http://localhost:4000
export OPENAI_API_KEY=<your-virtual-key>
export LANGFUSE_PUBLIC_KEY=pk-lf-...
export LANGFUSE_SECRET_KEY=sk-lf-...
export LANGFUSE_HOST=https://cloud.langfuse.com
```

Or supply them to `ae.init()` — code parameters override env vars.

## Six-Tag Model (SDK-05)

Every task automatically injects six tags into Langfuse:

1. **ae.project** — From `ae.init(project=...)`
2. **ae.environment** — From `ae.init(env=...)`
3. **ae.team** — From `default_tags` or fallback to "default"
4. **ae.feature** — From `@ae.task(feature=...)`
5. **ae.usecase** — From `@ae.task(usecase=...)`
6. **ae.agent_name** — From `@ae.task(agent=...)`

Late-bound tags via `t.tag()` are also included on all downstream LLM calls.

## Guardrails

Enforce per-task cost and iteration limits:

```python
from ae import GuardrailConfig

guardrail = GuardrailConfig(
    max_cost_usd=0.50,      # Abort if task exceeds $0.50
    max_iterations=5,       # Abort if more than 5 LLM calls
    on_breach="abort"       # "abort" (raise) or "warn" (log)
)

ae.init(..., guardrail=guardrail)
```

Breaches are enforced **locally** (no network calls) and post a "guardrail_breach" score to Langfuse.

## CLI

```bash
# Verify proxy and Langfuse connectivity
aep doctor

# Emit synthetic end-to-end task and confirm trace ingestion
aep verify --task
```

## Architecture

The SDK is a thin wrapper that:

1. **Routes all LLM calls** through the LiteLLM proxy by setting `OPENAI_BASE_URL` at `ae.init()` time
2. **Injects six tags** into LiteLLM request metadata for Langfuse tracing
3. **Manages task context** using Python `contextvars` for async-safe propagation
4. **Enforces guardrails** before each LLM call using local counters
5. **Posts outcomes** to Langfuse for in-band (via `t.set_outcome()`) and out-of-band (via `ae.outcome()`) signals

No additional SDK integration is needed in your agent code beyond `ae.init()` and `@ae.task()`.

## Documentation

- **SETUP.md** — Detailed setup and configuration guide
- **ARCHITECTURE.md** — Design internals and context propagation
- **API.md** — Full SDK API reference

## Version

- **SDK version**: 0.1.0
- **Min Python**: 3.10+
- **Langfuse**: v4.x (not v3)
- **OTel SDK**: 1.42.1+
