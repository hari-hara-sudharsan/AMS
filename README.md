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
  <a href="#-setup"><img alt="Setup" src="https://img.shields.io/badge/Setup-5_min-8B5CF6?style=for-the-badge&labelColor=12141E"></a>
  <a href="#-instrument-your-agents"><img alt="SDK" src="https://img.shields.io/badge/SDK-ae_·_Python_3.10+-22D3EE?style=for-the-badge&labelColor=12141E"></a>
  <a href="#-optimization-rules"><img alt="Rules" src="https://img.shields.io/badge/Optimization_rules-13-34D399?style=for-the-badge&labelColor=12141E"></a>
  <a href="#-the-eval-gate"><img alt="Eval gate" src="https://img.shields.io/badge/Eval_gate-≥_0.7-FBBF24?style=for-the-badge&labelColor=12141E"></a>
</p>

<p align="center">
  <b><a href="#-executive-summary">Summary</a></b> ·
  <b><a href="#-how-it-works">How it works</a></b> ·
  <b><a href="#-optimization-rules">Rules</a></b> ·
  <b><a href="#-the-eval-gate">Eval gate</a></b> ·
  <b><a href="#-the-dashboard">Dashboard</a></b> ·
  <b><a href="#-architecture">Architecture</a></b> ·
  <b><a href="#-setup">Setup</a></b> ·
  <b><a href="#-roadmap">Roadmap</a></b>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/stats-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset=".github/assets/readme/stats-light.svg">
  <img alt="13 optimization rules · 40 metrics endpoints · 6 canonical tags · 6 gateway hooks · 5 backend services · 4 cloud targets" src=".github/assets/readme/stats-light.svg" width="100%">
</picture>

## ✦ Executive summary

AI agents are now production software, but their bills still behave like research
spend. **AMS turns agent cost into a managed number.** It attributes every dollar, finds
the savings, and applies them only after proving quality did not drop.

<table>
  <tr>
    <td width="33%" valign="top">
      <h3>💸 See every dollar</h3>
      Every LLM call is tagged by project, team, feature, use case and agent, then
      rolled up into chargeback, trends and tail-risk views that finance can act on.
    </td>
    <td width="33%" valign="top">
      <h3>✂️ Cut it safely</h3>
      13 detection rules run on a schedule and turn waste into ranked action items,
      each with an <b>annual saving</b>, its evidence and a ready-to-apply change.
    </td>
    <td width="33%" valign="top">
      <h3>🛡️ Prove it didn't get worse</h3>
      Any change that could alter model output must pass an LLM-as-judge eval
      (score ≥ 0.7) before it ships. Every change can be reverted with one click.
    </td>
  </tr>
</table>

| The problem today | What AMS does |
|:--|:--|
| 🌫️ Spend is spread across models, teams and vendors with no owner | **Six-tag attribution** on every call, with chargeback by team, feature and agent |
| 🔥 One runaway retry loop can burn a week's budget overnight | **Tail-risk detection** and per-task guardrails that cap cost and iterations |
| 📊 Dashboards show *what happened*, not *what to do* | **Action items** with a dollar value, evidence and a one-click apply |
| ⚠️ Cost cuts quietly degrade answer quality | **Eval gate**: no quality-affecting change ships without a passing score |
| 🧩 Adoption needs code changes across every team | **Five-minute start**: swap a base URL; the SDK is optional |

> [!IMPORTANT]
> **Visibility is not the product. Safe action is.** Every insight in AMS ends in a
> quantified, quality-checked change you can apply, and revert, with one click.

## ✦ How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/loop-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset=".github/assets/readme/loop-light.svg">
  <img alt="Monitor → Optimize → Improve: a closed loop where measured savings feed the next cycle" src=".github/assets/readme/loop-light.svg" width="100%">
</picture>

| Step | What happens |
|:--|:--|
| **01 · Monitor** | Every LLM call goes through a LiteLLM gateway that checks policy, stamps six canonical tags and traces to Langfuse. **Economics** mirrors traces into PostgreSQL and serves 40 cost endpoints (attribution, chargeback, tail risk, model mix, ROI). |
| **02 · Optimize** | The **Action-Item Engine** runs 13 detection rules on a schedule. Each finding becomes an action item with an annual saving, a `quality_risk` rating, evidence and a ready-to-apply payload. |
| **03 · Improve** | Quality-affecting items must pass an **LLM-as-judge** eval before apply. The **Control Plane** pushes the change to the gateway, and a verification job compares cost before vs after. |

## ✦ Optimization rules

