# Functional Gaps Analysis — v2

**System:** Agent Economics Platform (AEP)
**Lens:** delivery completeness — promised vs shipped, wired vs dangling, written vs never written, and the dependencies that cap what the system can do
**Date:** 2026-09-01
**Relationship to v1:** `functional_gaps_analysis.md` audited the *security and authorization* surface. This document deliberately excludes that axis (one pointer in Appendix B) and replaces it with the functional-delivery axis. Where the two overlap, v2 states the functional consequence, not the exposure.
**Method:** full-source read. Every claim below cites the file and line where it is true. Three findings I drafted were deleted after verification proved them wrong; those are listed in Appendix C so the negative results are usable too.

---

## Executive Summary

AEP's problem is not that it is broken. It is that **the loop is only closed for two of fourteen optimizations**, and nothing in the product tells you which two.

The platform advertises `MONITOR → OPTIMIZE → IMPROVE` with "quantified, quality-safe, one-click optimization actions." A lever is only real if five stages exist: **detect → gate → apply → take effect → measure**. Tracing all fourteen rules through all five stages:

- **2 of 14** (`prompt_compress`, `model_downgrade`) complete all five — and both fail at stage 5, because the metric that quantifies them reads a Langfuse field the gateway stopped writing.
- **1 more** (`enable_cache`) can apply and take effect but declares `quality_risk="none"`, so it never enters the gate at all.
- **11 of 14** cannot be applied. There is no Control-Plane handler and no `_litellm_endpoint` for them. Clicking "Apply" marks the item `applied` and changes nothing in the gateway.
- The eval gate performs a real before/after comparison for exactly **2 kinds**. For every other gated kind it renders a rubric with an empty `{candidate_output}` — the judge scores a prompt containing no evidence of the change, and that score unlocks apply.

Three structural causes sit underneath, and each is a dependency problem:

1. **The Langfuse trace-scan ceiling is not one limit — it is five uncoordinated limits**, and it does not merely truncate data, it **saturates the savings arithmetic**. `est_savings = tokens_saved × price × calls_per_day × 365`, where `calls_per_day` is derived from a sample hard-capped at 1000 observations. Every feature above ~1000 calls/day gets the same savings estimate, so the prioritisation ranking the dashboard sorts by inverts precisely where the money is. The API returns `truncated` honestly on ~20 endpoints; the dashboard reads it in 3 and hardcodes `truncated: false` in the Overview page.

2. **The read-model migration covered MONITOR and skipped OPTIMIZE.** 22 cost/attribution metrics moved to an uncapped Postgres read model. The four metrics that measure whether optimization *worked* — `compression-stats`, `routing-distribution`, `tier-auto-distribution`, `agent-roi` — stayed on the capped Langfuse path. The half of the system that proves value is the half still bound by the ceiling.

3. **The compressor never compresses with LLMLingua-2 in any environment this repo can build.** `llmlingua` lives in an optional `[gpu]` extra that no Dockerfile, compose file, `dev.sh` path, or CI job ever installs. Every `/compress` call falls through to an LLM call *back through the gateway* — a circular dependency that spends tokens to save tokens, returns word-count approximations instead of tokenizer counts, and in the compose deployment fails outright because the compressor container is never given `LITELLM_URL`. In production the gateway doesn't use this service at all: `COMPRESSOR_URL` defaults to an Azure Container App that exists nowhere in this repository or its IaC.

And the third leg of the tagline is gone: **`Improve` is commented out of the navigation** (`DemoShell.tsx:17,25`). The Governance page still exists, still contains six "WIP" blocks — and four of those blocks say they need APIs that have since been built and are already consumed by other pages.

**The honest one-line status:** AEP is a working LLM cost-observability product with a recommendation engine attached. It is not yet an optimization product, because eleven of its fourteen recommendations have no apply path and its two working levers cannot be measured.

---

## Part A — The Delivery Matrix

This is the centrepiece. Five stages per rule, verified individually.

| # | Rule kind | 1. Detect | 2. Gate | 3. Apply | 4. Takes effect | 5. Measured | Verdict |
|---|---|---|---|---|---|---|---|
| 1 | `prompt_compress` | ✅ scheduled | ✅ `eval_required` | ✅ CP handler | ✅ gateway hook 6 | ❌ **wrong field** | **gated, applies, unmeasurable** |
| 2 | `model_downgrade` | ✅ scheduled | ✅ `eval_required` | ✅ CP handler | ✅ gateway hook 3 | ⚠️ capped/partial | **gated, applies, partly measured** |
| 3 | `enable_cache` | ✅ scheduled | ❌ **`quality_risk="none"`** | ✅ CP handler | ✅ gateway hook 2 | ⚠️ cache-hit only | **applies, never gated** |
| 4 | `runaway_risk` | ✅ scheduled | ❌ none | ✅ generic `/key/generate` | ⚠️ key nobody holds | ❌ | **applies to a dead credential** |
| 5 | `cache_drift` | ✅ scheduled | ✅ `eval_required` | ❌ **no handler** | ❌ | ❌ | **gated but inapplicable** |
| 6 | `batch_candidate` | ✅ scheduled | ❌ none | ❌ no handler | ❌ | ❌ | recommendation only |
| 7 | `reasoning_effort_tuning` | ✅ scheduled | ❌ none | ❌ no handler | ❌ | ❌ | recommendation only |
| 8 | `verbose_output_detection` | ✅ scheduled | ❌ none | ❌ no handler | ❌ | ❌ | recommendation only |
| 9 | `multi_agent_optimization` | ✅ scheduled | ❌ none | ❌ no handler | ❌ | ❌ | recommendation only |
| 10 | `multi_agent_context_optimization` | ⚠️ via facade | ❌ none | ❌ no handler | ❌ | ❌ | kind never persisted |
| 11 | `multi_agent_orchestration_optimization` | ⚠️ via facade | ❌ none | ❌ no handler | ❌ | ❌ | kind never persisted |
| 12 | `swarm_duplicate_work_detection` | ✅ scheduled | ❌ none | ❌ no handler | ❌ | ❌ | recommendation only |
| 13 | `governance_gap` | ✅ scheduled | ❌ none | — informational | — | ❌ | informational (by design) |
| 14 | `untagged_spend` | ❌ **imported, never called** | ❌ none | — informational | — | ❌ | **never runs on schedule** |
| — | `smart_routing` | ❌ **no rule emits it** | — | ✅ handler exists | ✅ | ❌ | **orphan handler** |

### A1 — Only 3 rules ever enter the eval gate

