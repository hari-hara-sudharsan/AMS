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
  <b><a href="#-why-ams">Why</a></b> ·
  <b><a href="#-how-it-works">How it works</a></b> ·
  <b><a href="#-tech-stack">Tech stack</a></b> ·
  <b><a href="#-setup">Setup</a></b> ·
  <b><a href="#-instrument-your-agents">SDK</a></b> ·
  <b><a href="#-architecture">Architecture</a></b> ·
  <b><a href="#-development">Develop</a></b>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/readme/stats-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset=".github/assets/readme/stats-light.svg">
  <img alt="13 optimization rules · 40 metrics endpoints · 6 canonical tags · 6 gateway hooks · 5 backend services · 4 cloud targets" src=".github/assets/readme/stats-light.svg" width="100%">
</picture>

## ✦ Why AMS

AI agents are production software, but their bills still behave like research spend.
Costs spread across models, teams and features, and one runaway retry loop can burn a
week's budget overnight. A spend dashboard tells you **what happened**, not **what to
do** or whether doing it is **safe**.

> [!IMPORTANT]
> **Visibility is not the product. Safe action is.** Every insight in AMS ends in a
> quantified, quality-checked change you can apply — and revert — with one click.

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

## ✦ Tech stack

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
metric comes from one seeded daily ledger per project, so totals, trends, breakdowns
and percentiles agree across every page and time window. The numbers stay stable
between reloads. Requests are answered in the Edge middleware without touching any
backend, so pages load in milliseconds. The action-item lifecycle is stateful:
trigger the eval → apply → revert, all enforced by the same `422` eval-gate rule as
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

### B · Full stack with Docker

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

### C · Local services

```bash
uv sync                                   # install the Python workspace
docker compose up -d postgres             # or point DATABASE_URL at any PostgreSQL
cp .env.example services/gateway/.env     # fill in keys
./dev.sh start                            # economics · aie · control-plane · compressor · dashboard
./dev.sh status | logs <svc> | stop
```

Starting `control-plane` applies database migrations automatically.

## ✦ Instrument your agents

**Rung 0 — no code.** Point your client at the gateway; untagged agents are discovered
and tagged automatically.

```bash
export OPENAI_BASE_URL=http://<your-gateway>:4000
export OPENAI_API_KEY=<your-virtual-key>
```

**Rung 1–2 — the `ae` SDK** for exact attribution, guardrails and outcomes. It has no
heavy dependencies and makes no network calls on the hot path.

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

## ✦ Optimization rules

| Lever | Rules |
|:--|:--|
| 🧠 Model & reasoning | `model_downgrade` 🟡 · `reasoning_effort_tuning` ⚪ · `verbose_output_detection` ⚪ |
| ✂️ Prompt & caching | `prompt_compress` 🟡 · `enable_cache` 🟢 · `cache_drift` 🟡 |
| 📦 Workload & tail risk | `batch_candidate` 🟢 · `runaway_risk` 🟢 |
| 🕸️ Multi-agent | `multi_agent_context_optimization` ⚪ · `multi_agent_orchestration_optimization` ⚪ · `swarm_duplicate_work_detection` ⚪ |
| 🛡️ Governance | `governance_gap` 🟢 · `untagged_spend` 🟢 |

<sub>🟡 must clear the eval gate · 🟢 does not change model behaviour · ⚪ advisory</sub>

## ✦ The eval gate

No cost lever that can change model output ships without a quality check.
`POST /action-items/{id}/apply` returns **`422`** unless a fresh Langfuse score
`aep-eval-{id}` ≥ `AEP_EVAL_THRESHOLD` (default **0.7**) exists. The gateway separately
requires eval-cleared flags before it enables compression or caching. Every apply can
be reverted, and post-apply verification records regressions instead of hiding them.

## ✦ Architecture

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

## ✦ Configuration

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
| `AUTH_SESSION_SECRET` · `PROXY_UPSTREAM_TIMEOUT_MS` | Dashboard session + proxy timeout |

## ✦ Development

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