Thirteen rules grouped into five levers. Each rule is marked by how much care it needs
before it reaches production.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/rules-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset=".github/assets/readme/rules-light.svg">
  <img alt="13 optimization rules in five levers — Model and reasoning, Prompt and caching, Workload and tail risk, Multi-agent, Governance — each marked eval-gated, safe or advisory" src=".github/assets/readme/rules-light.svg" width="100%">
</picture>

<details open>
<summary><b>Rule reference: what each rule detects and what it changes</b></summary>
<br>

| | Rule | Fires when | What AMS proposes | Safety |
|:-:|:--|:--|:--|:-:|
| 🧠 | `model_downgrade` | A frontier model handles more than half of a feature's calls | Route the feature to a cheaper model tier | 🟡 Eval-gated |
| 🧠 | `reasoning_effort_tuning` | Reasoning tokens make up more than half of output | Lower the reasoning effort setting | ⚪ Advisory |
| 🧠 | `verbose_output_detection` | JSON replies come wrapped in prose (over 20% preamble) | Tighten the output format instructions | ⚪ Advisory |
| ✂️ | `prompt_compress` | Prompts average over 1,500 tokens at over 100 calls a day | Enable LLMLingua-2 compression on the route | 🟡 Eval-gated |
| ✂️ | `enable_cache` | Many repeated intents but a low cache hit rate | Turn on the semantic cache (similarity 0.92) | 🟢 Safe |
| ✂️ | `cache_drift` | Cached answers score lower than fresh ones | Raise the cache similarity threshold | 🟡 Eval-gated |
| 📦 | `batch_candidate` | A high-volume use case has no real-time SLA and looks batchable | Move it to the discounted Batch API | 🟢 Safe |
| 📦 | `runaway_risk` | Cost or iteration tails are extreme (p99 vs median) | Set a daily budget at 1.5 × p99 cost | 🟢 Safe |
| 🕸️ | `multi_agent_context_optimization` | Context grows more than 1.5 × per sub-agent hop | Trim or summarize hand-off context | ⚪ Advisory |
| 🕸️ | `multi_agent_orchestration_optimization` | Over half of the parent's context is copied into each child | Pass children only what they need | ⚪ Advisory |
| 🕸️ | `swarm_duplicate_work_detection` | Sibling agents return near-duplicate work | De-duplicate or merge sibling tasks | ⚪ Advisory |
| 🛡️ | `governance_gap` | Calls are missing required attribution tags | Block untagged traffic at the gateway | 🟢 Safe |
| 🛡️ | `untagged_spend` | Too much of a project's cost cannot be attributed | Flag the spend for investigation | ⚪ Advisory |

<sub>🟡 must pass the eval gate before apply · 🟢 config change that does not alter model output · ⚪ recommendation for a human to review</sub>

</details>

> [!TIP]
> **Every action item carries its own business case:** the estimated annual saving, the
> traces that triggered it, the exact config it will push, and a quality rating. Teams
> review value and risk side by side before anything changes.

## ✦ The eval gate

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/evalgate-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset=".github/assets/readme/evalgate-light.svg">
  <img alt="Eval gate: detect, evaluate, gate at score 0.7, apply, verify. Failing items are blocked with HTTP 422, and every apply can be reverted." src=".github/assets/readme/evalgate-light.svg" width="100%">
</picture>

No cost lever that can change model output ships without a quality check. This is the
platform's golden rule, and it is enforced in code rather than by process.

| Guarantee | How it is enforced |
|:--|:--|
| 🔒 **Blocked until proven** | `POST /action-items/{id}/apply` returns **`422`** unless a fresh Langfuse score `aep-eval-{id}` ≥ `AEP_EVAL_THRESHOLD` (default **0.7**) exists |
| 🧪 **Judged on real traffic** | The eval samples recent production traces for the affected feature and scores the candidate change with an LLM-as-judge |
| 🚦 **Double-checked at the gateway** | The gateway separately requires eval-cleared flags before it enables compression or caching |
| ↩️ **Always reversible** | Every apply can be reverted, and post-apply verification records regressions instead of hiding them |

## ✦ The dashboard

One web app for every stakeholder, from the CFO's spend view to the engineer's prompt
playground.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/modules-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset=".github/assets/readme/modules-light.svg">
  <img alt="Eight dashboard modules: Overview, Attribution, Tail Risk, Optimize, Eval Scores, Agents, Playground, Governance" src=".github/assets/readme/modules-light.svg" width="100%">
</picture>