`services/action-item-engine/rules/*.py` — `quality_risk=` is set exactly once per rule:

```
prompt_compress.py:300                        quality_risk="eval_required"
model_downgrade.py:221                        quality_risk="eval_required"
cache_drift.py:153                            quality_risk="eval_required"
enable_cache.py:165                           quality_risk="none"     ← cache lever
reasoning_effort_tuning.py:159                quality_risk="none"
verbose_output_detection.py:227               quality_risk="none"
multi_agent_context_optimization.py:165       quality_risk="none"
multi_agent_orchestration_optimization.py:276 quality_risk="none"
multi_agent_optimization.py:93                quality_risk="none"
swarm_duplicate_work_detection.py:212         quality_risk="none"
batch_candidate.py:312                        quality_risk="none"
runaway_risk.py:100                           quality_risk="none"
governance_gap.py:125                         quality_risk="none"
untagged_spend.py:223                         quality_risk="none"
```

The gate is `if quality_risk != "none"` (`routers/action_items.py:1165`). So:

- **`enable_cache` is exempt at the source.** CLAUDE.md names the gated levers explicitly: *"no cost lever (model downgrade, compression, **cache**) ships or auto-applies without a quality guardrail."* Semantic caching serves a stored response to a *different-but-similar* prompt at 0.92 cosine similarity — the archetypal quality risk — and the rule that proposes it declares no risk. Every bypass v1 found downstream is moot; the lever never reaches the gate.
- **`reasoning_effort_tuning`, `verbose_output_detection` and the three multi-agent rules** all change model inputs or output shape and are all exempt. The dashboard's own copy contradicts this: `lib/levers.ts:49` says output-shape changes *"require eval score >= 0.7 before shipping"* and `:57` says context changes *"require eval score >= 0.7 before shipping — sub-agent inputs change."* The rules mark them `none`.

### A2 — The eval gate is a placebo for 12 of 14 kinds

`services/action-item-engine/eval_runner.py:612-625`:

```python
replayed_output = ""
if kind == "model_downgrade":
    replayed_output = await _replay(gw, tier, sample["sample_input"])
    if not replayed_output:
        continue
elif kind == "prompt_compress":
    replayed_output = await _replay_compressed_prompt(gw, raw_msgs, compressed_text)
    if not replayed_output:
        continue
sv, reasoning = await _judge(gw, sample, replayed_output, tier or "")
```

For any other `kind`, `replayed_output` stays `""`. `_judge` then formats the rubric with both change-slots empty (`:566-567`):

```python
candidate_output=replayed_output if kind == "model_downgrade" else "",
new_output=replayed_output if kind == "prompt_compress" else "",
```

And `eval_rubrics.py` has only four entries — `prompt_compress`, `prompt_compress_abstract`, `model_downgrade`, `default` — where `default` is:

```python
"default": (
    "Feature: {feature}\n\nOptimization: {kind}\n\nSample input:\n{sample_input}\n\n"
    "Original output:\n{original_output}\n\n"
    "Evaluate: does this optimization preserve the quality of the "
    "original LLM output for the given input?"
),
```

The judge is shown the original output and asked whether "this optimization" preserves it — with no optimized artifact present. There is literally nothing to compare. The returned score is then compared against `AEP_EVAL_THRESHOLD` (0.7) and, if it passes, unlocks apply.

**Concretely:** `cache_drift` is the one rule that is `eval_required` *and* has no rubric *and* has no apply handler. It runs a real LLM judge call, on a prompt with no evidence, to gate an action that cannot be performed.

### A3 — Eleven kinds have no apply path

`services/control-plane/routers/action_items.py` dispatches on exactly three branches (`:161, 174, 190`, mirrored at `:516, 528, 540`):

```python
if item.kind == "enable_cache": ...
if item.kind == "prompt_compress": ...
if item.kind in ("model_downgrade", "smart_routing"): ...
```

Everything else falls to the generic push, which requires `payload["_litellm_endpoint"]`. A repo scan shows only **two** rules ever set that key:

```
rules/enable_cache.py
rules/runaway_risk.py
```

So for the eleven remaining kinds, apply reaches `action_items.py:225`:

```python
logger.info("apply_action_item: item_id=%s has no _litellm_endpoint — skipping gateway push", item_id)
```

…and then sets `item.status = "applied"`. The UI shows the item as applied, `resolved_at` is stamped, `action_item_history` records the transition, and the item's `est_savings_usd_yr` starts counting toward realised-savings displays. Nothing in the gateway changed.

**Three of the six levers the product advertises are in this bucket.** `lib/levers.ts:14-65` defines six levers; `batch` (`batch_candidate`), `output-optimization` (`reasoning_effort_tuning`, `verbose_output_detection`) and `multi-agent-optimization` (four kinds) have no implementation behind the Apply button anywhere in the stack.

### A4 — `smart_routing`: a handler with no producer

`control-plane/routers/action_items.py:190` and `:540` handle `kind="smart_routing"`, and `_apply_model_override` has a documented sentinel path for it:

> *"For smart_routing, payload.candidate_model is the `route:quality` sentinel — stored as override_model; gateway hook 3 enables the quality router for the feature instead of pinning a model."*

No rule emits `kind="smart_routing"`. The only other mentions in the codebase are two comments in `rules/_model_registry.py:19,325`. The quality router itself works (`routers/route_quality_gate.py`, `tier-auto`), but there is no action item that recommends or applies it — so "smart routing" exists as infrastructure and as a Control-Plane handler, with no path between them.

### A5 — `untagged_spend` is imported and never invoked

`services/action-item-engine/scheduler.py:39`:

```python
from rules.untagged_spend import evaluate_untagged_spend
```

That is the only occurrence of `untagged` in the file. The rule is absent from both the project-level rule list (`:513-514`) and the per-feature list (`:536-553`). Its only entry point is the manual `POST /scheduler/trigger-untagged` (`main.py:495`).

CLAUDE.md positions this rule as the server-side half of the six-tag contract: *"Missing → `AEPMissingTagError` client-side, `untagged_spend` rule server-side."* The client-side half is enforced (`ae/_baggage.py:66-69`). The server-side half never runs unless someone curls a debug endpoint. Since the gateway also stopped stamping fallback tags (`proxy_config.yaml:262-268`) and OPA's required-tag rule is out of the chain, **nothing detects untagged spend on any automatic path.**

---

## Part B — Ceilings and Silent Limits

### B1 — Five uncoordinated scan ceilings for one constraint

ADR-0001 accepts *"the ~1000-trace scan ceiling"* as a single known limitation. In code it is five different numbers in three services, only one of which is configurable:

