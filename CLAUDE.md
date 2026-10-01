# AEP — Agent Brain

Agent Economics Platform: a standalone, multi-tenant **LLM FinOps** platform on a **MONITOR → OPTIMIZE → IMPROVE** loop. Add a thin SDK (or swap a base URL) and gain cost attribution, budget enforcement, tail-risk control, optimization engines, and a closed-loop action-item system. Monorepo, three layers **SDK → Services → Dashboard**; one `uv` workspace (root `pyproject.toml` + shared `uv.lock`) for Python, `pnpm` for the dashboard. **Core value:** quantified, quality-safe, one-click optimization actions — not just spend dashboards.

## Read this first

**This file is the only prose documentation in the repo.** The `knowledge/`,
`docs/`, `.planning/`, `examples/`, `services/docs/` and
`.github/instructions/` trees were deliberately removed — the code and its tests
are the source of truth. Read the code; the tests describe intended behaviour.

Verification entry points (these are what CI runs, so they are always current):

| Want to know | Read / run |
|---|---|
| What an endpoint returns | the service's `domains/*/router.py` + its `tests/` |
| Whether a change is safe | `uv run --directory services/<svc> --frozen --extra dev pytest -q` |
| Dashboard behaviour | `apps/dashboard/__tests__/` (26 files) — `pnpm run test:run` |
| The live HTTP surface | `main.app.openapi()`, or `GET /docs` on a running service |

## Repo map