| Who | Starts at | Question it answers |
|:--|:--|:--|
| 👔 **Leadership** | Overview · Governance | *What do our agents cost, is it trending the right way, and are we in control?* |
| 💼 **Finance / FinOps** | Attribution | *Which team, product and agent owns each dollar?* |
| 🛠️ **Engineering** | Optimize · Playground | *Which changes save the most, and what do they do to quality?* |
| 🧪 **Quality / Risk** | Eval Scores · Tail Risk | *Did this change pass, and where are the cost outliers?* |
| 🧭 **Platform** | Agents | *Which agents are running, and are they all registered and tagged?* |

<p align="center">
  <img alt="AMS dashboard sign-in screen" src=".github/assets/readme/dashboard-login.png" width="85%">
</p>

## ✦ Architecture

```mermaid
flowchart LR
    A["🤖 Your agents<br/><sub>OpenAI SDK · ae SDK</sub>"] -->|LLM calls| G["🚪 Gateway<br/><sub>LiteLLM · 6 hooks</sub>"]
    G --> P["☁️ LLM providers"]
    G -. traces .-> L["📈 Langfuse<br/><sub>traces · scores</sub>"]
    G <--> O["⚖️ OPA policy"]
    G <--> V["⚡ Valkey<br/><sub>semantic cache</sub>"]
    G <--> C["✂️ Compressor<br/><sub>LLMLingua-2</sub>"]
    L --> E["💰 Economics<br/><sub>40 cost endpoints</sub>"]
    E --> DB[("🐘 PostgreSQL")]
    L --> AIE["🎯 Action-Item Engine<br/><sub>13 rules · eval gate</sub>"]
    AIE --> DB
    AIE -->|approved change| CP["🎛️ Control Plane<br/><sub>sole config writer</sub>"]
    CP -->|push config| G
    CP --> DB
    D["🖥️ Dashboard<br/><sub>Next.js 15</sub>"] --> E
    D --> AIE
    D --> CP
```

Every request passes six gateway hooks before it reaches a model provider:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/hooks-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset=".github/assets/readme/hooks-light.svg">
  <img alt="A request passes six gateway hooks — OPA policy, cache control, model override, agent registration, route quality gate, compression — before reaching the LLM provider." src=".github/assets/readme/hooks-light.svg" width="100%">
</picture>

| Component | Path | Port | Responsibility |
|:--|:--|:-:|:--|
| SDK | `packages/ae-sdk` | — | Tagging, instrumentation, guardrails, retry/loop detection |
| Contracts | `packages/ae-contracts` | — | Model rate card, rendered by codegen into each consumer |
| Gateway | `services/gateway` | 4000 | LiteLLM proxy, six-hook chain |
| Economics | `services/economics` | 8001 | Langfuse ingestion, read model, `/metrics/*` |
| Action-Item Engine | `services/action-item-engine` | 8002 | Rules, scheduler, eval gate, agent discovery |
| Control Plane | `services/control-plane` | 8003 | Sole gateway-config writer and Alembic runner |
| Compressor | `services/compressor` | 8004 | LLMLingua-2 `POST /compress` |
| Dashboard | `apps/dashboard` | 3000 | Next.js UI + API proxy (`app/` routes, `features/` logic) |
| Policy | `deploy/opa` | 8181 | Default-deny Rego policy |

Every service publishes interactive OpenAPI docs at `GET /docs`.

## ✦ Tech stack

<p>
  <img alt="Next.js" src="https://img.shields.io/badge/Next.js_15-000000?style=flat-square&logo=nextdotjs&logoColor=white">
  <img alt="React" src="https://img.shields.io/badge/React_18-20232A?style=flat-square&logo=react&logoColor=61DAFB">
  <img alt="TypeScript" src="https://img.shields.io/badge/TypeScript-3178C6?style=flat-square&logo=typescript&logoColor=white">
  <img alt="Tailwind CSS" src="https://img.shields.io/badge/Tailwind_CSS-0F172A?style=flat-square&logo=tailwindcss&logoColor=38BDF8">
  <img alt="Python" src="https://img.shields.io/badge/Python_3.10+-3776AB?style=flat-square&logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white">
  <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL_17-4169E1?style=flat-square&logo=postgresql&logoColor=white">
  <img alt="Valkey / Redis" src="https://img.shields.io/badge/Valkey_/_Redis-DC382D?style=flat-square&logo=redis&logoColor=white">
  <img alt="Open Policy Agent" src="https://img.shields.io/badge/OPA-7D9199?style=flat-square&logo=openpolicyagent&logoColor=white">
  <img alt="Docker" src="https://img.shields.io/badge/Docker_Compose-2496ED?style=flat-square&logo=docker&logoColor=white">
  <img alt="Terraform" src="https://img.shields.io/badge/Terraform-844FBA?style=flat-square&logo=terraform&logoColor=white">
