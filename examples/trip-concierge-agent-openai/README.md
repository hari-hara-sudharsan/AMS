# Trip Concierge Agent — the No-SDK Discovery Demo

A travel-domain agent system that integrates with AEP by doing **nothing except
swapping the base URL** — no `ae` SDK, no manifest, no tags. It exists to test
and demo **dynamic agent & project registration from Langfuse traces**
(ADR-0014): the AIE `agent_discovery` job infers all six `ae.*` tags, stores
them once, backfills historical traces, and the gateway stamps future calls in
real time.

> Named *trip-concierge* to stay distinct from the existing
> `travel-booking-agent` and `travel-planning-agent` examples (both SDK-based).

## Agents & rule coverage

| Agent | System-prompt design | Triggers |
|---|---|---|
| `EntryRequirementsBriefingAgent` | ~2000-token visa/entry knowledge base | `prompt_compress` |
| `PremiumFareDeskAgent` | frontier tier (`tier-high`) for one-line fare answers | `model_downgrade` |
| `TransferFAQDeskAgent` | near-duplicate airport-transfer FAQs repeated | `enable_cache` |
| `OvernightItineraryDigestAgent` | batch-pipeline markers ("nightly job", "process each … record", "bulk", "no human interaction", "output only JSON") + tight sessionless bursts | `batch_candidate` |
| `ReservationLedgerAuditorAgent` | real failure→self-correct→re-execute loop, deterministic depth per audit tier (0/1/3 retries) | `runaway_risk` + **Tail-Risk Agent Retry Trends** |
| *all traffic, pre-discovery* | no identity tags at all | `untagged_spend`, `governance_gap` |

### Why this example populates Agent Retry Trends (and others don't)

The tail-risk retry panel filters tasks on `ae.retries > 0`. The ledger auditor
stamps raw LiteLLM wire-format metadata on every attempt — **not** the SDK:

```python
extra_body={"metadata": {
    "tags": [f"ae.retries:{retries}", f"ae.iterations:{attempt}", f"ae.task_id:{task_id}"],
    "ae_task_id": task_id, "trace_id": task_id, "session_id": task_id,
}}
```

Same `task_id`/`trace_id` across attempts groups the loop into one task (D-09);
`ae.retries` aggregates as MAX per task. The `forensic` audit tier deterministically
produces 3 retries, so the panel always has data after one run. Identity tags stay
absent — discovery still owns attribution.

## Run it

```bash
cd examples/trip-concierge-agent-openai
uv run python run_demo.py
```

Env (repo-root `.env`): `AEP_GATEWAY_URL` / `LITELLM_URL`, `LITELLM_MASTER_KEY`.

First run bootstraps an org-wide **virtual key with alias `trip-concierge`**
(cached in `.demo-virtual-key`) — the one onboarding step a real no-SDK tenant
performs, and the discovery job's strongest project signal. If key generation
fails it falls back to the master key (project is then inferred from the travel
domain instead).

## Demo timeline

1. **Immediately:** spend shows under fallback attribution (`default`/`unknown`);
   `untagged_spend` + `governance_gap` fire; Tail Risk → Agent Retry Trends
   populates (retries 0/1/3 across audit tiers).
2. **After one discovery cycle** (`AEP_AGENT_DISCOVERY_INTERVAL_MINUTES`, default
   60 — set to `1` for demos): all 5 agents appear in `discovered_agents`
   (project `trip-concierge`, team `travel-ops`, per-agent names from role
   lines, environment from `AEP_ENV_URL_MAP`/host/IP), historical traces are
   backfilled, and the gateway stamps new calls live. Watch it via
   Control Plane `GET /discovery/agents`.
3. **After the next rule cycle** (`RULE_EVAL_INTERVAL_SECONDS`): the remaining
   action items fire on the now-attributed scopes.

AIE-side thresholds for demo volume (set where the AIE runs):

```bash
AEP_AGENT_DISCOVERY_INTERVAL_MINUTES=1
RULE_EVAL_INTERVAL_SECONDS=60
PROMPT_COMPRESS_MIN_OBS=2  MODEL_DOWNGRADE_MIN_OBS=2
BATCH_MIN_COUNT=2  CACHE_MIN_VOLUME=5
RUNAWAY_TAIL_RATIO_T=1.9  RUNAWAY_P99_ITER_N=2
```