| Where | Limit | Env-tunable? | Surfaced to user? |
|---|---|---|---|
| `economics/fetchers.py:41` `fetch_traces` | 1000 traces | ✅ `ECONOMICS_MAX_TRACES` | ✅ `truncated` in response |
| `economics/fetchers.py:529` `_OBS_CAP` | 1000 observations | ❌ | ❌ |
| `aie/rules/_langfuse_util.py:22` `_MAX_TRACE_PAGES` | 2000 traces | ❌ | ❌ log warning only |
| `aie/rules/_langfuse_util.py:23` `_MAX_SCORE_PAGES` | 5000 scores | ❌ | ❌ |
| `aie/rules/*.py` × 8 files, `_MAX_OBS_PAGES = 10` | 1000 observations **each** | ❌ | ❌ silent |

The per-rule cap is copy-pasted into eight files (`prompt_compress.py:50`, `model_downgrade.py:37`, `batch_candidate.py:55`, `multi_agent_context_optimization.py:35`, `multi_agent_orchestration_optimization.py:43`, `reasoning_effort_tuning.py:36`, `swarm_duplicate_work_detection.py:45`, plus `_langfuse_util.py`). Changing the ceiling means editing eight constants; there is no single knob and no telemetry on how often it binds.

`_langfuse_util.fetch_scoped_traces` was written specifically to fix this class of bug — its docstring says it *"fixes the silent single-page 100-trace cap that biased every Langfuse-based rule toward the most recent 100 traces."* Three rules adopted it (`batch_candidate`, `cache_drift`, `enable_cache`). The other eight rolled their own pagination instead, each with its own hardcoded cap.

### B2 — The ceiling saturates the savings arithmetic (this is the important one)

`rules/prompt_compress.py:228, 271`:

```python
calls_per_day = len(scoped_obs) / max(window_hours, 1) * 24
...
est_savings = round(tokens_saved_per_call * input_cost * calls_per_day * 365, 2)
```

`len(scoped_obs)` is bounded by `_MAX_OBS_PAGES × _PAGE_SIZE = 1000`. Over the default 24-hour window, `calls_per_day` therefore **saturates at 1000**.

Consequences, in order of severity:

- A feature at 1,000 calls/day and a feature at 50,000 calls/day receive the **identical** `est_savings_usd_yr`. The second is understated 50×.
- `est_savings_usd_yr` is what `ActionItemTable` sorts by and what the Optimize page ranks. **The prioritisation is flattened exactly at the top of the distribution** — the highest-value optimizations are indistinguishable from marginal ones.
- `MIN_SAVINGS_USD_YR` (default 120, `:278`) filters candidates below a floor computed from the same saturated number, so a genuinely valuable high-volume candidate can be *suppressed* if its per-call saving is small.
- Nothing records that saturation occurred. There is no `sample_truncated` field on the candidate, nothing on `/scheduler/status`, and no UI indicator.

The same `× 365` extrapolation off a capped sample appears in `model_downgrade.py:140,185`, `multi_agent_context_optimization.py:142,145` and `multi_agent_orchestration_optimization.py:240`.

Compounding it, `savings_band` (`_langfuse_util.py:161-169`) wraps the point estimate in a **fixed ±40%**:

```python
def savings_band(point_estimate: float, low_factor: float = 0.6, high_factor: float = 1.4) -> dict:
```

The docstring says this lets *"the dashboard rank by conservative low-end and show uncertainty."* The band has no relationship to sample size, variance, window length, or whether the scan was truncated. It presents fabricated precision on a saturated number, and `band["mid"]` — i.e. the raw point estimate — is what gets persisted as `est_savings_usd_yr` (`prompt_compress.py:299`).

### B3 — The API reports truncation honestly; the UI throws it away

`truncated` is threaded correctly through ~20 economics endpoints and every relevant Pydantic response model. The dashboard consumes it in exactly three places:

- `app/admin/page.tsx:218` — cost-per-task only
- `components/metrics/TierAutoDistributionPanel.tsx:194` — *"Window truncated at the 1000-trace scan ceiling — counts are a lower bound."*
- `app/(demo)/attribution/page.tsx:298` — *"⚠ 1,000-trace cap hit — values may be approximate"*

The Overview page — the post-login landing page, and the one with the headline spend and savings KPIs — **hardcodes it false**:

```typescript
// app/(demo)/overview/page.tsx:464
truncated: false,
// :583
truncated: false,
```

`/optimize`, `/tail-risk`, `/agents` and `/governance` never reference it. Above the ceiling, those pages present lower bounds as exact figures with no qualifier.

### B4 — `fetch_traces` under-reports truncation and cannot signal failure

`economics/fetchers.py:207-217`: when an individual page fetch fails after its own retries, the code logs a warning, `continue`s, and keeps partial data — **without setting `truncated`**. So a partial-page failure returns an incomplete window flagged as complete.

`:228-241`: on a total Langfuse outage the handler returns `([], False)` — "zero traces, not truncated". Combined with `proxyFetchSafe`'s null-on-error behaviour (v1 M5), a Langfuse outage and a genuinely quiet window are indistinguishable at every layer from fetcher to pixel.

### B5 — The read-model migration covered MONITOR and skipped OPTIMIZE

`read_model_metrics.py:17-19` states the design intent plainly:

> *"`truncated` is always `False` — the read model has no 1000-row cap."*

22 metrics have an uncapped Postgres path (`read_model_metrics.py`, `read_model_attribution.py`, `read_model_sessions.py`, `read_model_usage.py`): cost-per-task, token-summary, cost-by-feature, model-distribution, cost-trend-series, tag-compliance, cost-histogram, attribution-breakdown, chargeback, attribution-trend, compliance, agent-gate, tail-risk, cost-per-session, cost-per-outcome, runaway-sessions, retry-sessions, agent-guardrail-coverage, model-usage, trend, plus the two score mirrors.

The four metrics that answer *"did the optimization work?"* are **not** in that list and remain on the capped Langfuse path:

- `/metrics/compression-stats`
- `/metrics/routing-distribution`
- `/metrics/tier-auto-distribution`
- `/metrics/agent-roi`

So the ceiling was engineered away for cost reporting and left in place for value proof. `routers/metrics.py:2355-2358` acknowledges it:

> *"Compression detail (`aep_compression_*`) lives only in Langfuse observation output, not the bounded facts mirror."*

### B6 — ADR-0001's revisit trigger is set at the wrong scale