</p>

| Layer | Technology |
|:--|:--|
| **Dashboard** | Next.js 15 (App Router) · React 18 · TypeScript · Tailwind CSS · Recharts · Vitest |
| **Backend services** | Python 3.10+ · FastAPI · SQLAlchemy + asyncpg · Alembic · APScheduler |
| **Gateway** | LiteLLM proxy with a six-hook callback chain · LLMLingua-2 compressor sidecar |
| **Data** | PostgreSQL 17 (control state + read model) · Valkey/Redis (semantic cache, router state) |
| **Observability & evals** | Langfuse (traces, scores, LLM-as-judge results) |
| **Policy** | Open Policy Agent (default-deny Rego) |
| **Tooling** | `uv` workspace (Python) · `pnpm` (dashboard) · Docker Compose · Terraform (AWS / Azure / GCP / OCI) · GitHub Actions + Azure Pipelines |

## ✦ Setup

| Path | Best for | You need |
|:--|:--|:--|
| **A · Simulation mode** | Demos, UI work, a first look | Node.js 22, pnpm |
| **B · Full stack (Docker)** | End-to-end evaluation | Docker, Langfuse keys, a LiteLLM gateway |
| **C · Local services** | Backend development | Python 3.10+, `uv`, PostgreSQL |

### A · Simulation mode (no backend required)

The dashboard ships with a built-in simulation layer that serves realistic data for
three sample projects: `claims-intake`, `retail-banking` and `patient-care`. Every
metric comes from one seeded daily ledger per project, so totals, trends and breakdowns
agree across every page and time window. The action-item lifecycle is stateful
(run eval → apply → revert) and enforced by the same `422` eval-gate rule as
production.

```bash
cd apps/dashboard
pnpm install
```

```ini
# apps/dashboard/.env.local
AMS_SAMPLE_WORKSPACE=true
AMS_SAMPLE_WORKSPACE_PASSWORD=<choose-a-password>
AMS_SIMULATION_MODE=true
```

```bash
pnpm dev     # → http://localhost:3000 · sign in as admin@example.com
```

Set `AMS_SIMULATION_MODE=false` (or remove it) to use real backend services instead.

<details>
<summary><b>B · Full stack with Docker</b></summary>
<br>

```bash
cp env.docker.example .env
#   Required: POSTGRES_PASSWORD
#   Then:     LANGFUSE_PUBLIC_KEY · LANGFUSE_SECRET_KEY · LANGFUSE_HOST
#             LITELLM_URL · LITELLM_MASTER_KEY · AEP_CONTROL_PLANE_KEY
bash scripts/up.sh                # build, start, wait until healthy

# Create your first dashboard login
docker compose exec -T postgres psql -U aep -d aep \
  -v email='you@example.com' -v password='<your-password>' \
  -f - < scripts/seed_local_auth_user.sql
```

Open **http://localhost:3002** (`DASHBOARD_HOST_PORT` to change). The gateway (`:4000`)
runs on its own host and is reached through `LITELLM_URL`.

</details>

<details>
<summary><b>C · Local services</b></summary>
<br>

```bash
uv sync                                   # install the Python workspace
docker compose up -d postgres             # or point DATABASE_URL at any PostgreSQL
cp .env.example services/gateway/.env     # fill in keys
./dev.sh start                            # economics · aie · control-plane · compressor · dashboard
./dev.sh status | logs <svc> | stop
```

Starting `control-plane` applies database migrations automatically.

</details>

## ✦ Instrument your agents

| Rung | Effort | What you get |
|:--|:--|:--|
| **0 · Base-URL swap** | No code change | Cost per call, automatic agent discovery and tagging |
| **1 · `ae` SDK** | A few lines | Exact six-tag attribution and outcome scores |
| **2 · Guardrails** | One config object | Per-task cost and iteration caps that abort runaways |

**Rung 0 — no code.** Point your client at the gateway.

```bash
export OPENAI_BASE_URL=http://<your-gateway>:4000
export OPENAI_API_KEY=<your-virtual-key>
```

**Rungs 1–2 — the `ae` SDK.** No heavy dependencies and no network calls on the hot path.

