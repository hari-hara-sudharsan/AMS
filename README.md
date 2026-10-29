<!-- ───────────────────────────────────────────────────────────────────────────
     AMS — Agent Economics Platform
     Artwork in .github/assets/readme is animated SVG (SMIL/CSS, no scripts) and
     ships in dark + light variants that follow the reader's GitHub theme.
     ─────────────────────────────────────────────────────────────────────────── -->

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/hero-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset=".github/assets/readme/hero-light.svg">
    <img alt="AMS — Agent Economics Platform. Know what every AI agent costs. Cut it safely. Prove it didn't get worse." src=".github/assets/readme/hero-light.svg" width="100%">
  </picture>
</p>

<p align="center">
  <a href="#-quick-start"><img alt="Quick start" src="https://img.shields.io/badge/Quick_start-5_min-8B5CF6?style=for-the-badge&labelColor=12141E"></a>
  <a href="#-instrument-your-agents"><img alt="SDK" src="https://img.shields.io/badge/SDK-ae_·_Python_3.10+-22D3EE?style=for-the-badge&labelColor=12141E"></a>
  <a href="#-the-optimization-engine"><img alt="Rules" src="https://img.shields.io/badge/Optimization_rules-13-34D399?style=for-the-badge&labelColor=12141E"></a>
  <a href="#-the-eval-gate"><img alt="Eval gate" src="https://img.shields.io/badge/Eval_gate-≥_0.7-FBBF24?style=for-the-badge&labelColor=12141E"></a>
</p>

<p align="center">
  <img alt="Next.js" src="https://img.shields.io/badge/Next.js_15-000000?style=flat-square&logo=nextdotjs&logoColor=white">
  <img alt="React" src="https://img.shields.io/badge/React_18-20232A?style=flat-square&logo=react&logoColor=61DAFB">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white">
  <img alt="LiteLLM" src="https://img.shields.io/badge/LiteLLM-gateway-6E56CF?style=flat-square">
  <img alt="Langfuse" src="https://img.shields.io/badge/Langfuse-traces_·_evals-0A0A0A?style=flat-square">
  <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL_17-4169E1?style=flat-square&logo=postgresql&logoColor=white">
  <img alt="Valkey" src="https://img.shields.io/badge/Valkey-cache-DC382D?style=flat-square&logo=redis&logoColor=white">
  <img alt="OPA" src="https://img.shields.io/badge/OPA-Rego_policy-7D9199?style=flat-square&logo=openpolicyagent&logoColor=white">
  <img alt="uv" src="https://img.shields.io/badge/uv-workspace-DE5FE9?style=flat-square&logo=uv&logoColor=white">
  <img alt="pnpm" src="https://img.shields.io/badge/pnpm-F69220?style=flat-square&logo=pnpm&logoColor=white">
  <img alt="Terraform" src="https://img.shields.io/badge/Terraform-AWS_·_Azure_·_GCP_·_OCI-844FBA?style=flat-square&logo=terraform&logoColor=white">
</p>

<p align="center">
  <b><a href="#-why-ams">Why AMS</a></b> ·
  <b><a href="#-how-it-works">How it works</a></b> ·
  <b><a href="#-quick-start">Quick start</a></b> ·
  <b><a href="#-instrument-your-agents">SDK</a></b> ·
  <b><a href="#-the-optimization-engine">Rules</a></b> ·
  <b><a href="#-the-eval-gate">Eval gate</a></b> ·
  <b><a href="#-architecture">Architecture</a></b> ·
  <b><a href="#-api-reference">API</a></b> ·
  <b><a href="#-development">Develop</a></b>
</p>

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/stats-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset=".github/assets/readme/stats-light.svg">
  <img alt="13 optimization rules · 40 metrics endpoints · 6 canonical tags · 6 gateway hooks · 5 backend services · 4 cloud targets" src=".github/assets/readme/stats-light.svg" width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/divider-dark.svg">
  <img alt="" src=".github/assets/readme/divider-light.svg" width="100%">
</picture>

## ✦ Why AMS

AI agents are now production software, but their bills still behave like research
spend. Costs spread across models, providers, teams and features. One runaway
retry loop can burn a week's budget overnight. And the usual answer — a spend
dashboard — tells you **what happened** without telling you **what to do** or
whether doing it is **safe**.

AMS is built around a single conviction:

> [!IMPORTANT]
> **Visibility is not the product. Safe action is.**
> Every insight in AMS ends in a quantified, quality-checked change you can apply
> with one click — and revert with one click.

<table>
<tr>
<th width="50%">A typical spend dashboard</th>
<th width="50%">AMS</th>
</tr>
<tr>
<td>

- Total spend by model or API key
- Monthly invoice reconciliation
- Alerts after the budget is gone
- "Try a cheaper model" — and hope

</td>
<td>

- Spend by **project · environment · team · feature · use case · agent**
- Chargeback, cost-per-task and cost-per-outcome
- **Gateway-enforced** caps and local per-task guardrails
- Cheaper model **only after an LLM judge confirms quality holds**

</td>
</tr>
</table>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/divider-dark.svg">
  <img alt="" src=".github/assets/readme/divider-light.svg" width="100%">
</picture>

## ✦ How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/loop-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset=".github/assets/readme/loop-light.svg">
  <img alt="Monitor → Optimize → Improve: a closed loop where measured savings feed the next cycle" src=".github/assets/readme/loop-light.svg" width="100%">
</picture>

<table>
<tr>
<td width="33%" valign="top">

### 01 · Monitor
Every LLM call passes through a LiteLLM gateway that checks policy, stamps six
canonical tags, and ships a trace to Langfuse. The **Economics** service mirrors
those traces into a PostgreSQL read model and serves **40** cost and usage
endpoints — attribution, chargeback, tail risk, model mix, compliance and ROI.

</td>
<td width="33%" valign="top">

### 02 · Optimize
The **Action-Item Engine** runs **13 detection rules** on a schedule. Each finding
becomes an *action item*: an estimated annual saving, a `quality_risk` rating, the
evidence behind it, and a ready-to-apply configuration payload. Savings-driven
rules suppress findings worth less than **$120/yr** as noise.

</td>
<td width="33%" valign="top">