ADR-0001 says to revisit the OTel+ClickHouse pipeline at *"Trace volume > 100K/month."* The binding limit is not monthly — it is **1000 observations per (project, feature) per 24-hour window**, per rule. A single feature at 1,000 calls/day (≈30K/month for one feature) already saturates every rule that scans it. The documented trigger is roughly two orders of magnitude above the point at which the savings math stops being correct, so the team's own escalation criterion will not fire when it should.

---

## Part C — Promised but Not Delivered

### C1 — `Improve` is commented out of the product navigation

`app/(demo)/DemoShell.tsx`:

```typescript
{ id: 4, path: '/optimize',   label: 'Optimize',   short: 'Optimize', icon: Zap },
{ id: 5, path: '/playground', label: 'Playground', short: 'Play',     icon: FlaskConical },
// { id: 6, path: '/governance', label: 'Governance', short: 'Gov.', icon: ShieldCheck },
{ id: 7, path: '/agents',     label: 'Agents',     short: 'Agents',   icon: Bot },
...
{ label: 'Monitor',  ids: [1, 2, 3] },
{ label: 'Optimize', ids: [4, 5] },
// { label: 'Improve',  ids: [6] },
{ label: 'Agents',   ids: [7] },
```

The nav group labelled **`Improve`** — the third stage of the platform's own `MONITOR → OPTIMIZE → IMPROVE` positioning — is commented out along with its only page. `/governance/page.tsx` (207 lines) still builds and is reachable by direct URL, but no link leads to it. A user cannot reach the IMPROVE stage of the product.

### C2 — The Governance page's stubs are stale by several releases

`app/(demo)/governance/page.tsx` fetches exactly two things (`:65, :79`): `/api/metrics/projects` and the open action-items list. The rest of the page is six `WipBlock` placeholders, each naming the backend API it is waiting for:

| WIP block | Line | Says it needs | Reality |
|---|---|---|---|
| Governance Readiness Score | 108 | "tag compliance API (tag coverage %)" | **`/metrics/tag-compliance` shipped**, BFF route exists, consumed by Overview |
| 6 Decay Forces | 115 | "per-agent guardrail API, tag audit API…" | **`/metrics/agent-guardrail-coverage` shipped**, consumed by Overview |
| FinOps Deploy Checklist | 187 | "tag compliance, guardrail… APIs (coming soon)" | both shipped |
| Guardrail Coverage by Team | 194 | "requires agent registry API (coming soon)" | `GET /agents` shipped on the Control Plane |
| A/B Experiment Results | 202 | "experiment tracking API (coming soon)" | genuinely absent (C3) |
| Team Cost-per-Outcome OKRs | 203 | "outcome measurement API and finance integration" | **`/metrics/cost-per-outcome` shipped**, consumed by `/admin`, `/team/[project]`, `KpiCards` |

Four of six stubs are blocked on capabilities that were subsequently built and are already in production use on other pages. This is pure wiring debt — and because the page was removed from navigation (C1), nobody encounters it.

`app/(demo)/agents/page.tsx:283-284` has the same pattern:

- *"Per-Agent Session Drilldown … Requires session-level span API"* — `/metrics/retry-sessions` and `/metrics/runaway-sessions` ship, are read-model backed (`read_model_sessions.py:387,442`), and are consumed by `/tail-risk`.
- *"Agent Cache Hit Rate Trend … Requires per-agent cache metrics API"* — `/metrics/compression-stats` returns per-feature `cache_hits` / `cache_total`.

### C3 — The product UI promises three quality mechanisms that do not exist

`apps/dashboard/lib/levers.ts` renders a `validateGate` string per lever, shown to the operator before they apply:

```typescript
validateGate: 'each optimization must achieve >= 20% cost reduction AND <3-5% quality drop
               before shipping. Run A/B experiment first — see Experiment Tracker in Governance.'
validateGate: 'routing changes require eval score >= 0.85 on shadow traffic before promotion.'
validateGate: 'compression must maintain ROUGE-L >= 0.90 vs. uncompressed baseline.'
```

A repo-wide search across all `.ts`, `.tsx` and `.py` files returns **no implementation of any of them**:

- **"Experiment Tracker in Governance"** — no experiment tracking anywhere. The only `experiment` matches are prose inside `examples/recruiting-pipeline-agent-openai/agent.py`. The page it points to is unreachable (C1) and its A/B block is a WIP stub (C2).
- **"shadow traffic"** — no shadow-traffic or champion/challenger mechanism. All `shadow` matches are Tailwind CSS classes.
- **"ROUGE-L >= 0.90"** — no ROUGE implementation. Compression quality is judged by an LLM against a task-sufficiency rubric (`eval_rubrics.py:12-40`), which is a defensible design, but it is not the metric the UI states.
- **"eval score >= 0.85"** and **">= 20% cost reduction"** — there is one global threshold, `AEP_EVAL_THRESHOLD` default `0.7` (`eval_runner.py:132`, `routers/action_items.py:163`). No per-lever thresholds exist, and no cost-reduction floor is checked at apply time.

Every number in the operator-facing gate copy is aspirational.

### C4 — Agent ROI is an unauditable LLM guess with no override path

`agents.roi_human_minutes_per_task`, `roi_market_hourly_rate`, `roi_human_role`, `roi_geography`, `roi_confidence` (`control-plane/models/orm.py:118-127`) are populated exclusively by LLM inference — `_predict_roi_baseline` at `routers/agents.py:139-160` and `routers/discovery.py:437-438`.

There is **no endpoint and no UI to correct them.** No `PATCH /agents/{id}`, no ROI fields in any dashboard form; `components/agents/AgentHistoryPanel.tsx:277` renders `market_hourly_rate` read-only. So the platform's business-value figure — the number a finance owner would actually act on — is a model's guess at what a human would be paid to do the task, with no ground truth, no human-in-the-loop confirmation, and no way to fix it when it is wrong.

### C5 — Deliverables that exist as scaffolding only