| Path | What |
|---|---|
| `packages/ae-sdk` | SDK. pip name `ae`, CLI `aep`. Tags + instrumentation + guardrails |
| `packages/ae-contracts` | **Authoring** source of truth for facts duplicated across services. Currently the model rate card. Imported by codegen/tests only — **never at service runtime** (each service's Docker context is its own dir), so it renders committed artifacts into each consumer instead. Edit `ae_contracts/pricing.py` then `python scripts/sync_contracts.py` |
| `services/gateway` | LiteLLM proxy (:4000). **6-hook callback chain** (opa → cache_control → model_override → agent_registration → route_quality_gate → compression). Remote VM by default; reach via `LITELLM_URL` |
| `services/economics` | :8001. Cost metrics AN-01..04; 40 `/metrics/*`; Langfuse fetchers + Postgres read-model. **Endpoints live in `domains/<x>/router.py`** (8 feature slices); `routers/metrics.py` is a thin aggregator that owns the `/metrics` prefix. Cross-domain helpers + the cache seam (`cached_metric`) are in `domains/_shared.py` |
| `services/action-item-engine` | :8002. APScheduler; 13 rules; owns the eval gate. **Endpoints in `domains/{eval_gate,lifecycle,projects}/router.py`** ; `routers/action_items.py` is a thin aggregator. The gate itself is isolated in `domains/eval_gate/gate.py` (+ `rubrics.py`, `runner.py`, `verify.py`) |
| `services/control-plane` | :8003. **Sole** gateway-config writer; owns **all** Alembic migrations |
| `services/compressor` | :8004. LLMLingua-2 sidecar; `POST /compress` |
| `apps/dashboard` | :3000. Next.js 15 App Router — canonical UI |
| `deploy/opa` | Rego policy `deploy/opa/policies/aep.rego` (package `aep`, default deny) + `data/aep.json` + tests |
| `deploy/infra` | Azure Bicep (`main.bicep`), `deploy/scripts/Provision-Aep.ps1` |
| `deploy/functions/deploy-bridge` | Azure Function: push webhook → triggers `deploy/vm/deploy.sh` on the VM |

**Infra:** OPA (:8181) policy sidecar, Valkey/Redis (:6379) semantic cache + router state, PostgreSQL (:5432) control state + economics read-model + LiteLLM state, Langfuse Cloud (**sole** trace/eval/analytics backend, ~1000-trace scan ceiling). PostgreSQL is standard, provider-neutral PostgreSQL: `docker-compose.yml` runs it as the `postgres` service (`postgres:17-alpine`, persistent `postgres_data` volume, `pg_isready` healthcheck) and every dependent service reads `DATABASE_URL` (+ `MIGRATION_DATABASE_URL` for Alembic) — both default to the compose service and can be pointed at any other PostgreSQL. The gateway is excluded from `./dev.sh start all` and commented out in `docker-compose.yml`; `dev.sh` does not start PostgreSQL either (point `DATABASE_URL` at `docker compose up -d postgres` or any reachable server).

**Legacy Azure deployment (reference only):** `deploy/infra`, `deploy/azure`, `deploy/vm`, `deploy/functions` and the **PARKED** `deploy/terraform/azure` module describe the historical Azure VM / Container Apps deployment, in which PostgreSQL happened to be Azure Database for PostgreSQL (Flexible Server, built-in PgBouncer on :6432). Nothing in the application depends on that provider; the same `DATABASE_URL` / `DATABASE_POOLER_URL` contract works against any PostgreSQL.

## Commands that work

```bash
# --- Local dev (dev.sh) ---
./dev.sh start                 # all local services; env from services/gateway/.env (copy .env.example; AEP_ENV_FILE overrides)
./dev.sh start economics       # one service
./dev.sh stop | restart | status
./dev.sh logs economics        # tail .dev-logs/

# --- Python services & SDK (uv workspace) ---
uv run --directory services/economics --frozen --extra dev pytest -q
uv run --directory services/economics --frozen --extra dev pytest tests/unit/test_compute.py::test_cost_per_task -v
uv run --directory packages/ae-sdk    --frozen --extra dev pytest tests/unit -v
uv run --directory packages/ae-contracts --frozen --extra dev pytest -q
# same pattern for: action-item-engine, control-plane, compressor

# --- Shared contracts ---
python scripts/sync_contracts.py                   # regenerate committed artifacts from the rate card
python scripts/sync_contracts.py --check           # what CI runs; exit 1 if an artifact is stale
python scripts/sync_contracts.py --diff            # show pending changes
# Replaces the old check_pricing_parity.py: pricing is authored once in
# packages/ae-contracts/ae_contracts/pricing.py and rendered into
# services/action-item-engine/rules/_pricing_generated.py (per-token) and
# apps/dashboard/lib/generated/modelPricing.generated.ts (per-1M).
# NEVER hand-edit a generated file — drift is now a build failure, not a script.

# --- Dashboard (pnpm) ---
cd apps/dashboard
pnpm install
pnpm dev                                          # :3000
pnpm run test:run                                 # single run (CI); alias of `vitest run`
pnpm run test:run -- __tests__/overview-page.test.tsx   # single file
pnpm build; pnpm lint
# GOTCHA: use `pnpm run test:run`, NEVER `pnpm test --run` — pnpm swallows the --run flag.

# --- DB migrations (control-plane is the ONLY runner) ---
uv run --directory services/control-plane alembic -c migrations/alembic.ini upgrade head
# ./dev.sh start control-plane runs this automatically; or RUN_MIGRATIONS_ON_STARTUP=true

# --- Docker / data scripts ---
cp env.docker.example .env                         # then set POSTGRES_PASSWORD (required) + keys; DATABASE_URL derives from POSTGRES_*
scripts/up.sh                                      # compose orchestrator: start/stop/rebuild/status/logs, waits for health
export AMS_LOCAL_DEV_PASSWORD='choose-a-local-password'   # never commit; not stored in .env
bash scripts/bootstrap_local.sh                    # idempotent: wait for migrations + seed app_user (admin@example.com)
bash scripts/smoke_local_stack.sh                  # optional HTTP smoke (set AMS_LOCAL_DEV_PASSWORD to include login)
# Windows PowerShell: $env:AMS_LOCAL_DEV_PASSWORD='...'; .\scripts\bootstrap_local.ps1
# Manual alternative: docker compose exec -T postgres psql ... -f - < scripts/seed_local_auth_user.sql
docker compose up -d postgres                      # just PostgreSQL (e.g. as the DB for ./dev.sh services)
bash scripts/sync-env-example.sh                   # verify env.docker.example covers every ${VAR} in docker-compose.yml
uv run scripts/clear_db.py --dry-run               # truncate 22 AEP data tables (NOT ingestion_checkpoint); stamps checkpoint so AIE won't regen stale items
scripts/deploy-to-vm.sh                            # deploy to Azure VM via az run-command (no SSH)
```

CI (`.github/workflows/ci.yml`) runs exactly the uv service tests + dashboard tests on PRs targeting `release/production`. Deploy is NOT via CI: push webhook → Azure Function (`deploy/functions/deploy-bridge/`) → `deploy/vm/deploy.sh`.

## Non-negotiable invariants

- **Eval-gating (golden rule):** no cost lever (model downgrade, compression, cache) ships or auto-applies without a quality guardrail — any new lever MUST honor the gate. AIE `POST /action-items/{id}/apply` returns **HTTP 422** unless a fresh Langfuse score `aep-eval-{id}` ≥ `AEP_EVAL_THRESHOLD` (default 0.7) exists; the gateway additionally requires eval-cleared flags before activating compression/cache. `ActionItemCandidate.quality_risk ∈ {none, eval_required, high}`.
- **Six tags** (canonical, `ae/_baggage.py::_REQUIRED_TAG_KEYS`, never rename): `ae.project ae.environment ae.team ae.feature ae.usecase ae.agent_name`. ⚠️ **Alias trap:** canonical is `ae.environment` — some older docs say `ae.env`; use `ae.environment`. Missing → `AEPMissingTagError` client-side, `untagged_spend` rule server-side.
- **Control Plane is the sole config writer** and the sole Alembic runner. It uses a **LiteLLM-first compensate** model: push to LiteLLM (source of truth) first; on LiteLLM failure → 502, no DB write; on later Postgres failure → 200 + header `X-AEP-Warn: postgres-sync-failed` (callers must handle it). No other service writes gateway config or runs migrations.
- **No remote fallbacks on the hot path:** `ae.init()` and guardrail checks make no network calls (guardrails are local numeric compares). SDK keeps **zero heavy deps** — framework integrations are duck-typed/optional. `ae.init()` sets env vars BEFORE client construction — construct clients AFTER init.
- **Fail-open philosophy:** OPA outage → allow (unless `OPA_FAIL_CLOSED=true`); external-call timeouts degrade open, serve stale cache, never crash. Rules return `[]` on error; the scheduler never dies.
- ⚠️ **Multi-tenancy is NOT enforced in v0.2:** RLS exists (migration `0011`) but is **INERT** — `ENABLE` not `FORCE`, permissive when the `app.project_key` GUC is unset. Do not assume cross-tenant isolation. Every project-scoped query must still filter explicitly (e.g. `project_key`).
- ⚠️ **PII flows un-redacted:** prompt/completion content currently reaches Langfuse Cloud unredacted (deferred; there is **no** OTel Collector). Do not add code that assumes redaction exists.
- **Adoption friction (Rung-0):** first value must take **≤ 5 min**, zero code change beyond a base-URL swap.

## Silent-breakage traps

These bite without any error message. They previously lived in the removed
path-rule files; they are kept here because forgetting them ships a bug.

- **FastAPI route order is a contract.** Literal routes must be declared before
  parameterized siblings or the literal is parsed as the parameter.
  AIE: `domains/eval_gate` **must** be mounted before `domains/lifecycle` in
  `routers/action_items.py` (else `/{item_id}` swallows `/eval-check`), and
  `/system-prompt` + `/history` precede `/{item_id}`. Economics:
  `/agent-roi/{agent_name}` stays last in its block.
- **An empty route path forces the prefix downward.** A route declared
  `@router.get("")` cannot be included from a prefix-less parent — FastAPI raises
  *"Prefix and path cannot be both empty"*. That is why both `/action-items`
  routers carry `ACTION_ITEMS_PREFIX` themselves.
- **The cache seam is per-module.** `from cache import get_cached` binds a local
  name, so patching `cache.get_cached` does NOT reach consumers. Economics tests
  patch the module whose endpoint is under test; `tests/conftest.py` discovers
  seam modules from `sys.modules` so a new domain cannot silently hit a real DB.
- **AIE must run `--workers 1`** — `AsyncIOScheduler` is process-local; N workers
  fire every rule N times. Enforced by a Postgres advisory lock on a dedicated
  direct connection (never the pooler — session locks break under transaction
  pooling).
- **Economics has two connection pools.** Never run refresh/sync/tail-risk cycles
  on the serving pool; use `get_bg_session_maker()`.
- **Checkpoint floor:** every `llm_call_facts` / `langfuse_scores` read-model query
  floors its window with `ingest_checkpoint`, or carries
  `# checkpoint-exempt: <reason>`. A structural test enforces this.
- **Compressor:** `result["ratio"]` from `PromptCompressor` is a **string**
  (`"2.0x"`) — compute the ratio yourself, never parse that field.
- **Dashboard:** `app/` is routing only; logic lives in `features/<domain>/`.
  Pass data by props — do not add new React Contexts. Generated files
  (`lib/generated/*`) are never hand-edited.
- **Mechanical TSX splits need a lint sweep.** Identifier scanning cannot tell
  code from prose, and will import names matched from comments or JSX text
  (`Route`, `Loading`, `Empty` have all done this). `tsc` does not catch it;
  `eslint` does.

## Key environment variables

| Var(s) | Used by |
|---|---|
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_HOST` | gateway, economics, AIE |
| `DATABASE_URL` (+ `DATABASE_POOLER_URL` PgBouncer :6432) | gateway, control-plane, economics, AIE |
| `MIGRATION_DATABASE_URL` (direct :5432, falls back to `DATABASE_URL`) | control-plane Alembic |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` / `POSTGRES_PORT` | compose `postgres` service (and the derived default `DATABASE_URL`) |
| `LITELLM_URL` / `LITELLM_MASTER_KEY` | control-plane, AIE, compressor |
| `AEP_CONTROL_PLANE_KEY` | AIE → control-plane auth |
| `GEMINI_API_KEY` (local gw) · `AZURE_API_KEY` + `AZURE_API_BASE` (remote gw) | gateway |
| `OPA_URL` / `OPA_FAIL_CLOSED` · `COMPRESSOR_URL` · `REDIS_URL` or `VALKEY_HOST`/`VALKEY_PORT` | services / gateway |
| `AEP_EVAL_THRESHOLD` (0.7) · `RULE_EVAL_WINDOW_HOURS` (24) · `MIN_SAMPLE_SIZE` (10) | AIE tuning |

Dashboard has its own `apps/dashboard/.env.local` (separate from root env). Docker template: `env.docker.example` (synced by `scripts/sync-env-example.sh`).

## Environment quirks

- **Windows PowerShell 5.1:** no `&&`, `||`, `??`, `?.`. Chain with `;` or `if ($?) {}`. Use backslash paths.
- **Zscaler proxy (corporate CA):** Python services pass `truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)` as httpx `verify`, wrapped in `try/except` falling back to `True`.
- **Windows dev:** economics sets `asyncio.WindowsSelectorEventLoopPolicy()` at import (asyncpg SSL deadlocks on ProactorEventLoop); same in `migrations/env.py`.
- **git push token-clearing:** clear ambient GitHub tokens before push so they don't re-route the account:
  `$env:GH_TOKEN=$null; $env:GITHUB_TOKEN=$null; git -c credential.helper=manager push origin <branch>`.
  The `NativeCommandError` on push is benign git progress on stderr — exit 0 = success.