### 03 · Improve
Quality-affecting items must pass an **LLM-as-judge evaluation** before they can be
applied. On apply, the **Control Plane** pushes the change to the gateway. Later, a
verification job compares cost-per-call **before vs after** and records the
outcome on the item's history.

</td>
</tr>
</table>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/divider-dark.svg">
  <img alt="" src=".github/assets/readme/divider-light.svg" width="100%">
</picture>

## ✦ The product

<p align="center">
  <img alt="AMS dashboard sign-in screen: 'Understand and control the economics of intelligent systems.'" src=".github/assets/readme/dashboard-login.png" width="100%">
</p>

The dashboard is a Next.js 15 App Router application, organized the way an
operator thinks:

| Area | Page | What you do there |
|:--|:--|:--|
| | **Overview** | Total spend, cost per task, annual savings potential, frontier-model share, top teams and agents, model tier mix, `tier-auto` routing. |
| **Intelligence** | **Attribution** | Break spend down by any tag dimension; trends, heatmaps, chargeback and tag-compliance tabs. |
| | **Tail Risk** | Cost histograms, p99 tails, runaway and retry-loop sessions. |
| | **Optimize** | Every lever — caching, routing & tiering, compression, batch, output, multi-agent — with recoverable, captured and remaining savings. |
| **Operations** | **Agents** | Registered and auto-discovered agents, review queue, per-agent ROI and history. |
| | **Playground** | Upload or design an agent workflow, run it through the gateway, and preview the action items it would trigger. |
| **System** | **Governance** | Open action items by quality risk, the eval gate, and the apply/revert audit trail. |
| | **Settings** | Budgets, routing tables, virtual keys, cache and compression toggles, compressor health, SDK setup help. |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/divider-dark.svg">
  <img alt="" src=".github/assets/readme/divider-light.svg" width="100%">
</picture>

## ✦ Quick start

Pick the path that matches your goal.