- **`services/docs` — a complete 15-page Starlight documentation site that is wired into nothing.** It has `astro.config.mjs`, `package.json` (`@aep/docs`), 15 `.mdx` pages and custom styling. It is **explicitly excluded** from the uv workspace (`pyproject.toml:24-26`), absent from `dev.sh`, absent from `docker-compose.yml`, absent from CI, absent from `scripts/up.sh`, and not mentioned in CLAUDE.md's repo map. Nothing builds it, nothing deploys it, nothing checks it — so it has drifted: `concepts/01-multi-tenancy.mdx:153` documents `X-AEP-API-Key` as the tenancy mechanism, which no service validates.
- **`apps/dashboard/lib/mockData.ts` — 773 lines, imported by zero files.**
- **`components/layout/Sidebar.tsx` — a second, competing navigation component** containing a single link (`/admin`). `DemoShell.tsx` is the real nav. `Sidebar` is used only by `/admin` and `/team/[project]`, which is how those two pages end up outside the main navigation entirely.
- **RouteLLM — designed in, never delivered, still referenced.** `docker-compose.yml:104-114` carries a commented-out `routellm` service claiming *"Gateway fails open to tier-frontier if this service is down"* — and `tier-frontier` is not a model in any `proxy_config*.yaml` (they define `tier-high`/`mid`/`low`/`auto`). `economics/routers/metrics.py:2071` still reads `ae_router_confidence` as a *"legacy RouteLLM logger"* fallback.
- **`deploy/terraform/{aws,azure,gcp,oci}/` — four cloud directories containing only `README.md`.** No `.tf` files exist. The directory structure implies multi-cloud IaC; only `deploy/infra/main.bicep` is real.

---

## Part D — Wired Wrong, or Half-Wired

### D1 — Compression measurement reads a field the gateway stopped writing

The gateway writes compression breadcrumbs into **request metadata** (`gateway/callbacks.py:698-712`), with an explicit comment about why it cannot use `litellm_params`. Two readers exist:

- `economics/read_model.py:1163-1171` reads `metadata->>'aep_compression_tokens_saved'` — **correct**.
- `economics/compute_compression.py:51-56` reads `trace.output["generation"]` — **the pre-migration location**:

```python
gen_output = {}
if trace.output and isinstance(trace.output, dict):
    gen_output = trace.output.get("generation") or {}
has_user_compression = "aep_compression_ratio" in gen_output
```

`compute_compression.py` is what serves `GET /metrics/compression-stats` (`routers/metrics.py:2359, 2368`). One reader was migrated, the other was not — `routers/metrics.py:2055-2058` documents the same migration for the routing breadcrumbs, so the move was known. Result: the endpoint that quantifies the compression lever returns zeros permanently.

Two derived defects in the same file: `aep_compression_latency_ms` (`:66`) is read and written by nothing; and `eligible_calls` is incremented only *inside* the `has_user_compression` branch (`:58-61`), so "coverage = compressed / eligible" is pinned at 100% or 0% rather than the *"% of calls with >2K tokens"* the docstring promises.

### D2 — Steady-state compression reports zero savings even on the correct path

`gateway/callbacks.py:318-323` (L1 cache hit — the steady state, since system-prompt compressions are cached forever):

```python
if cache_key in _sys_prompt_l1:
    ...
    return updated, {"aep_sys_compression_cache_hit": True}
```

No `tokens_saved` key at all. `read_model.py:1164` filters on `metadata->>'aep_sys_compression_tokens_saved' IS NOT NULL`, so **every cached call is excluded from the aggregate**. The Redis-hit path (`:330-337`) does emit the key, hardcoded to `0`:

```python
"aep_sys_compression_tokens_saved": 0,  # tokens_saved not tracked on cache hit
```

Savings are therefore counted for the first call per unique prompt and never again. The more effective the cache, the closer reported savings approach zero — the metric is inversely correlated with the feature working.

### D3 — The compressor never runs LLMLingua-2 in any buildable environment

`services/compressor/pyproject.toml:9-24`:

```toml
dependencies = ["fastapi>=0.136.1", "uvicorn[standard]>=0.34.0", "pydantic>=2.13.4", "httpx>=0.28.1"]

[project.optional-dependencies]
gpu = ["llmlingua==0.2.2", "torch>=2.0.0", "transformers>=4.30.0"]
```

`services/compressor/Dockerfile:5`:

```dockerfile
RUN uv pip install --system --no-cache -e .
```

No `[gpu]`. A repo-wide search for `--extra gpu` / `[gpu]` across all `.sh`, `.yml`, `.yaml`, `.toml`, `.ps1` files returns **nothing**. So in every environment this repo can build, `_LLMLINGUA_AVAILABLE` is `False` (`main.py:52-57`) and `main.py:144` logs *"llmlingua not installed — skipping model load, using LiteLLM fallback."*

The consequences chain:

1. **Circular dependency.** `_llm_fallback_compress` (`main.py:186-260`) POSTs to the LiteLLM gateway's `/v1/chat/completions`. In the online compression path, a completion triggers the compression hook, which calls the compressor, which calls a completion back through the same proxy and the same hook chain.
2. **Cost inversion.** A cost-reduction lever now *spends* LLM tokens per compression. Nothing nets that spend against the reported savings — `prompt_compress`'s `est_savings` counts gross token reduction only.
3. **Measured savings become estimates.** `_approx_tokens` (`main.py:181-183`) is `words / 0.75`. `original_tokens`, `compressed_tokens` and `ratio_achieved` — the numbers that flow into `aep_sys_compression_*` and thence into every savings display — are word-count heuristics. The file's own header insists on rigour here: *"NEVER use `result['ratio']` for the numeric field."*
4. **Timeout mismatch guarantees failure on large prompts.** The fallback's own default timeout is **120s** (`main.py:154`, `COMPRESSOR_LLM_TIMEOUT`). The gateway gives up at **30s** (`callbacks.py:59`, `_SYS_COMPRESS_TIMEOUT`). Because the gateway fails open, a slow LLM compression means the prompt ships uncompressed *and* the cache is never populated — the exact failure mode `callbacks.py:53-58` documents as the previous 5s-timeout incident, reintroduced by a slower backend.
5. **In `docker-compose.yml` it fails outright.** The compressor block (`:91-101`) passes only `GEMINI_API_KEY` and `GEMINI_MODEL`. `main.py:145-156` builds the fallback client only `if LITELLM_URL and LITELLM_MASTER_KEY` — neither is provided. So the compose deployment has no LLMLingua **and** no fallback: `/compress` returns 503 and the compression lever is entirely dead.

### D4 — Production doesn't use the in-repo compressor at all

`deploy/vm/docker-compose.secure.yml:155` and `deploy/vm/deploy.sh:84`:

```
COMPRESSOR_URL=${COMPRESSOR_URL:-https://aep-model-hub.jollyisland-d470c55e.eastus.azurecontainerapps.io/models/llmlingua2}
```

The deployed gateway points at an **Azure Container App that does not exist in this repository**. It is not provisioned by `deploy/infra/main.bicep` (searched: no `model-hub`, no container-app resource for it), has no health check, no ownership record, no version pin, and no documented fallback. `services/compressor` — with its Dockerfile, tests and compose entry — is dead code in the deployed shape.