```python
import ae, openai
from ae import GuardrailConfig

ae.init(project="claims-intake", env="prod", api_key="<virtual-key>",
        gateway_url="http://<your-gateway>:4000", default_tags={"team": "claims-ops"})
client = ae.instrument(openai.AsyncOpenAI())   # construct clients AFTER ae.init()

async def triage(claim: str) -> str:
    guard = GuardrailConfig(max_cost_usd=0.50, max_iterations=5, on_breach="abort")
    async with ae.task(feature="claim-triage", usecase="severity-triage",
                       agent="triage-assessor", guardrail=guard) as t:
        reply = await client.chat.completions.create(
            model="tier-auto", messages=[{"role": "user", "content": claim}])
        t.set_outcome("success", score=1.0)
        return reply.choices[0].message.content
```

**Six canonical tags** (never rename): `ae.project` · `ae.environment` · `ae.team` ·
`ae.feature` · `ae.usecase` · `ae.agent_name`. CLI checks: `aep doctor`, `aep verify --task`.

## ✦ Roadmap

| Status | Capability |
|:-:|:--|
| ✅ | Six-tag cost attribution, chargeback and trends |
| ✅ | Tail-risk and runaway-session detection |
| ✅ | 13 optimization rules with annual savings estimates |
| ✅ | Eval-gated apply, one-click revert and post-apply verification |
| ✅ | Zero-SDK agent discovery and the agent registry |
| ✅ | Simulation mode for demos without a backend |
| 🔜 | Governance readiness score and the six decay forces |
| 🔜 | FinOps deploy checklist and guardrail coverage by team |
| 🔜 | A/B experiments for cost levers on live traffic |
| 🔜 | Team cost-per-outcome OKRs with finance integration |
| 🔜 | Enforced tenant isolation (row-level security) and PII redaction |

<details>
<summary><b>Configuration</b></summary>
<br>

Templates: `env.docker.example` (Docker), `.env.example` (local services),
`apps/dashboard/.env.local` (UI).

| Variable | Purpose |
|:--|:--|
| `LANGFUSE_PUBLIC_KEY` · `LANGFUSE_SECRET_KEY` · `LANGFUSE_HOST` | Trace and eval backend |
| `DATABASE_URL` · `MIGRATION_DATABASE_URL` · `POSTGRES_PASSWORD` | PostgreSQL |
| `LITELLM_URL` · `LITELLM_MASTER_KEY` · `AEP_CONTROL_PLANE_KEY` | Gateway + service auth |
| `AEP_EVAL_THRESHOLD` · `RULE_EVAL_WINDOW_HOURS` · `MIN_SAMPLE_SIZE` | Action-Item Engine tuning |
| `AMS_SIMULATION_MODE` | Dashboard serves built-in simulated data |
| `AMS_SAMPLE_WORKSPACE` · `AMS_SAMPLE_WORKSPACE_PASSWORD` | Built-in sample sign-in |
| `NEXT_PUBLIC_LANGFUSE_URL` | Langfuse UI for eval links (defaults to the dashboard's `/scores` page) |
| `AUTH_SESSION_SECRET` · `PROXY_UPSTREAM_TIMEOUT_MS` | Dashboard session + proxy timeout |

</details>

<details>
<summary><b>Development</b></summary>
<br>

```bash
# Python services — repeat for economics · action-item-engine · control-plane · compressor
uv run --directory services/economics --frozen --extra dev pytest -q
uv run --directory packages/ae-sdk --frozen --extra dev pytest tests/unit -v

# Dashboard
cd apps/dashboard
pnpm run test:run          # not `pnpm test --run` — pnpm swallows the flag
pnpm lint && pnpm build

# Model pricing: edit once, regenerate, verify
python scripts/sync_contracts.py && python scripts/sync_contracts.py --check
```

CI (`.github/workflows/ci.yml`) runs these suites on PRs to `release/production`.
Deployment goes push webhook → Azure Function → VM (`deploy/vm/deploy.sh`), never through
GitHub Actions. Contributor rules and silent-breakage traps live in [`CLAUDE.md`](CLAUDE.md).

</details>

## ✦ Known limitations

> [!WARNING]
> AMS is pre-1.0. **Tenant isolation is not enforced by the database** (row-level
> security is inert), and **prompts reach Langfuse unredacted**. Do not send regulated
> data until both are addressed.

## ✦ License

No license file yet. Until one is added, no open-source license is granted. Contact the
maintainers before reusing the code.

<p align="center">
  <sub><b>AMS — Agent Economics Platform</b> · know exactly what your AI agents cost.</sub>
</p>