| | Path | Best for | You need |
|:-:|:--|:--|:--|
| **A** | [Explore the dashboard](#a--explore-the-dashboard) | A first look, UI work | Node.js 22, pnpm |
| **B** | [Run the full stack](#b--run-the-full-stack-with-docker) | End-to-end evaluation | Docker, Langfuse keys, a LiteLLM gateway |
| **C** | [Develop services locally](#c--develop-services-locally) | Backend contributions | Python 3.10+, `uv`, PostgreSQL |

<details>
<summary><b>Requirements in detail</b></summary>
<br>

| Tool | Version | Used for |
|:--|:--|:--|
| Python + [uv](https://docs.astral.sh/uv/) | 3.10+ | SDK, services, scripts (one `uv` workspace, shared `uv.lock`) |
| Node.js + pnpm | 22 · `corepack enable` | Dashboard |
| Docker + Compose v2 | any recent | Full stack, PostgreSQL |
| Langfuse project | v4 API | The **sole** trace, score and analytics backend |
| LiteLLM gateway | reachable URL + master key | Every model call flows through it |

</details>

### A · Explore the dashboard

Runs the UI on its own, with a built-in sample sign-in — no database required.

```bash
cd apps/dashboard
pnpm install
```

```ini
# apps/dashboard/.env.local
AMS_SAMPLE_WORKSPACE=true
AMS_SAMPLE_WORKSPACE_PASSWORD=<choose-a-password>
```

```bash
pnpm dev     # → http://localhost:3000   ·   sign in as admin@example.com
```

> [!NOTE]
> Charts populate once the dashboard can reach the Economics, Action-Item Engine and
> Control Plane services (path **B** or **C**). Without them, every page renders its
> empty state.

### B · Run the full stack with Docker

```bash
cp env.docker.example .env
#   Required: POSTGRES_PASSWORD
#   Then:     LANGFUSE_PUBLIC_KEY · LANGFUSE_SECRET_KEY · LANGFUSE_HOST
#             LITELLM_URL · LITELLM_MASTER_KEY · AEP_CONTROL_PLANE_KEY

bash scripts/up.sh                # build, start, and wait until every service is healthy
```

Create your first dashboard account:

```bash
docker compose exec -T postgres psql -U aep -d aep \
  -v email='you@example.com' -v password='<your-password>' \
  -f - < scripts/seed_local_auth_user.sql
```

Open **http://localhost:3002** (configurable with `DASHBOARD_HOST_PORT`).

<details>
<summary><b>What starts, and where</b></summary>
<br>

| Service | Port | Image / source | Role |
|:--|:--:|:--|:--|
| `dashboard` | 3002 → 3000 | `apps/dashboard` | Next.js UI and API proxy |
| `economics` | 8001 | `services/economics` | Metrics API and read model |
| `action-item-engine` | 8002 | `services/action-item-engine` | Rules, scheduler, eval gate, discovery |
| `control-plane` | 8003 | `services/control-plane` | Gateway config writer, migrations |
| `compressor` | 8004 | `services/compressor` | LLMLingua-2 compression |
| `postgres` | 5432 | `postgres:17-alpine` | Control state, read model, LiteLLM state |
| `valkey` | 6379 | `valkey/valkey:8.1-alpine` | Semantic cache, router state |
| `opa` | 8181 | `openpolicyagent/opa:1.17.1` | Policy decisions |

The **gateway** (`:4000`) is intentionally commented out in `docker-compose.yml`: it
normally runs on its own host and is reached through `LITELLM_URL`.

</details>

<details>
<summary><b><code>scripts/up.sh</code> reference</b></summary>
<br>

```bash
bash scripts/up.sh             # build if needed, start detached, wait for health
bash scripts/up.sh --build     # force-rebuild every image
bash scripts/up.sh --no-wait   # start without waiting for health checks
bash scripts/up.sh --logs      # start, then follow logs
bash scripts/up.sh --status    # show status only
bash scripts/up.sh --restart   # down, then up --build
bash scripts/up.sh --down      # stop and remove containers
```

</details>

### C · Develop services locally

```bash
uv sync                                   # install the whole Python workspace
docker compose up -d postgres             # or point DATABASE_URL at any PostgreSQL
cp .env.example services/gateway/.env     # fill in keys (AEP_ENV_FILE overrides the path)
./dev.sh start                            # economics · aie · control-plane · compressor · dashboard
```

```bash
./dev.sh start economics      # one service
./dev.sh status               # running / stopped
./dev.sh logs economics       # tail .dev-logs/economics
./dev.sh restart aie
./dev.sh stop
```

Starting `control-plane` applies database migrations automatically.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/divider-dark.svg">
  <img alt="" src=".github/assets/readme/divider-light.svg" width="100%">
</picture>

## ✦ Instrument your agents

AMS is adopted in rungs. **The first rung takes under five minutes and no code.**

```mermaid
flowchart LR
    R0["<b>Rung 0</b><br/>Swap the base URL<br/><i>no code</i>"]
    R1["<b>Rung 1</b><br/>ae.init + ae.instrument<br/><i>full attribution</i>"]
    R2["<b>Rung 2</b><br/>tasks · tools · outcomes<br/><i>guardrails & ROI</i>"]
    R0 --> R1 --> R2
    style R0 fill:#0E7490,stroke:#22D3EE,color:#fff
    style R1 fill:#6D28D9,stroke:#A78BFA,color:#fff
    style R2 fill:#047857,stroke:#34D399,color:#fff
```

### Rung 0 — Change one URL

```bash
export OPENAI_BASE_URL=http://<your-gateway>:4000
export OPENAI_API_KEY=<your-virtual-key>
```

That's it. Your traffic is now policy-checked, costed and traced. Untagged agents are
**discovered automatically**: AMS fingerprints each system prompt, infers the six
tags with heuristics (falling back to an LLM classifier), backfills historical traces
and queues the agent for review — see [Agent discovery](#-agent-discovery).

### Rung 1 — Add the SDK

The `ae` SDK keeps **zero heavy dependencies** and makes **no network calls on the
hot path** — guardrails are local numeric comparisons.

```bash
uv pip install -e packages/ae-sdk
```

```python
import ae
import openai

ae.init(
    project="claims-intake",
    env="prod",
    api_key="<litellm-virtual-key>",
    gateway_url="http://<your-gateway>:4000",
    default_tags={"team": "claims-ops"},
)

# Construct clients AFTER ae.init() — it configures the environment they read.
client = ae.instrument(openai.AsyncOpenAI())
```

### Rung 2 — Tasks, tools, outcomes and guardrails

```python
from ae import GuardrailConfig

guard = GuardrailConfig(max_cost_usd=0.50, max_iterations=5, on_breach="abort")


@ae.tool(failure_when=lambda verdict: bool(verdict.get("issues")))
def completeness_check(draft: dict) -> dict:
    """A failed check marks the next LLM call as a retry — loops become visible."""
    ...


async def triage(claim: str) -> str:
    async with ae.task(feature="claim-triage", usecase="severity-triage",
                       agent="triage-assessor", guardrail=guard) as t:
        reply = await client.chat.completions.create(
            model="tier-auto",                       # let the gateway pick the tier
            messages=[{"role": "user", "content": claim}],
        )
        t.tag(user_segment="premium")                # late-bound tags
        t.set_outcome("success", score=1.0)          # in-band business outcome
        return reply.choices[0].message.content


# Outcome known only later (e.g. the claim was paid next week)?
ae.outcome(task_id, status="success", score=0.9)
```

<details>
<summary><b>SDK API reference</b></summary>
<br>

| Symbol | Kind | Purpose |
|:--|:--|:--|
| `ae.init(project, env, api_key, gateway_url=…, control_plane_url=…, langfuse_*=…, default_tags=…, guardrail=…)` | function | Configure the SDK; routes OpenAI-compatible clients through the gateway. |
| `ae.instrument(client)` | function | Wrap `chat.completions.create` in place: inject tags, capture the system prompt, enforce guardrails. Works with any model name. |
| `ae.task(feature, usecase, agent, guardrail=None, user_segment="", session_id="")` | decorator · async context manager | Define a task boundary; its `task_id` is the Langfuse trace id. |
| `TaskContext.tag(**kv)` | method | Add late-bound tags to every downstream call. |
| `TaskContext.set_outcome(status, score=None)` | method | Record an in-band outcome. |
| `@ae.tool(failure_when=…)` | decorator | Detect tool failures via exceptions, MCP `isError: true`, or a custom predicate; counts retries and repeated-tool loops. |
| `ae.outcome(task_id, status, score=None)` | function | Record an out-of-band outcome after the task has closed. |
| `ae.flush()` | function | Flush pending telemetry before exit. |
| `GuardrailConfig(max_cost_usd, max_iterations, on_breach="abort" \| "warn")` | class | Per-task limits, enforced locally. |
| `AEPGuardrailBreach` · `AEPMissingTagError` | exceptions | Raised on a breach (`abort`) or a missing canonical tag. |

**CLI**

```bash
aep doctor          # gateway + Langfuse connectivity check
aep verify --task   # emit a synthetic task and confirm the trace lands
```

**Framework adapters:** `ae.adk` for Google ADK; guides for
[LangGraph](examples/langgraph-integration-guide.md),
[Google ADK](examples/adk-integration-guide.md) and
[raw OpenAI](examples/raw-openai-integration-guide.md).

</details>

### The six canonical tags

<table>
<tr>
<td align="center"><code>ae.project</code><br><sub>ae.init(project)</sub></td>
<td align="center"><code>ae.environment</code><br><sub>ae.init(env)</sub></td>
<td align="center"><code>ae.team</code><br><sub>default_tags</sub></td>
<td align="center"><code>ae.feature</code><br><sub>ae.task(feature)</sub></td>
<td align="center"><code>ae.usecase</code><br><sub>ae.task(usecase)</sub></td>
<td align="center"><code>ae.agent_name</code><br><sub>ae.task(agent)</sub></td>
</tr>
</table>

These six keys are the backbone of attribution. **Never rename them** — note that the
canonical key is `ae.environment`, not `ae.env`. A missing tag raises
`AEPMissingTagError` in the SDK and is surfaced server-side by the
`untagged_spend` and `governance_gap` rules.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/divider-dark.svg">
  <img alt="" src=".github/assets/readme/divider-light.svg" width="100%">
</picture>

## ✦ Life of a request

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/hooks-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset=".github/assets/readme/hooks-light.svg">
  <img alt="A request passes six gateway hooks — OPA policy, cache control, model override, agent registration, route quality gate, compression — before reaching the LLM provider; every call is traced to Langfuse and flows on to Economics, the Action-Item Engine and the Control Plane." src=".github/assets/readme/hooks-light.svg" width="100%">
</picture>

| # | Hook | What it does |
|:-:|:--|:--|
| 01 | **OPA policy** | Asks Open Policy Agent whether the call may proceed: hard cost cap, model allow-list, required tags, allowed topics. Default deny; **fails open** if OPA is unreachable (unless `OPA_FAIL_CLOSED=true`). |
| 02 | **Cache control** | Applies the per-feature semantic-cache setting that an `enable_cache` action item turned on. |
| 03 | **Model override** | Swaps in the cheaper tier for features where a `model_downgrade` item was applied. |
| 04 | **Agent registration** | Captures the system prompt and registers the agent for discovery and ROI. |
| 05 | **Route quality gate** | For `model="tier-auto"` (or `route_mode="quality"`), routes by predicted query complexity. |
| 06 | **Compression** | Compresses eligible prompts with LLMLingua-2 — only when the feature is **eval-cleared**. |

```mermaid
sequenceDiagram
    autonumber
    participant A as Agent (ae SDK)
    participant G as LiteLLM Gateway
    participant O as OPA
    participant P as LLM provider
    participant L as Langfuse
    participant E as Economics
    participant R as Action-Item Engine
    A->>G: chat.completions.create + six tags
    G->>O: allow? (cost estimate, model, tags, topic)
    O-->>G: allow / deny
    G->>P: request after cache, override, routing, compression
    P-->>G: completion + usage
    G-->>A: response
    G--)L: trace + cost + tags
    E--)L: sync on a schedule
    E->>E: upsert PostgreSQL read model
    R->>E: metrics for rule evaluation
    R->>L: observations, scores
    R->>R: emit priced action items
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/divider-dark.svg">
  <img alt="" src=".github/assets/readme/divider-light.svg" width="100%">
</picture>

## ✦ The optimization engine

Thirteen rules, grouped by the lever they pull. Thresholds are defaults and can be
tuned through environment variables.

<details open>
<summary><b>🧠 Model & reasoning</b></summary>
<br>

| Rule | Fires when | Recommends | Risk |
|:--|:--|:--|:--:|
| `model_downgrade` | Frontier models carry **> 50 %** of a feature's calls | Route `tier-high → tier-mid` | 🟡 eval required |
| `reasoning_effort_tuning` | Reasoning tokens are **> 50 %** of output tokens | Lower reasoning effort | ⚪ advisory |
| `verbose_output_detection` | **> 20 %** of a JSON response's tokens are prose wrapper | Structured output mode | ⚪ advisory |

</details>

<details open>
<summary><b>✂️ Prompt & caching</b></summary>
<br>

| Rule | Fires when | Recommends | Risk |
|:--|:--|:--|:--:|
| `prompt_compress` | Mean prompt **> 1,500 tokens** at **> 100 calls/day** | LLMLingua-2 compression | 🟡 eval required |
| `enable_cache` | Low cache hit rate on a feature with repeated intents | Enable semantic cache (similarity 0.92) | 🟢 none |
| `cache_drift` | Cache **hits score worse** than misses | Tighten the similarity threshold | 🟡 eval required |

</details>

<details open>
<summary><b>📦 Workload shape & tail risk</b></summary>
<br>

| Rule | Fires when | Recommends | Risk |
|:--|:--|:--|:--:|
| `batch_candidate` | Bursty, sessionless, pipeline-style traffic with no real-time SLA tag — scored from behaviour, prompt wording and an optional LLM judge | Move to a Batch API | 🟢 none |
| `runaway_risk` | Extreme p99 cost tail or p99 iteration count | Per-task budget at **1.5 × p99** | 🟢 none |

</details>

<details open>
<summary><b>🕸️ Multi-agent systems</b></summary>
<br>

| Rule | Fires when | Recommends | Risk |
|:--|:--|:--|:--:|
| `multi_agent_context_optimization` | Input grows **> 1.5 ×** per sub-agent hop | Trim handoff context | ⚪ advisory |
| `multi_agent_orchestration_optimization` | **> 50 %** of parent context is copied verbatim into each child | Pass scoped context | ⚪ advisory |
| `swarm_duplicate_work_detection` | Sibling agents produce **> 60 %** near-duplicate output | De-duplicate fan-out | ⚪ advisory |

The detectors stay independent, then a unifying rule merges their signals into one
feature-level recommendation so operators see a single coherent card.

</details>

<details open>
<summary><b>🛡️ Governance</b></summary>
<br>

| Rule | Fires when | Recommends | Risk |
|:--|:--|:--|:--:|
| `governance_gap` | Calls are missing required attribution tags | Block the untagged agent at the gateway | 🟢 none |
| `untagged_spend` | A project's share of incompletely tagged cost exceeds the threshold | Investigate | 🟢 none |

</details>

<sub>🟡 must clear the eval gate before apply · 🟢 does not change model behaviour ·
⚪ quality-relevant but has no replay-based eval yet, so it ships as an advisory recommendation.</sub>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/divider-dark.svg">
  <img alt="" src=".github/assets/readme/divider-light.svg" width="100%">
</picture>

## ✦ The eval gate

**The golden rule:** no cost lever that can change a model's output ships without a
quality check.

```mermaid
flowchart LR
    C(["Rule emits<br/>candidate"]) --> Q{"quality_risk?"}
    Q -- "none" --> O["open"]
    Q -- "eval_required" --> PE["pending_eval"]
    PE --> J["LLM-as-judge<br/>replays real traffic"]
    J --> S{"score ≥ 0.7?"}
    S -- "yes" --> O
    S -- "no" --> D["dismissed"]
    O -- "apply" --> AP["applied"]
    AP --> V["verify<br/>cost before vs after"]
    style PE fill:#78350F,stroke:#FBBF24,color:#fff
    style O fill:#0E7490,stroke:#22D3EE,color:#fff
    style AP fill:#047857,stroke:#34D399,color:#fff
    style D fill:#7F1D1D,stroke:#F87171,color:#fff
```

<table>
<tr>
<td width="50%" valign="top">

**How the judge decides**

For `prompt_compress`, the gate replays the original request twice against the same
model — once with the original system prompt, once compressed — and asks a judge
model to score the compressed output **relative to the original** on
task-sufficiency (correctness, required structure, key facts). Shorter is not
penalised; worse is. Scores are written to Langfuse as `aep-eval-{id}`.

</td>
<td width="50%" valign="top">

**How it is enforced**

- `POST /action-items/{id}/apply` returns **`422`** without a fresh score
  ≥ `AEP_EVAL_THRESHOLD` (default **0.7**).
- The gateway independently requires eval-cleared flags before it turns on
  compression or caching.
- After apply, `verify_applied_items` records **`verified`** or
  **`verification_regressed`** on the item's history — it never silently reverts.

</td>
</tr>
</table>

```mermaid
stateDiagram-v2
    direction LR
    [*] --> pending_eval: eval_required
    [*] --> open: no quality risk
    pending_eval --> open: judge passes
    pending_eval --> dismissed: judge fails
    open --> applied: apply
    open --> dismissed: dismiss
    dismissed --> open: reopen
    applied --> reverted: revert
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/divider-dark.svg">
  <img alt="" src=".github/assets/readme/divider-light.svg" width="100%">
</picture>

## ✦ Agent discovery

Teams that only swap the base URL still get full attribution. Every hour (by default)
the Action-Item Engine runs a discovery pass:

```mermaid
flowchart LR
    T["Recent traces<br/>with missing tags"] --> F["Group by<br/>system-prompt<br/>fingerprint"]
    F --> H["Heuristics"]
    H -- unresolved --> M["LLM classifier<br/>(batched per tenant)"]
    H --> R{"All six<br/>tags resolved?"}
    M --> R
    R -- "yes" --> B["Backfill traces<br/>+ register agent"]
    R -- "no" --> P["Stay pending<br/>for next run"]
    B --> UI["Review queue<br/>in the dashboard"]
```

A fingerprint is classified **once** and reused. The
[Trip Concierge example](examples/trip-concierge-agent-openai) exists to prove this
path end to end — no SDK, no manifest, no tags.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/divider-dark.svg">
  <img alt="" src=".github/assets/readme/divider-light.svg" width="100%">
</picture>

## ✦ Architecture

AMS is a monorepo in three layers — **SDK → Services → Dashboard** — with one `uv`
workspace for Python and `pnpm` for the UI.

```mermaid
flowchart LR
    SDK["Your agents<br/><sub>ae SDK or base URL</sub>"]

    subgraph EDGE["Gateway layer"]
        direction TB
        GW["LiteLLM Gateway :4000"]
        OPA["OPA :8181"]
        VK[("Valkey :6379")]
        CMP["Compressor :8004"]
        GW --- OPA
        GW --- VK
        GW --- CMP
    end

    LLM["LLM providers"]
    LF[("Langfuse<br/>traces · scores")]

    subgraph CORE["Platform services"]
        direction TB
        ECO["Economics :8001"]
        AIE["Action-Item Engine :8002"]
        CP["Control Plane :8003"]
        ECO --> AIE
        AIE -- "apply / revert" --> CP
    end

    PG[("PostgreSQL :5432")]
    UI["Dashboard :3000"]

    SDK --> GW
    GW --> LLM
    GW -. traces .-> LF
    LF -. sync .-> ECO
    CORE --> PG
    CP -. config push .-> GW
    UI --> CORE
```

| Component | Path | Responsibility |
|:--|:--|:--|
| **SDK** | [`packages/ae-sdk`](packages/ae-sdk) | Python package `ae`, CLI `aep`: tagging, instrumentation, guardrails, retry and loop detection. |
| **Contracts** | [`packages/ae-contracts`](packages/ae-contracts) | The model rate card, authored once and rendered by codegen into each consumer. Never imported at service runtime. |
| **Gateway** | [`services/gateway`](services/gateway) | LiteLLM proxy with the six-hook chain; internal endpoints the Control Plane calls on apply/revert. |
| **Economics** | [`services/economics`](services/economics) | Langfuse ingestion, PostgreSQL read model, 40 `/metrics/*` endpoints across eight domain slices; separate serving and background connection pools. |
| **Action-Item Engine** | [`services/action-item-engine`](services/action-item-engine) | APScheduler jobs, 13 rules, action-item lifecycle, eval gate, post-apply verification, agent discovery. |
| **Control Plane** | [`services/control-plane`](services/control-plane) | **Sole** writer of gateway configuration and **sole** runner of Alembic migrations: projects, budgets, routing tables, virtual keys, feature settings. |
| **Compressor** | [`services/compressor`](services/compressor) | LLMLingua-2 sidecar: `POST /compress`, `GET /health`. |
| **Dashboard** | [`apps/dashboard`](apps/dashboard) | Next.js 15 App Router; `app/` is routing only, logic lives in `features/<domain>/`. |
| **Policy** | [`deploy/opa`](deploy/opa) | Default-deny Rego policy with tests; per-project limits pushed by the Control Plane. |

<details>
<summary><b>Scheduled jobs in the Action-Item Engine</b></summary>
<br>

| Job | Purpose |
|:--|:--|
| `run_all_rules` | Evaluate every rule for every active project and feature. |
| `sync_features` | Discover active projects and features from recent traces. |
| `sweep_pending_evals` | Run the judge for `pending_eval` items; promote or dismiss them. |
| `verify_applied_items` | Compare cost-per-call before and after apply; record the outcome. |
| `agent_discovery` | Fingerprint and classify untagged agents (hourly by default). |

The engine must run with **one worker** — a PostgreSQL advisory lock on a dedicated
direct connection enforces it, so rules never fire twice.

</details>

<details>
<summary><b>Data model (Control Plane)</b></summary>
<br>

`tenants` · `projects` · `budgets` · `policies` · `routing_tables` · `agents` ·
`discovered_agents` · `feature_cache_settings` · `feature_compression_settings` ·
`feature_model_overrides` · `action_items` · `action_item_history` ·
`playground_workflows` — plus the Economics read model (`llm_call_facts`,
`langfuse_scores`, `ingest_checkpoint`). The schema is managed by **24 Alembic
migrations** in `services/control-plane/migrations`.

</details>

### Design principles

<table>
<tr>
<td width="50%" valign="top">

**Fail open, never fall over**<br>
<sub>An OPA outage allows traffic; timeouts serve stale cache; a failing rule returns
nothing; the scheduler never dies.</sub>

**Nothing remote on the hot path**<br>
<sub><code>ae.init()</code> and guardrail checks are purely local.</sub>

</td>
<td width="50%" valign="top">

**One writer for configuration**<br>
<sub>The Control Plane pushes to LiteLLM first. LiteLLM fails → <code>502</code>, nothing
written. Only PostgreSQL fails → <code>200</code> with <code>X-AEP-Warn: postgres-sync-failed</code>.</sub>

**Facts authored once**<br>
<sub>Model pricing lives in <code>ae-contracts</code>; generated copies are checked by
CI and never hand-edited.</sub>

</td>
</tr>
</table>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/divider-dark.svg">
  <img alt="" src=".github/assets/readme/divider-light.svg" width="100%">
</picture>

## ✦ API reference

Every service publishes interactive OpenAPI docs at **`GET /docs`**. The surface at a
glance:

<details>
<summary><b>Economics · <code>:8001/metrics</code></b> — 40 endpoints</summary>
<br>

| Domain | Endpoints |
|:--|:--|
| Overview | `GET /overview` · `GET /overview-v2` |
| Cost | `/cost-per-task` · `/cost-per-session` · `/cost-per-outcome` · `/trend` · `/cost-trend-series` · `/cost-by-feature` · `/token-summary` |
| Attribution | `/attribution-breakdown` · `/attribution-breakdown/batch` · `/attribution-trend` · `/chargeback` |
| Compliance | `/tag-compliance` · `/compliance` · `/compliance/batch` · `/agent-guardrail-coverage` · `/agent-gate` |
| Usage | `/model-usage` · `/model-distribution` · `/routing-distribution` · `/tier-auto-distribution` · `/compression-stats` |
| Tail risk | `/tail-risk` · `/runaway-sessions` · `/retry-sessions` · `/cost-histogram` |
| Agent ROI | `GET /agent-roi` · `GET /agent-roi/{agent_name}` · `POST /agent-roi/refresh` · `GET /agent-roi/refresh-status` |
| Ingestion | `POST /sync` · `GET /refresh-status` · `POST /tail-risk-sync` · `GET /tail-risk-sync-status` · `POST /ingest-checkpoint` · `GET /known-projects` · `GET /cached-batch` |

</details>

<details>
<summary><b>Action-Item Engine · <code>:8002/action-items</code></b></summary>
<br>

| Method | Path | Purpose |
|:--|:--|:--|
| `GET` | `/action-items` | List items (filter by project, status) |
| `GET` | `/action-items/{id}` | Item detail with evidence and payload |
| `GET` | `/action-items/history` | Lifecycle audit trail |
| `GET` | `/action-items/system-prompt` | Captured system prompt for a scope |
| `GET` | `/action-items/eval-check` | Eval-gate status |
| `POST` | `/action-items/{id}/trigger-eval` | Run the judge now |
| `POST` | `/action-items/{id}/apply` | Apply (`422` if the gate is not cleared) |
| `POST` | `/action-items/{id}/revert` | Roll back an applied item |
| `POST` | `/action-items/{id}/dismiss` · `/reopen` | Triage |

</details>

<details>
<summary><b>Control Plane · <code>:8003</code></b></summary>
<br>

| Resource | Endpoints |
|:--|:--|
| Projects | `GET /projects` · `POST /projects/upsert` · `GET /projects/{id}/feature-settings` · `POST /projects/{id}/virtual-keys` |
| Agents | `GET /agents` · `POST /agents/upsert` |
| Budgets | `POST /budgets` · `GET /budgets/versions` |
| Routing | `POST /routing-tables` · `GET /routing-tables/versions` · `POST /routing-tables/{version_id}/revert` |
| Levers | `POST /cache/toggle` · `POST /compression/toggle` · `POST /action-items/{id}/apply` · `POST /action-items/{id}/revert` |
| Discovery | `GET /discovery/agents` · `GET /discovery/pending` · `GET /discovery/fingerprints` · `POST /discovery/register` · `POST /discovery/review` |
| Playground | `GET /playground/workflows` · `POST /playground/workflows` · `DELETE /playground/workflows/{storage_id}` |

</details>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/divider-dark.svg">
  <img alt="" src=".github/assets/readme/divider-light.svg" width="100%">
</picture>

## ✦ Policy as code

Gateway decisions come from a single default-deny Rego policy
([`deploy/opa/policies/aep.rego`](deploy/opa/policies/aep.rego)). A call is allowed
only when **all four** checks pass:

| Check | Passes when |
|:--|:--|
| `not exceeds_hard_cap` | The estimated cost is within the project's (or default) `hard_cap_usd`. |
| `model_allowed` | The model is in the project's (or default) allow-list — or no model is set. |
| `tags_compliant` | Every tag in the project's `required_tags` is present. |
| `topic_allowed` | The call's `ae.usecase` is in the project's `allowed_topics`. |

The Control Plane pushes per-project overrides to OPA at `PUT /v1/data/aep/limits`.
Policy tests live in [`deploy/opa/tests`](deploy/opa/tests).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/divider-dark.svg">
  <img alt="" src=".github/assets/readme/divider-light.svg" width="100%">
</picture>

## ✦ Example agents

Seven runnable, multi-agent workloads designed to trigger the rule set — each with its
own README, workload runner and multi-agent patterns.

| Example | Framework | Domain |
|:--|:--|:--|
| [Insurance claims](examples/insurance-claims-agent-openai) | Raw `AsyncOpenAI` | FNOL intake, triage, coverage, fraud review |
| [Retail banking](examples/retail-banking-agent-openai) | Raw `AsyncOpenAI` | Banking operations |
| [Recruiting pipeline](examples/recruiting-pipeline-agent-openai) | Raw `AsyncOpenAI` | Candidate screening, three scenarios |
| [Manufacturing ops](examples/manufacturing-ops-agent-openai) | LangGraph | Incidents, inspection, downtime, maintenance |
| [Sales deal intel](examples/sales-deal-intel-agent-langchain) | LangChain | Deal research and qualification |
| [Patient care](examples/patient-care-agent-adk) | Google ADK | Fictional clinical workflows |
| [Trip concierge](examples/trip-concierge-agent-openai) | Raw `AsyncOpenAI`, **no SDK** | Proves zero-code agent discovery |

```bash
cd examples/insurance-claims-agent-openai
uv run python run_workload.py
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/divider-dark.svg">
  <img alt="" src=".github/assets/readme/divider-light.svg" width="100%">
</picture>

## ✦ Configuration

Templates: [`env.docker.example`](env.docker.example) (Docker),
[`.env.example`](.env.example) (local services), `apps/dashboard/.env.local` (UI).

<details open>
<summary><b>Core</b></summary>
<br>

| Variable | Used by | Description |
|:--|:--|:--|
| `LANGFUSE_PUBLIC_KEY` · `LANGFUSE_SECRET_KEY` · `LANGFUSE_HOST` | gateway, economics, AIE | Trace and evaluation backend |
| `DATABASE_URL` | all Python services | PostgreSQL DSN (defaults to the compose service) |
| `MIGRATION_DATABASE_URL` | control-plane | Direct, non-pooled DSN for Alembic |
| `DATABASE_POOLER_URL` | economics, AIE, control-plane | Optional PgBouncer DSN for serving pools only |
| `POSTGRES_USER` · `POSTGRES_PASSWORD` · `POSTGRES_DB` · `POSTGRES_PORT` | postgres | `POSTGRES_PASSWORD` is **required** |
| `LITELLM_URL` · `LITELLM_MASTER_KEY` | control-plane, AIE, compressor | Gateway location and admin key |
| `AEP_CONTROL_PLANE_KEY` | AIE | Service-to-service auth to the Control Plane |
| `OPA_URL` · `OPA_FAIL_CLOSED` | gateway | Policy sidecar and failure mode |
| `REDIS_URL` | gateway | Semantic cache and budget counters |

</details>

<details>
<summary><b>Action-Item Engine tuning</b></summary>
<br>

| Variable | Default | Effect |
|:--|:--:|:--|
| `AEP_EVAL_THRESHOLD` | `0.7` | Minimum judge score to apply an item |
| `AEP_EVAL_JUDGE_MODEL` | `tier-mid` | Model alias used as the judge |
| `RULE_EVAL_WINDOW_HOURS` | `24` | Look-back window for rules |
| `MIN_SAMPLE_SIZE` | `10` | Minimum observations before a rule may fire |
| `MIN_SAVINGS_USD_YR` | `120` | Savings floor for savings-driven rules (USD/yr) |
| `ACTIVE_PROJECT_IDS` · `ACTIVE_FEATURES` | *(all)* | Optional allow-lists |
| `AEP_AGENT_DISCOVERY_INTERVAL_MINUTES` | `60` | Discovery cadence |

</details>

<details>
<summary><b>Dashboard</b></summary>
<br>

| Variable | Description |
|:--|:--|
| `AEP_API_KEY` · `AEP_MASTER_KEY` | Dashboard → services auth |
| `NEURO_DATABASE_URL` · `NEURO_USERS_TABLE` | Login user store (`app_user`) |
| `AUTH_SESSION_SECRET` | HMAC secret for the session cookie |
| `AMS_SAMPLE_WORKSPACE` · `AMS_SAMPLE_WORKSPACE_PASSWORD` | Built-in sample sign-in |
| `KNOWN_PROJECTS` · `KNOWN_FEATURES` | Filter dropdown values |
| `PROXY_UPSTREAM_TIMEOUT_MS` | API-proxy upstream timeout (default 15000) |

</details>

`bash scripts/sync-env-example.sh` verifies that `env.docker.example` covers every
variable referenced in `docker-compose.yml`.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/divider-dark.svg">
  <img alt="" src=".github/assets/readme/divider-light.svg" width="100%">
</picture>

## ✦ Development

### Test

The same commands CI runs:

```bash
# Python services — repeat for: economics · action-item-engine · control-plane · compressor
uv run --directory services/economics --frozen --extra dev pytest -q

# SDK and contracts
uv run --directory packages/ae-sdk       --frozen --extra dev pytest tests/unit -v
uv run --directory packages/ae-contracts --frozen --extra dev pytest -q

# Dashboard
cd apps/dashboard
pnpm run test:run      # ⚠️ not `pnpm test --run` — pnpm swallows the flag
pnpm lint && pnpm build
```

### Change model pricing

```bash
$EDITOR packages/ae-contracts/ae_contracts/pricing.py   # 1. the only place prices are authored
python scripts/sync_contracts.py                        # 2. regenerate committed artifacts
python scripts/sync_contracts.py --check                # 3. what CI runs — fails on drift
```

### Migrate the database

```bash
uv run --directory services/control-plane alembic -c migrations/alembic.ini upgrade head
```

### Data utilities

| Script | Purpose |
|:--|:--|
| `uv run scripts/clear_db.py --dry-run` | Preview truncating AMS data tables (keeps the ingestion checkpoint) |
| `python scripts/seed_aep_internal_project.py` | Seed the internal sample project |
| `python scripts/reeval_action_items.py` | Re-run evaluations for existing items |
| `bash scripts/sync-env-example.sh` | Keep the Docker env template in sync |

### Continuous integration & delivery

| Pipeline | Trigger | Does |
|:--|:--|:--|
| [GitHub Actions · `ci.yml`](.github/workflows/ci.yml) | Pull requests to `release/production` | Contract-drift check → every Python service suite → dashboard tests |
| [Azure Pipelines · `azure-pipelines.yml`](azure-pipelines.yml) | Pushes to `release/production` | Tests, then an HMAC-signed call to the deploy-bridge Azure Function, which runs `deploy.sh` on the VM (rebuild, `docker compose up`, `alembic upgrade head`) |

Deployment never runs from GitHub Actions — it is always webhook → Azure Function → VM.

<details>
<summary><b>Windows and corporate-network notes</b></summary>
<br>

- **PowerShell 5.1** has no `&&` or `||` — chain commands with `;` or `if ($?) { … }`.
- **TLS-inspecting proxies (e.g. Zscaler):** Python services trust the OS certificate
  store through [`truststore`](https://pypi.org/project/truststore/), falling back to
  the default bundle.
- **asyncpg on Windows:** Economics and the Alembic environment switch to
  `WindowsSelectorEventLoopPolicy` to avoid an SSL deadlock on the Proactor loop.
- `scripts/restore-sample-auth-files.ps1` restores the dashboard's sample-auth files
  (a `.sh` twin exists for macOS and Linux).

</details>

<details>
<summary><b>Silent-breakage traps worth knowing</b></summary>
<br>

- **FastAPI route order is a contract.** Literal routes must precede parameterized
  siblings (`/eval-check`, `/history` and `/system-prompt` before `/{item_id}`).
- **Economics has two pools.** Never run refresh, sync or tail-risk cycles on the
  serving pool.
- **Checkpoint floor.** Every read-model query floors its window with
  `ingest_checkpoint` or carries `# checkpoint-exempt: <reason>`; a structural test
  enforces it.
- **Compressor ratio is a string** (`"2.0x"`) — compute the ratio yourself.
- **Generated files** (`lib/generated/*`, `_pricing_generated.py`) are never
  hand-edited.

The full list lives in [`CLAUDE.md`](CLAUDE.md).

</details>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/divider-dark.svg">
  <img alt="" src=".github/assets/readme/divider-light.svg" width="100%">
</picture>

## ✦ Deployment

| Target | Location | Status |
|:--|:--|:--|
| 🐳 **Docker Compose** | [`docker-compose.yml`](docker-compose.yml) | Primary self-hosted path |
| ☁️ **Azure VM** | [`deploy/vm`](deploy/vm) · [`deploy/infra`](deploy/infra) · [`deploy/functions`](deploy/functions) | Historical production path: push webhook → Azure Function → `deploy.sh` |
| 🧱 **Terraform · Azure** | [`deploy/terraform/azure`](deploy/terraform/azure) | Parked, fully containerized reference architecture |
| 🧱 **Terraform · AWS · GCP · OCI** | [`deploy/terraform`](deploy/terraform) | Designed, not yet validated |

PostgreSQL is plain, provider-neutral PostgreSQL — the same `DATABASE_URL` contract
works against any host. Run `terraform init && terraform validate` before using any
Terraform root.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/divider-dark.svg">
  <img alt="" src=".github/assets/readme/divider-light.svg" width="100%">
</picture>

## ✦ Project structure

```text
.
├── apps/
│   └── dashboard/                Next.js 15 · app/ routes · features/ logic · __tests__/
├── packages/
│   ├── ae-sdk/                   Python SDK `ae` and CLI `aep`
│   └── ae-contracts/             Rate card + codegen (single source of truth)
├── services/
│   ├── gateway/                  LiteLLM proxy · hooks/ · routers/ · proxy configs
│   ├── economics/                domains/ (8 slices) · read model · ingestion
│   ├── action-item-engine/       rules/ (13) · domains/eval_gate · discovery/ · scheduler
│   ├── control-plane/            routers/ · models/ · migrations/ (Alembic)
│   └── compressor/               LLMLingua-2 sidecar
├── examples/                     7 industry agents + framework guides
├── deploy/                       opa/ · terraform/ · infra/ · vm/ · functions/
├── scripts/                      up.sh · sync_contracts.py · seeding · data tools
├── docker-compose.yml
├── dev.sh                        Local process manager
└── pyproject.toml                uv workspace root
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/divider-dark.svg">
  <img alt="" src=".github/assets/readme/divider-light.svg" width="100%">
</picture>

## ✦ Security & known limitations

AMS is pre-1.0 (`v0.1.0`). Read this before running it with real data.

> [!WARNING]
> **Tenant isolation is not enforced by the database.** Row-level security exists
> but is inert. Every project-scoped query filters by project explicitly — do not rely
> on PostgreSQL to isolate tenants.

> [!CAUTION]
> **Prompts are not redacted.** Prompt and completion content reaches Langfuse as-is.
> Do not send regulated or sensitive data until redaction is in place.

| Area | Current state | Direction |
|:--|:--|:--|
| Tenant isolation | Explicit per-query filtering | Enforced row-level security |
| PII | Sent to Langfuse unredacted | Redaction before export |
| Advisory rules | Five rules lack replay-based evals | Real replay evaluations |
| Trace scans | ~1,000 traces per Langfuse scan | — |
| Cloud IaC | AWS / GCP / OCI unvalidated | Validate with `plan` / `apply` |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/divider-dark.svg">
  <img alt="" src=".github/assets/readme/divider-light.svg" width="100%">
</picture>

## ✦ FAQ

<details>
<summary><b>Do I have to use the SDK?</b></summary>
<br>
No. Swapping your client's base URL to the gateway is enough for cost tracking,
policy and automatic agent discovery. The SDK adds precise six-tag attribution,
guardrails, retry detection and outcomes.
</details>

<details>
<summary><b>Which models and providers are supported?</b></summary>
<br>
Anything LiteLLM can route to. The SDK treats the model name as an opaque string,
and the Action-Item Engine reads tiers and prices from the gateway's model registry
(<code>tier_name: high | mid | low</code>), so it is not tied to one provider.
</details>

<details>
<summary><b>Can AMS make my agents worse?</b></summary>
<br>
That is exactly what the eval gate prevents. Levers that change output require a fresh
judge score ≥ 0.7 before apply, every change is revertible, and post-apply verification
flags regressions in cost.
</details>

<details>
<summary><b>What happens if an AMS component goes down?</b></summary>
<br>
Your traffic keeps flowing. The platform is fail-open by design: OPA outages allow
calls (unless configured to fail closed), timeouts serve stale cache, and rule
failures never stop the scheduler.
</details>

<details>
<summary><b>Why Langfuse instead of my own tracing stack?</b></summary>
<br>
Langfuse is the single source of truth for traces, scores and evaluations; the
Economics service mirrors what it needs into PostgreSQL for fast, indexed queries.
</details>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/divider-dark.svg">
  <img alt="" src=".github/assets/readme/divider-light.svg" width="100%">
</picture>

## ✦ Contributing

1. Branch from `main`.
2. Treat tests as the specification — add or update them with every change.
3. Run the relevant suites and `pnpm lint` before opening a pull request.
4. Keep the invariants:
   - eval-gate every quality-affecting lever
   - never rename the six tags
   - route all gateway configuration through the Control Plane
   - keep the SDK free of heavy dependencies and network calls on the hot path

## ✦ License

This repository does not include a license file yet. Until one is added, no
open-source license is granted — please contact the maintainers before reusing the code.

<br>

<p align="center">
  <sub><b>AMS — Agent Economics Platform</b></sub><br>
  <sub>For teams who run AI agents at scale and want to know exactly what they're paying for.</sub>
</p>