The most valuable consequence is epistemic: **nobody can tell from this repo what actually compresses production prompts, or with what ratio.** The measurement gaps in D1/D2 mean there is no way to find out empirically either.

### D5 — `project_features` is created outside the migration system

`action-item-engine/scheduler.py:246-261` runs raw DDL at startup:

```python
async def ensure_project_features_table(pool: Any) -> None:
    """Create project_features cache table if it doesn't exist (idempotent)."""
    ...
    await conn.execute("""CREATE TABLE IF NOT EXISTS project_features (...)""")
```

CLAUDE.md: *"Control Plane is the sole config writer **and the sole Alembic runner**."* This table has no ORM model, no migration among 0001–0025, and is invisible to `alembic autogenerate` (which will propose dropping it). A freshly migrated database has no `project_features` until AIE boots, and its schema can silently diverge between environments.

---

## Part E — Never Written

Gaps where there is no partial implementation to point at — the capability is simply absent, and something visible depends on it.

| # | Missing capability | What depends on it |
|---|---|---|
| E1 | **Netting optimization cost against optimization savings.** No code subtracts the compressor's LLM spend (D3), the eval-judge replay spend (`eval_runner.py` replays every sample twice), or the discovery/ROI classifier spend from reported savings. | Every savings figure. On a FinOps platform, the platform's own inference cost is unaccounted. |
| E2 | **Any budget enforcement path.** The `budgets` table is written and never read; `action` (`block`\|`warn`) is stored and never pushed; no webhook, alert row, or counter exists for `warn`; no code calls OPA's `PUT /v1/data/aep/limits` (confirmed by `knowledge/concepts/gateway.md:90`). | `BudgetPanel`'s "Action on Exceed" dropdown; the "budget enforcement" product claim. |
| E3 | **Per-lever eval thresholds and rubrics.** One global 0.7; four rubric entries for fourteen kinds. | `levers.ts` gate copy (C3); the eval gate for 12 kinds (A2). |
| E4 | **A `reject` action in agent discovery.** `POST /discovery/review` supports only `accept` and `rename` (`routers/discovery.py:538-615`). No `status='rejected'`, no delete endpoint for `discovered_agents`. | A health-check probe or one-off notebook misclassified as an agent stays in the `UntaggedBanner` forever, or must be accepted as real — polluting agent-ROI and guardrail-coverage metrics permanently. |
| E5 | **A read path for live feature settings.** No `GET /cache`, `GET /compression`, or `GET /feature-settings` on the Control Plane. | `ControlsPanel.tsx:26-33` hardcodes `useState(false)` / `'0.8'` / `'3600'` on mount, so the panel always displays *Off* regardless of actual state — and `0.8` disagrees with the system default of `0.92`. |
| E6 | **A `reopen`/`undismiss` transition.** `dismissed` is terminal across AIE, CP and the BFF. | An operator who dismisses instead of reverting an applied item leaves live gateway config with no UI or API path to undo it. |
| E7 | **Update/delete for budgets, agents, projects, routing tables.** Only `playground_workflows` has a complete CRUD lifecycle. | Budget rules accumulate as contradictory rows; decommissioned agents cannot be removed. |
| E8 | **Truncation/sample-size provenance on action items.** No `sample_truncated`, `observations_scanned`, or `window_coverage` field on `ActionItemCandidate`. | B2 — an operator cannot tell whether a savings estimate is saturated. |
| E9 | **Tenant management.** `tenants` has an ORM model, a migration and zero endpoints; `projects.tenant_id` is nullable and null in practice (`control-plane/main.py:100` seeds `tenant_id=None`). | The multi-tenancy story has no entity to hang off. |
| E10 | **`api_keys` and `policies` implementations.** `api_keys` is created by migration `0001:44-46` with no ORM model and no reader/writer; `policies` has an ORM model and nothing else. AIE's docstring (`routers/action_items.py:9-12`) names a `POST /api-keys` endpoint that was never written. | Service-to-service auth provisioning; versioned policy management. |

---

## Part F — Dependency Audit

Framed as: dependency → the deliverable it caps.

### F1 — Unwanted or mis-scoped dependencies

| Dependency | Where | Consequence for the deliverable |
|---|---|---|
| **`openai`, `langfuse`, `typer`, `truststore` as hard SDK deps** | `packages/ae-sdk/pyproject.toml:9-16` | Directly contradicts CLAUDE.md's *"SDK keeps **zero heavy deps**"*. `openai` is never imported by `ae/` except in `cli/verify.py:74` — `instrument()` duck-types the call seam and does not need it. `typer` serves only the `aep` CLI. A user who wants tagging pulls the OpenAI SDK, the full Langfuse SDK (with its own httpx/OTel tree) and a CLI framework — against the *"first value ≤ 5 min"* adoption invariant. |
| **`examples/*` are uv workspace members** | root `pyproject.toml:18-23` | The shared `uv.lock` — which CLAUDE.md says every Python service uses — resolves **271 packages** including `langgraph`, `langchain-openai`, `google-adk`, `litellm`, `torch` and `transformers`, because demo agents and the compressor's `[gpu]` extra are in the resolution graph. A service declaring four dependencies (`compressor`) shares a lock carrying the full ML stack. Lock churn from a demo agent can block a service release. |
| **`litellm[proxy]` + `prisma` at the workspace root** | root `pyproject.toml:6-10` | Any root-level `uv sync` installs the entire LiteLLM proxy and Prisma into the shared environment, including for contributors touching only economics. |
| **External `neuroenterprise` Postgres for login** | `apps/dashboard/lib/auth/db.ts:20-33` | The dashboard's only database connection is to a foreign system's `app_user` table. There is no user provisioning, no password reset, and no onboarding path inside AEP — a new operator cannot be created without access to another team's database. `ssl: { rejectUnauthorized: false }` is also hardcoded. |
| **Valkey/Redis as an untimed hard dependency** | `proxy_config.remote.yaml:24-26` | The config's own note: *"An unreachable host **HANGS every completion** (no socket timeout)."* Valkey backs the semantic cache, router state, compression L2 and the iteration-guardrail counters simultaneously. Every other external dependency in the same list degrades gracefully (*"compression no-ops if down"*, *"allows if down"*). This one takes the gateway down, and there is no timeout to mitigate it. |
| **LiteLLM library *internals*, pinned by line number** | `control-plane/routers/cache.py:15-17` | *"the authoritative suppression is this `/model/update` push via LiteLLM's installed DynamicCacheControl channel (verified at `caching_handler.py:147`, litellm 1.89.1)."* An eval-gate enforcement claim rests on a specific line of a third-party file. `litellm[proxy]>=1.89.1` is an open-ended lower bound, so any upgrade can silently invalidate it with no test coverage — and `services/gateway` is not in CI (Appendix B). |
| **`spec_from_file_location` module reloading** | `gateway/callbacks.py:78-92`, `hooks/cache_control_hook.py` | LiteLLM loads callback modules without `sys.modules` registration, so module-level globals are not singletons. The workaround anchors mutable state on the `sys` module object. All live optimization config (`_feature_cache_config`, `_feature_compression_config`, `_feature_model_override`, compression L1) depends on this hack holding across LiteLLM versions. |
| **`google-adk` reached via a private attribute** | `examples/langgraph-integration-guide.md:19` | The documented LangGraph pattern is `ae.instrument(llm.root_async_client)` — reaching into a LangChain private attribute. The guide is honest that no `ae.langgraph` adapter exists, but the pattern is version-brittle and requires wrapping *every node* in `ae.task()`, so the "zero code change" Rung-0 promise does not extend to LangGraph. |
| **Undeclared `ae` + `openai` imports in economics** | `economics/roi_evaluator.py:10, 30`; `economics/pyproject.toml` declares neither | `services/economics/Dockerfile:12` installs only that service's own manifest, so both imports would `ModuleNotFoundError` in the container. Mitigated only by the module being **dead code** (no importers — the live path is `roi_worker.py` via httpx). It is a latent break plus a dead module. |

### F2 — Circular and inverted dependencies

- **gateway → compressor → gateway** (D3). Re-entrant through the same hook chain.
- **economics → gateway → Langfuse → economics.** The ROI path (`roi_worker.py`) makes LLM calls through the gateway; the resulting traces land in Langfuse; economics then reads Langfuse. The analytics service is a producer of the data it analyses, and that spend is tagged `ae.project:default` (`compressor/main.py:243-252`), a bucket `callbacks.py:513-520` describes as excluded from ingestion.
- **AIE → economics → gateway**, while **AIE → gateway** directly for the eval judge and **AIE → CP → gateway** for apply. Four paths into the gateway, one per service, with no shared client, retry policy or budget.
- **Ownership inversion:** AIE writes `action_items`, `action_item_history` and `discovered_agents` directly, and creates `project_features` (D5) — all tables the Control Plane is declared to own. CP is the sole *schema* owner but not the sole *writer*, contradicting its stated role.
- **Cross-router private import:** `control-plane/routers/agents.py:24` imports `RegisterAgent` and `_predict_roi_baseline` from `routers.discovery` — a private symbol across router modules, which is why an agent registration on the request path triggers a synchronous LLM ROI call (`:139-160`).

### F3 — The dependency that caps the whole product

Langfuse Cloud is the sole analytics backend by decision (ADR-0001), and its trace-scan API is the ceiling in Part B. The read-model migration was the right mitigation and it half-landed (B5). The specific unmitigated exposure: **every optimization-effectiveness metric, and every savings estimate in every action item, is bounded by a per-query Langfuse page cap that no component measures, reports, or configures centrally.**

---

## Part G — Remediation, Framed by Claim

Each item is written as *"to make this claim true."* Ordered by how much of the product's stated value each unlocks.

### G1 — To make "one-click optimization actions" true (largest gap; ~4–6 weeks)

1. **Pick a lever set and finish it.** Eleven kinds have no apply path (A3). Either implement the Control-Plane handler + gateway mechanism for `reasoning_effort_tuning`, `verbose_output_detection` and the multi-agent family, **or** relabel them in `lib/levers.ts` and the item UI as *"Recommendation — manual change required"* and remove the Apply button. Shipping an Apply button that marks `applied` and does nothing is the single most damaging gap in the product.
2. **Delete or implement `smart_routing`.** Remove the orphan handler at `control-plane/routers/action_items.py:190, 540`, or add a rule that emits `kind="smart_routing"` so the quality router becomes a recommendable lever.
3. **Give `cache_drift` an apply path** or reclassify it as informational — it currently runs a real LLM judge to gate an impossible action.
4. **Add `sample_truncated` / `observations_scanned` to `ActionItemCandidate`** and display it, so an operator can see when an estimate is saturated (E8).

### G2 — To make "quality-safe" true (~2–3 weeks)

5. **Set `quality_risk="eval_required"` on `enable_cache`** (`rules/enable_cache.py:165`) — CLAUDE.md names cache as a gated lever and the rule exempts it. Same for `reasoning_effort_tuning`, `verbose_output_detection` and the three multi-agent rules, whose own UI copy promises a 0.7 gate.
6. **Write a real rubric and replay path per gated kind**, or fail closed. `eval_runner.py:612-625` must not judge with an empty `{candidate_output}`. Minimum viable: for cache, replay the cached response against the fresh one and judge equivalence; for output-shape rules, replay with the proposed `reasoning_effort`/format. If no replay exists for a kind, return 422 "no evaluator for this lever" rather than a meaningless score.
7. **Make the `levers.ts` gate copy match reality** — either implement per-lever thresholds (0.85 for routing, a ROUGE-L check for compression, a 20% cost-reduction floor) or rewrite the strings to state the single 0.7 task-sufficiency gate that actually runs. Remove the pointer to a non-existent Experiment Tracker.

### G3 — To make "quantified" true (~2–3 weeks)

8. **Fix `compute_compression.py:51-56`** to read observation metadata, matching `read_model.py:1163-1171` (D1). Delete the unused `aep_compression_latency_ms` read or emit it from the gateway. Compute a real `eligible_calls` population.
9. **Emit `tokens_saved` on the compression cache-hit paths** (`callbacks.py:318-323, 330-337, 405-415`) by persisting `original_tokens` with the cached entry (D2). Without this, steady-state savings are structurally zero.
10. **Desaturate the savings math** (B2). Derive `calls_per_day` from the uncapped read model (`llm_call_facts`) rather than from the length of a capped Langfuse page walk. This is a small change with the largest single effect on decision quality in the report.
11. **Replace the fixed ±40% `savings_band`** with a band derived from sample size and observed variance, or drop the band and present a single number with an explicit sample-size caveat.
12. **Migrate the four optimization metrics to the read model** (B5): `compression-stats`, `routing-distribution`, `tier-auto-distribution`, `agent-roi`.
13. **Net platform inference cost against reported savings** (E1) — compressor, eval judge, discovery classifier and ROI evaluator spend.

### G4 — To make the compression lever real (~1–2 weeks)

14. **Decide what compresses prompts, then make the repo say so.** Either add `[gpu]` to `services/compressor/Dockerfile` and the compose/dev paths so LLMLingua-2 actually loads, or delete `services/compressor` and document the external `aep-model-hub` Container App as a first-class dependency — with IaC in `deploy/infra/main.bicep`, a health check, a version pin and an owner (D3, D4).
15. **Break the gateway → compressor → gateway cycle** (D3). If the LLM fallback stays, give it a dedicated non-hooked route or a direct provider call so a completion cannot recursively trigger the hook chain.
16. **Reconcile the timeouts:** gateway `_SYS_COMPRESS_TIMEOUT` 30s vs compressor `COMPRESSOR_LLM_TIMEOUT` 120s (D3.4). The caller must not give up before the callee.
17. **Give the compose compressor `LITELLM_URL` and `LITELLM_MASTER_KEY`** (`docker-compose.yml:91-101`) so it is not dead in the default local deployment.

### G5 — To make "MONITOR → OPTIMIZE → IMPROVE" true (~1–2 weeks)

18. **Restore `Improve` to the navigation** (`DemoShell.tsx:17, 25`) — or drop IMPROVE from the product positioning. A commented-out nav group is not a decision.
19. **Wire the four stale Governance stubs to the APIs that already exist** (C2): `tag-compliance`, `agent-guardrail-coverage`, `cost-per-outcome`, `GET /agents`. Same for the two `agents/page.tsx` stubs backed by shipped session APIs. This is the highest value-per-hour work in the report — the backends are built, tested and already in use.
20. **Schedule `untagged_spend`** (A5). Add it to `scheduler.py`'s project-level rule list; it is currently an unused import.
21. **Surface `truncated` on Overview, Optimize, Tail Risk and Agents**, and remove the two hardcoded `truncated: false` literals in `overview/page.tsx:464, 583` (B3).

### G6 — Dependency hygiene (~1–2 weeks)

22. **Move `openai` and `typer` to SDK optional extras** (`ae[cli]`, `ae[openai]`) to honour the zero-heavy-deps invariant (F1).
23. **Remove `examples/*` from the uv workspace** and give them their own lock, so a demo agent's LangChain bump cannot churn the lock shared by production services (F1).
24. **Declare `ae` and `openai` in `economics/pyproject.toml`, or delete `roi_evaluator.py`** — it is dead code with undeclared imports (F1).
25. **Put a socket timeout on the Valkey path**, or document it as a hard single point of failure with an availability target. It is the only dependency in the deployed stack that does not degrade gracefully (F1).
26. **Replace the `caching_handler.py:147` line-number claim with a test** and pin `litellm` to a compatible range (F1). Add `services/gateway` and `packages/ae-sdk` to CI so the pin is exercised.
27. **Move `project_features` into an Alembic migration** and delete `ensure_project_features_table` (D5).
28. **Decide the fate of the scaffolding:** build and deploy `services/docs` (and fix its drift) or delete it; delete `lib/mockData.ts` and `components/layout/Sidebar.tsx`; remove the RouteLLM remnants and the `tier-frontier` reference; replace the four empty `deploy/terraform/*/README.md` with one note stating Bicep is the only supported IaC (C5).

---

## Appendix A — How to read the two reports together

| Report | Question it answers |
|---|---|
| `functional_gaps_analysis.md` (v1) | *Is what exists safe and correctly guarded?* — 12 Critical / 31 Moderate / 18 Minor, concentrated on authorization, eval-gate bypass, dead credentials, and error handling. |
| `functional_gaps_analysis_v2.md` (this) | *Does what we promised actually exist and work end to end?* — delivery matrix, scan ceilings and savings saturation, promised-vs-shipped, wiring debt, dependency caps. |

Genuine overlaps, with the two framings side by side:

| Topic | v1 framing | v2 framing |
|---|---|---|
| Eval gate | bypassable by 3 unauthenticated paths (C1) | implemented for 2 of 14 kinds; placebo rubric for the rest (A1, A2) |
| Budgets | unauthenticated, key discarded, `action` inert (C7) | no enforcement path was ever written (E2) |
| `compression-stats` | reads the wrong field → permanently zero (C8) | one of four optimize metrics left on the capped path (B5, D1) |
| Feature settings | toggle is global, no audit row (C12) | no read endpoint exists, so the UI cannot show live state (E5) |
| `dismissed` | dead-end with no status guard (C10) | no `reopen` transition was ever written (E6) |

## Appendix B — What CI does not exercise

Relevant here because most of Part D is the kind of drift a test would catch. `.github/workflows/ci.yml` runs on PRs to `release/production` only — not `main`, not `test/dev` (the active integration branch) — and covers `economics`, `action-item-engine`, `control-plane`, `compressor` and the dashboard. It does **not** run: `packages/ae-sdk` (18 test files), `services/gateway` (16 test files — where the hook chain, eval-gate enforcement and compression path live), `opa test deploy/opa` (a written test suite for a policy no request traverses), `scripts/check_pricing_parity.py` (which CLAUDE.md names as the required guard against AIE `rules/_pricing.py` drifting from dashboard `lib/modelPricing.ts`), `pnpm lint`, `pnpm build`, or any Alembic head check.

## Appendix C — Claims I drafted and then withdrew

Recorded so the negative results are reusable, and so the confidence level of Parts A–F is legible.

1. **"8 of 13 rules still use the biased single-page 100-trace cap."** False. The eight rules that bypass `fetch_scoped_traces` implement their own `observations.get_many` pagination with server-side tag filters — arguably a better approach than the shared helper. The real finding is weaker and different: five *uncoordinated, mostly non-configurable* ceilings (B1), and the resulting saturation of the savings math (B2).
2. **"`multi_agent_context_optimization` and `multi_agent_orchestration_optimization` are unregistered orphans, so the meta-rule reads zeros."** False. `multi_agent_optimization.py:33-38` is a facade that invokes both sub-detectors directly via `asyncio.gather`. Their candidates are merged and discarded rather than persisted, so only their `kind` strings are dead — a cleanliness issue, not a functional gap (Part A rows 10–11).
3. **"The LangGraph integration guide promises an `ae.langgraph` adapter that does not exist."** False. `examples/langgraph-integration-guide.md:19` states explicitly that *"there is **no** `ae.langgraph` adapter and **no** SDK change — it is pure usage."* The residual finding is narrower: the documented pattern reaches into a LangChain private attribute and requires per-node `ae.task()` wrapping, so Rung-0's zero-code-change promise does not extend to LangGraph (F1).
