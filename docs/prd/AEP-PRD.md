# AEP — Agent Economics Platform

## Product Requirements Document · v1.0

> **Every dollar your AI spends — explained, optimized, and made safe to cut.**
>
> AEP is the FinOps layer for LLM applications. One base-URL swap gives you cost attribution down to the agent, a stream of quantified savings actions, and a quality gate that refuses to ship any saving that would hurt your users.

| | |
|---|---|
| **Owner** | AEP Product |
| **Status** | Living document |
| **Audience** | Leadership, engineering, finance, prospective customers |
| **Last updated** | 2026-09-25 |
| **Interactive version** | [`AEP-PRD.html`](./AEP-PRD.html) · **Printable** [`AEP-PRD.pdf`](./AEP-PRD.pdf) |

**At a glance:** 6 canonical tags on every call · ~40 cost & risk metrics · 14 optimization rules · 1 golden rule (no saving ships without a passing eval) · ≤ 5 minutes to first value.

---

## Contents

1. [The problem](#1--the-problem)
2. [The idea: a closed loop](#2--the-idea-monitor--optimize--improve)
3. [Who it is for](#3--who-it-is-for)
4. [Why it is different](#4--why-it-is-different)
5. [How it works — the journey of one request](#5--how-it-works)
6. [How everything wires together](#6--how-everything-wires-together)
7. [The optimization catalogue](#7--the-optimization-catalogue)
8. [The eval gate](#8--the-eval-gate)
9. [The first five minutes](#9--the-first-five-minutes)
10. [Where we are today](#10--where-we-are-today)
11. [Requirements](#11--requirements)
12. [Roadmap](#12--roadmap)
13. [Success metrics](#13--success-metrics)
14. [Risks and mitigations](#14--risks-and-mitigations)
15. [Glossary](#15--glossary)
16. [Is this the product you needed?](#16--is-this-the-product-you-needed)

---

## 1 · The problem

**AI spend is the fastest-growing line item nobody can explain.** Teams ship LLM features quickly. The bill arrives monthly as one number per provider. Nobody can say which product, team, feature or agent caused it — let alone which of the thousand daily calls quietly cost 40× the median.

```mermaid
flowchart LR
  A[Product A<br/>chat assistant] --> P((LLM Providers))
  B[Product B<br/>document summarizer] --> P
  C[Internal agents<br/>swarm of sub-agents] --> P
  P --> I["Monthly invoice<br/><b>$184,320</b><br/>???"]
```

| Symptom | What it feels like |
|---|---|
| **No attribution** | Finance sees a provider total. Engineering sees request logs. Nobody sees "Feature X on Team Y spent $12k, 60% of it from one runaway agent". |
| **Savings are scary** | Everyone knows a cheaper model or a shorter prompt would save money. Nobody dares flip the switch, because nobody can prove quality won't drop. |
| **Tail risk is invisible** | Averages look fine. The p99 task — a loop that never terminates, a context that doubles every hop — blows the budget and hides inside the average. |

> **The gap in the market.** Spend dashboards tell you *what happened*. Provider consoles tell you *how much*. Nothing tells you *what to do next, how much it will save, and whether it is safe* — and then lets you do it in one click.

---

## 2 · The idea: MONITOR → OPTIMIZE → IMPROVE

AEP sits between your applications and the model providers. Because every call passes through it, it can measure everything, detect waste, and — crucially — change the configuration that caused the waste. That is what makes it a loop, not a report.

| Stage | What happens |
|---|---|
| **MONITOR** | Attribute every dollar to a project, environment, team, feature, use case and agent. Compute cost per *task* (not per call), cost per outcome, and tail-risk percentiles. |
| **OPTIMIZE** | Fourteen rules continuously scan the data and emit **action items**: *"Compress prompts for Feature X — saves ~$3,100/month — quality risk: needs eval."* |
| **IMPROVE** | An operator clicks **Apply**. AEP runs a quality eval first. If the score clears the threshold, the change is pushed live. If not, the apply is refused. |

```mermaid
flowchart LR
  subgraph M[MONITOR]
    m1[Tag every call] --> m2[Compute cost / task<br/>tail risk, attribution]
  end
  subgraph O[OPTIMIZE]
    o1[14 rules scan] --> o2[Quantified action items<br/>with quality_risk label]
  end
  subgraph I[IMPROVE]
    i1{Eval gate<br/>score ≥ 0.7 & fresh?} -->|pass| i2[Control Plane<br/>pushes config live]
    i1 -->|fail| i3[HTTP 422<br/>refused]
  end
  m2 --> o1
  o2 --> i1
  i2 -.measured effect.-> m1
```

**Product promise:** quantified, quality-safe, one-click savings — an executable queue, not a slide deck of recommendations.
**Adoption promise:** zero code change to start — point your OpenAI-compatible client at AEP's gateway URL and attribution begins immediately.

---

## 3 · Who it is for

<details>
<summary><b>FinOps / Finance lead</b> — "Show me who spent what, and what we can do about it."</summary>

You open the Overview. Spend is split by project → team → feature → agent. Untagged spend is flagged as a governance item, not buried. The Action Items queue shows the top five levers ranked by monthly savings, each with its quality-risk badge. You forward the two "no risk" items to engineering.

**You get:** chargeback-ready attribution, tail-risk per feature, a savings pipeline with a number on it.
</details>

<details>
<summary><b>Engineering lead</b> — "I want to cut cost without a quality regression landing on my desk."</summary>

An item says *"Downgrade Feature `summarize-ticket` from frontier to mid tier — est. $4,200/mo."* You click **Run eval**. AEP replays real recent requests through the cheaper model, scores them against a rubric, and reports 0.83. You click **Apply**; the gate checks the score is fresh and above threshold; the Control Plane pushes the override live. Had the score been 0.62, Apply would have been refused with a clear reason.

**You get:** confidence — savings that arrive with evidence attached.
</details>

<details>
<summary><b>Platform engineer</b> — "One place writes gateway config. Everything else reads."</summary>

You never hand-edit the LiteLLM config again. The Control Plane is the sole writer; it pushes to the gateway first (source of truth), mirrors to Postgres second, and tells you loudly via a response header if the mirror failed. Policy (OPA), caching (Valkey) and compression (LLMLingua-2) are sidecars in a known callback chain. If any is down, traffic keeps flowing.

**You get:** a governed, observable gateway with one audit trail for every configuration change.
</details>

<details>
<summary><b>CTO / CFO</b> — "Is AI spend under control, and is it getting more efficient?"</summary>

One number trends down: cost per successful task. One trends to zero: unattributed spend. One counter goes up: realized savings, each backed by a before/after measurement. And one rule you can repeat to the board: *nothing that cuts cost ships without passing a quality eval.*

**You get:** governance you can state in a sentence, efficiency you can chart.
</details>

---

## 4 · Why it is different

**The novelty is not the dashboard — it is the gate.**

| # | Design decision | Why it matters |
|---|---|---|
| 1 | **Eval-gated cost levers (golden rule)** | No model downgrade, compression or cache change ships unless a *fresh* quality score for that specific item clears the threshold (default 0.7). Enforced in code — the apply endpoint returns HTTP 422 — not in a policy doc. |
| 2 | **Action items, not insights** | Each item is an executable object: kind, scope (project + feature), dollar estimate, quality risk ∈ {none, eval_required, high}, and a payload the Control Plane can apply and revert. |
| 3 | **Cost per task, not per call** | Agentic systems make dozens of calls per user-visible task. AEP collapses calls into tasks, so cost/task and tail risk describe what users actually experience. |
| 4 | **One writer, many readers** | The Control Plane is the only service that changes gateway configuration or runs migrations. Gateway first, Postgres mirror second, warning header if the mirror fails. |
| 5 | **Fail-open everywhere** | Policy down → allow. Compressor down → original prompt. Rule crashes → no items, scheduler lives. Backend slow → serve stale. AEP is never why your product is down. |
| 6 | **Rung-0 adoption** | First value in five minutes with no code change beyond the URL. The SDK is optional, has zero heavy dependencies and makes no network calls on the hot path. |

### How AEP compares

| Capability | Provider console | Spend dashboard / observability | DIY scripts | **AEP** |
|---|---|---|---|---|
| Attribution to team / feature / agent | Per API key | Yes, if you tag | Partial | **Yes — 6 enforced tags** |
| Cost per task (not per call) | No | Rarely | Custom | **Native unit** |
| Tail-risk percentiles per feature | No | Sometimes | Custom | **p50/p75/p90/p99** |
| Quantified savings recommendations | No | Generic tips | No | **14 rules with $ estimates** |
| One-click apply that changes live routing | No | No | Risky | **Yes — via Control Plane** |
| Quality gate before any saving ships | No | No | No | **Yes — the golden rule** |
| Measured (not projected) savings | No | No | No | **Yes — loop closes via MONITOR** |

---

## 5 · How it works

### The journey of one request

```mermaid
sequenceDiagram
  autonumber
  participant App as Your app (SDK or base-URL swap)
  participant GW as AEP Gateway (LiteLLM proxy)
  participant OPA as Policy (OPA)
  participant Cache as Semantic cache (Valkey)
  participant Comp as Compressor (LLMLingua-2)
  participant LLM as Model provider
  participant LF as Langfuse (traces + scores)
  App->>GW: chat.completions + 6 tags
  GW->>OPA: allowed? (fail-open)
  OPA-->>GW: allow
  GW->>Cache: near-duplicate prompt?
  Cache-->>GW: miss
  Note over GW: model-override hook (applied downgrade / route:quality)
  GW->>Comp: compress prompt (if feature enrolled)
  Comp-->>GW: shorter prompt
  GW->>LLM: request
  LLM-->>GW: response + usage
  GW->>LF: trace with tags, cost, tokens, compression stats
  GW-->>App: response
```

Steps 2–7 are the *callback chain*: each hook is optional and degrades open. The trace at step 10 is what MONITOR reads.

### The six tags — the vocabulary of attribution

| Tag | Meaning |
|---|---|
| `ae.project` | Which product or tenant is paying |
| `ae.environment` | prod / staging / dev — test traffic never pollutes prod cost |
| `ae.team` | Who owns it — the chargeback line |
| `ae.feature` | The user-facing capability; the unit at which optimizations apply |
| `ae.usecase` | Finer intent inside a feature ("summarize" vs "translate") |
| `ae.agent_name` | Which agent or sub-agent made the call — essential for swarm analysis |

Missing tags fail fast client-side (SDK) and surface server-side as an `untagged_spend` governance item. The names never change.

### From traces to economics

```mermaid
flowchart TD
  T[Trace in Langfuse] --> R[Read-model<br/>llm_call_facts in Postgres]
  R --> K["Collapse calls → tasks (task key)"]
  K --> C1[Cost per task]
  K --> C2[Cost per outcome]
  K --> C3[Tail risk p50 / p75 / p90 / p99]
  K --> C4[Attribution splits<br/>project → team → feature → agent]
  C1 & C2 & C3 & C4 --> D[Dashboard + ~40 metrics endpoints]
```

A checkpoint floor guarantees metrics never include half-ingested data.

---

## 6 · How everything wires together

**Seven components, one direction of authority.** Traffic flows down through the gateway; insight flows into the engines; authority to change anything passes through exactly one door — the Control Plane.

```mermaid
flowchart TB
  subgraph EDGE["1 · Your side"]
    APP["Your application<br/>base-URL swap or @ae.task SDK"]
  end
  subgraph DATA["2 · Data plane — every call passes here"]
    GW["Gateway :4000<br/>LiteLLM proxy · 6-hook callback chain"]
    OPA["OPA :8181<br/>policy"]
    VK["Valkey :6379<br/>semantic cache"]
    COMP["Compressor :8004<br/>LLMLingua-2"]
    PROV["Model providers<br/>Gemini · Azure OpenAI · more"]
  end
  subgraph INSIGHT["3 · Insight plane — MONITOR + OPTIMIZE"]
    LF["Langfuse Cloud<br/>traces · eval scores"]
    ECO["Economics :8001<br/>~40 metrics · 8 domains"]
    AIE["Action-Item Engine :8002<br/>14 rules · owns the eval gate"]
  end
  subgraph CONTROL["4 · Control plane — IMPROVE"]
    CP["Control Plane :8003<br/>SOLE config writer · migrations"]
    PG[("PostgreSQL<br/>control state · read-model")]
  end
  subgraph UX["5 · Experience"]
    DASH["Dashboard :3000<br/>Next.js · BFF proxy"]
  end
  APP --> GW
  GW --> PROV
  GW <-.-> OPA
  GW <-.-> VK
  GW <-.-> COMP
  GW -- "trace per call" --> LF
  LF --> ECO
  LF --> AIE
  ECO --> AIE
  ECO <--> PG
  AIE <--> PG
  CP <--> PG
  AIE == "apply (eval-gated)" ==> CP
  CP == "push live config" ==> GW
  DASH --> ECO
  DASH --> AIE
  DASH --> CP
```

Thin arrows are runtime data. Dotted arrows are optional sidecars (fail-open). The two thick arrows are the only path that changes gateway behaviour — and it runs through the eval gate and the sole writer. Not shown: `ae-contracts`, the build-time package where the model rate card is authored once and generated into the Action-Item Engine and the Dashboard; CI fails if either copy is stale.

| Component | Port | Plain-language role |
|---|---|---|
| **Gateway** | 4000 | The front door. A LiteLLM proxy your app talks to instead of the provider. Six-hook pre-call chain: policy, semantic cache, per-feature model override, agent registration, quality-route decision, compression. Emits a trace per call. |
| **Economics** | 8001 | The measuring instrument. Ingests traces into a Postgres read-model, collapses calls into tasks, serves ~40 metrics across 8 domains (cost, tail risk, usage, attribution, agent ROI, overview, compliance, ingestion). Two connection pools so ingestion never starves the dashboard. |
| **Action-Item Engine** | 8002 | The brain. A scheduler runs 14 rules, emits action items with dollar estimates and quality-risk labels, and exposes `trigger-eval` and `apply`. Apply refuses (422) without a fresh passing eval. Single worker, guarded by a database advisory lock. |
| **Control Plane** | 8003 | The only hand on the dial. Sole writer of gateway config and sole migration runner. Gateway first, Postgres mirror second; 502 on gateway failure, 200 + `X-AEP-Warn` on mirror failure. Versioned and revertible. |
| **Compressor** | 8004 | The prompt slimmer. LLMLingua-2 sidecar, enrolled per feature by an action item; degrades to the original prompt if unavailable. |
| **Dashboard** | 3000 | The cockpit. Next.js 15; all backend calls via a BFF proxy so the browser never sees service URLs or keys. Feature domains: overview, attribution, action items, playground. |
| **SDK + ae-contracts** | — | The thin edge and the shared truth. `pip install ae` injects the six tags, wraps work as tasks with `@ae.task`, enforces local guardrails with no network calls. `ae-contracts` authors the rate card once; codegen renders it into each consumer. |
| **Infra** | — | OPA (policy, default deny in policy, fail-open at gateway) · Valkey (semantic cache, router state) · PostgreSQL (standard, provider-neutral) · Langfuse Cloud (sole trace/eval backend today). |

---

## 7 · The optimization catalogue

Fourteen rules, each watching for one pattern of waste. Status is honest.

| Rule | Detects | Applying does | Quality risk | Status today |
|---|---|---|---|---|
| `enable_cache` | Same question asked repeatedly and paid for every time | Enrols the feature in the semantic cache | none | ✅ Live end-to-end |
| `model_downgrade` | Feature routes most calls to the most expensive tier | Pins the feature to a cheaper tier | eval_required (real replay per tier) | ✅ Applies, gated, measured |
| `prompt_compress` | Large static prompt re-sent every call | Turns on LLMLingua-2 for the feature | eval_required (compressed vs original) | 🟡 Applies, gated; savings read 0 (field mismatch) |
| `runaway_risk` | Extreme cost tail (p99 ≫ p50) or runaway iterations | *Intends* a budget cap at p99 × 1.5 | none | 🟡 Applies but mints a new key — ineffective until budget enforcement lands |
| `cache_drift` | Cached answers score worse than fresh ones | Tighten similarity threshold | eval_required | 🔴 Detect only — no CP handler |
| `batch_candidate` | Bursty, no-SLA use cases that could run on Batch API at ~50% | Route to async batch endpoint | none | 🔴 Detect only — no batch routing |
| `reasoning_effort_tuning` | >50% of output tokens are reasoning tokens | Lower reasoning effort | none | 🔴 Detect only |
| `verbose_output_detection` | Prose wrapped around JSON output | Switch to structured-output mode | none | 🔴 Detect only |
| `multi_agent_optimization` | (Umbrella) context growth across hops + parent context duplicated per spawn | Trim handoff context | none | 🔴 Detect only — needs SDK/orchestration support |
| `multi_agent_context_optimization` | Context balloons hop-over-hop | Feeds umbrella item | none | ⚪ Sub-detector, to be promoted |
| `multi_agent_orchestration_optimization` | Orchestrator copies whole context into each spawn | Feeds umbrella item | none | ⚪ Sub-detector, to be promoted |
| `swarm_duplicate_work_detection` | Sibling agents produce >60% near-duplicate outputs | De-duplicate or serialise spawns | none | 🔴 Detect only |
| `governance_gap` | Agents missing required tags | Human action; optional block at gateway once policy is in chain | — | ✅ Signal |
| `untagged_spend` | >10% of a project's cost lacks full attribution | Human action | — | 🟡 Signal; not currently scheduled |

> **Reading the badges honestly.** Three levers apply and take effect live today (cache, downgrade, compression); two are measured end-to-end. The rest detect and quantify correctly but need their *apply* wiring in the Control Plane — that wiring is the core of the roadmap, and it reuses the same gate and single-writer path the live levers already prove out.

---

## 8 · The eval gate

**How a saving earns the right to ship.** Small, isolated, enforced at the API — the Apply button cannot bypass it, and neither can a script.

```mermaid
flowchart TD
  A[Operator clicks Apply<br/>on action item 42] --> B{quality_risk?}
  B -->|none| G[Control Plane applies]
  B -->|eval_required / high| C{Fresh score<br/>aep-eval-42 exists?}
  C -->|no| X1["HTTP 422 — 'Run eval first'"]
  C -->|yes| D{score ≥ threshold<br/>default 0.7?}
  D -->|no| X2["HTTP 422 — 'Quality below bar: 0.62'"]
  D -->|yes| E{score age ≤<br/>AEP_EVAL_FRESHNESS_HOURS?}
  E -->|no| X3["HTTP 422 — 'Score stale, re-run eval'"]
  E -->|yes| G
  G --> H[Push to gateway first,<br/>then mirror to Postgres]
  H --> I[Item marked APPLIED;<br/>effect measured by MONITOR]
```

| Step | What happens |
|---|---|
| **1 · Run eval** | AEP samples recent real requests for the feature, replays them under the proposed change, scores outputs against a rubric with an LLM judge. The mean becomes score `aep-eval-{id}`. |
| **2 · Gate** | Apply checks: the score exists, clears the threshold, and is fresh. Any failure → HTTP 422 with the reason. No override flag. |
| **3 · Apply & verify** | The Control Plane pushes the change live and records a version. MONITOR measures actual before/after cost. Revert is one click. |

> ⚠️ **Why "fresh" matters — and the fix at the top of the roadmap.** A score from six months ago says nothing about today's prompts or traffic. The gate is designed to expire scores after 24 hours. The shipped default currently makes that window effectively infinite (the code comment says 24, the tests assume 24, the constant is 9,999,999). Restoring the 24-hour default is a one-line change and the first item in Phase 0. Until then, deployments must set `AEP_EVAL_FRESHNESS_HOURS=24` explicitly.

---

## 9 · The first five minutes

| When | What |
|---|---|
| **0:00** | **Swap the base URL.** Point your OpenAI-compatible client at the AEP gateway with an AEP-issued virtual key. Traffic flows as before. |
| **0:30** | **Traffic is attributed.** Every call is traced with cost and tokens. Tags come from headers or key metadata; anything missing appears as a governance item. |
| **2:00** | **Open the dashboard.** Spend by project, team, feature, agent; tail-risk per feature; cost per task. |
| **5:00** | **First action item.** Typically `enable_cache` or `untagged_spend`. You have a number and a button. |
| **Rung 1** | **Add the SDK.** `pip install ae`, `ae.init()` before building your client, `@ae.task` around units of work. Cost per task and multi-agent analysis light up. |
| **Rung 2** | **Turn on the loop.** Run evals, apply gated levers, watch realized savings accrue, set budgets and policies per feature. |

```mermaid
flowchart LR
  R0["Rung 0 · Base-URL swap<br/>attribution + metrics"] --> R1["Rung 1 · Thin SDK<br/>task-level cost, guardrails"] --> R2["Rung 2 · Closed loop<br/>eval-gated applies, budgets"]
```

---

## 10 · Where we are today

**An honest scorecard.** The MONITOR layer and the gate mechanism are real and tested; the apply wiring and several advertised controls are the work ahead.

| Capability area | Progress |
|---|---|
| MONITOR — attribution, metrics, tail risk | `█████████░` 90% |
| OPTIMIZE — detection rules emitting quantified items | `████████▌░` 85% |
| IMPROVE — eval gate mechanism | `████████░░` 80% |
| IMPROVE — apply paths wired (3 of 14 live) | `██░░░░░░░░` 21% |
| Measured savings loop (2 of 14 fully closed) | `█▌░░░░░░░░` 14% |
| Governance — budgets, policy in chain | `██░░░░░░░░` 20% |
| Security & multi-tenancy | `█▌░░░░░░░░` 15% |
| Platform quality — refactor, codegen, tests, resilience | `████████▌░` 85% |

| Area | What is true today | Status |
|---|---|---|
| Six-tag attribution | Enforced in SDK, promoted to traces, surfaced as governance items when missing | ✅ Shipped |
| Economics metrics | ~40 endpoints, 8 domains; cost/task, cost/outcome, tail-risk; read-model with checkpoint flooring | ✅ Shipped |
| Eval gate mechanism | Isolated module; HTTP 422 enforcement; real replay for downgrade and compression | ✅ Shipped |
| Control Plane as sole writer | Gateway-first, Postgres mirror, warning header; versioned, revertible | ✅ Shipped |
| Live levers | `enable_cache`, `model_downgrade`, `prompt_compress` change live routing | ✅ Shipped |
| Shared rate card (ae-contracts) | Authored once, generated into AIE and Dashboard; CI fails on drift | ✅ Shipped |
| Dashboard | Next.js 15, BFF proxy, feature domains, 26 test files | ✅ Shipped |
| Fail-open resilience | Policy outage allows; rules never crash the scheduler; stale-serve | ✅ Shipped |
| Eval freshness | Logic exists, tested at 24h; shipped default effectively infinite | 🔴 Open · high severity |
| Compression savings measurement | Gateway writes one field, Economics reads another → reads 0 | 🟡 Partial |
| Compressor in production | Model not installed in prod image; prod points at external container | 🟡 Partial |
| Runaway / budget cap | Detection works; apply mints a new key rather than capping live traffic | 🟡 Partial |
| Apply paths for remaining levers | 8 kinds have no Control Plane handler | 🔴 Open |
| Budget enforcement | Advertised; not implemented | 🔴 Open |
| Policy (OPA) in deployed chain | Policy and tests exist; hook absent from both deployed gateway configs | 🔴 Open |
| Control Plane authentication | Mutations incl. key minting unauthenticated; admin role not enforced | 🔴 Open |
| Tenant isolation (RLS) | Policies exist but inert (ENABLE not FORCE; permissive without GUC) | ⚪ By design v0.2 |
| PII redaction | Content reaches Langfuse unredacted; no collector layer | ⚪ Deferred |
| CI coverage | Tests only; no dashboard lint/build gate | 🔴 Open |

---

## 11 · Requirements

Priorities: **P0** must hold for the product promise to be true · **P1** completes the loop · **P2** scales it.

### MONITOR — attribution & economics

| ID | Requirement | Priority | Status |
|---|---|---|---|
| M-1 | Every LLM call carries the six canonical tags; missing tags fail fast client-side and surface as governance items server-side | P0 | ✅ |
| M-2 | Cost, tokens and latency attributed per project → environment → team → feature → usecase → agent | P0 | ✅ |
| M-3 | Cost per task (calls collapsed by task key) and cost per outcome are first-class metrics | P0 | ✅ |
| M-4 | Tail risk p50/p75/p90/p99 per feature and agent, with p99/p50 ratio | P0 | ✅ |
| M-5 | Metrics never include partially-ingested data (checkpoint floor on every read-model query) | P0 | ✅ |
| M-6 | Compression and routing statistics are measured from the same field the gateway writes | P1 | 🔴 |
| M-7 | Realized savings per applied item are reported as observed before/after deltas | P1 | 🟡 |
| M-8 | Analytics scale beyond the ~1000-trace scan ceiling (OLAP store) | P2 | 🔵 Planned |

### OPTIMIZE — detection & action items

| ID | Requirement | Priority | Status |
|---|---|---|---|
| O-1 | Rules run on a schedule, exactly once per interval, and never crash the scheduler | P0 | ✅ |
| O-2 | Every action item carries kind, scope, estimated monthly savings, quality_risk ∈ {none, eval_required, high}, apply payload | P0 | ✅ |
| O-3 | Savings estimates use the single shared rate card; drift fails CI | P0 | ✅ |
| O-4 | All 14 rules are scheduled and persist their items (incl. `untagged_spend` and both multi-agent sub-detectors) | P1 | 🟡 |
| O-5 | Items are deduplicated and have a lifecycle: open → evaluating → applied → verified / reverted / dismissed | P1 | ✅ |

### IMPROVE — eval gate & apply

| ID | Requirement | Priority | Status |
|---|---|---|---|
| I-1 | Apply is refused (HTTP 422) for any eval_required/high item without a passing score ≥ threshold | P0 | ✅ |
| I-2 | Passing scores expire after 24 hours by default; a stale score never unlocks an apply | P0 | 🔴 one-line fix |
| I-3 | Evals replay real recent requests under the proposed change with a dedicated rubric per lever kind | P0 | 🟡 downgrade, compress |
| I-4 | Control Plane is the sole writer of gateway config; gateway-first, mirror-second, warning header on mirror failure | P0 | ✅ |
| I-5 | Every lever kind has an apply handler and a revert handler in the Control Plane | P1 | 🔴 3 of 14 |
| I-6 | Budget caps apply to live traffic keys and enforce at the gateway | P1 | 🔴 |
| I-7 | Compression runs a real LLMLingua-2 model in production, or the external model hub is formally the sole compressor | P1 | 🟡 |

### Governance, security & tenancy

| ID | Requirement | Priority | Status |
|---|---|---|---|
| G-1 | Policy (OPA) evaluates every call in the deployed gateway chain; outage fails open unless configured closed | P1 | 🔴 |
| G-2 | All Control Plane mutations require a service credential; virtual-key minting is never anonymous | P1 | 🔴 |
| G-3 | Dashboard enforces the admin role for apply/revert/config actions | P1 | 🔴 |
| G-4 | Row-level security is forced and the tenant GUC set on every connection — cross-tenant reads impossible | P2 | 🔵 Planned |
| G-5 | Prompt and completion text is redacted before leaving the customer boundary | P2 | 🔵 Planned |

### Adoption & developer experience

| ID | Requirement | Priority | Status |
|---|---|---|---|
| A-1 | First value (attributed spend visible) within 5 minutes via base-URL swap only | P0 | ✅ |
| A-2 | SDK adds no heavy dependencies and makes no network calls on the hot path | P0 | ✅ |
| A-3 | Framework integrations are optional and duck-typed | P0 | ✅ |
| A-4 | The single prose doc (CLAUDE.md) states only what the deployed system does | P0 | 🔴 |
| A-5 | CI gates dashboard lint and build in addition to tests | P0 | 🔴 |

### Non-functional requirements

| Quality | Requirement |
|---|---|
| **Availability** | AEP is never the reason a customer's product is down. Every sidecar degrades open; gateway added p50 latency < 30 ms excluding compression. |
| **Correctness** | Savings figures reproducible from rate card + trace data. No metric double-counts calls as tasks. Structural tests enforce the checkpoint floor and codegen freshness. |
| **Auditability** | Every config change is versioned, attributable to an item and operator, revertible. Gate refusals logged with reason. |
| **Portability** | Standard PostgreSQL, OpenAI-compatible surface, provider-neutral. |
| **Operability** | One command starts the stack locally; health endpoints on every service; single-worker scheduler enforced by lock. |
| **Privacy** | Until redaction ships, deployments treat the tracing backend as inside the trust boundary and document this. |

---

## 12 · Roadmap

Four phases ordered by leverage, not calendar. Each leaves the system strictly safer and more complete than the one before.

```mermaid
flowchart LR
  P0["Phase 0 · Make it safe<br/>24h eval freshness · CI lint+build<br/>truth-correct docs · schedule untagged_spend"]
  P1["Phase 1 · Complete the loop<br/>apply+revert for all levers · fix compression measurement<br/>real LLMLingua-2 · budget enforcement · OPA in chain"]
  P2["Phase 2 · Trust & tenancy<br/>authenticate Control Plane · admin role<br/>FORCE RLS + tenant GUC · PII redaction"]
  P3["Phase 3 · Scale<br/>OLAP store · OTel collector<br/>multi-provider · learned router · distillation tier"]
  P0 --> P1 --> P2 --> P3
```

### Phase 0 — Make it safe *(small · immediate)*

- **Eval freshness default → 24h.** One constant in the gate module; remove the test fixture that papers over it; set the env var in deploy templates. Closes the highest-severity gap.
- **CI gates for the dashboard.** Lint and build alongside tests.
- **Documentation truth.** Correct the four load-bearing claims in the single prose doc (policy chain, budget enforcement, SDK deps, control-plane key).
- **Schedule `untagged_spend`.**

*Exit:* a stale score cannot unlock an apply; CI fails on a lint error; the docs describe the deployed system.

### Phase 1 — Complete the loop *(the product)*

- **Apply + revert for every lever.** Control Plane handlers and gateway channels for cache threshold, batch routing, reasoning effort, structured output; promote the two multi-agent sub-detectors; define SDK-side hooks for context trimming and swarm de-duplication.
- **Compression measurement.** Align the trace field the gateway writes with the one Economics reads.
- **Real compression in production.** Ship the model in the compressor image, or formally designate the external hub and delete the dead path.
- **Budget enforcement.** Caps on the keys that carry live traffic, enforced at the gateway; remaining budget in the dashboard. Turns `runaway_risk` into a control.
- **Policy in the chain.** Restore the OPA hook to both deployed gateway configs.

*Exit:* 14 of 14 rules complete detect → gate → apply → effect → measure; realized-savings view shows observed deltas.

### Phase 2 — Trust & tenancy *(before real multi-tenant use)*

- Authenticate every Control Plane mutation; wire the existing control-plane key through AIE and the dashboard BFF.
- Enforce the admin role for apply / revert / config.
- FORCE row-level security and set the tenant GUC on every connection.
- Introduce a redaction layer for prompt/completion content.

*Exit:* a penetration test cannot mint keys, apply items, or read another tenant's rows without credentials.

### Phase 3 — Scale *(end-state architecture)*

- OLAP store (e.g. ClickHouse) past the ~1000-trace ceiling.
- OTel collector spine so any tracing backend can be swapped in.
- Multi-provider routing across OpenAI, Anthropic, Azure, Gemini.
- Learned router picking the cheapest model predicted to clear quality per request.
- Offline distillation registered as a tier the downgrade rule can target.

*Exit:* analytics over months of traffic; routing decisions per request.

---

## 13 · Success metrics

| Metric | Definition | Target |
|---|---|---|
| Time to first value | First request through gateway → first attributed spend visible | ≤ 5 minutes |
| Attribution coverage | Share of spend carrying all six tags | ≥ 95% per project |
| Loop completeness | Rules completing detect → gate → apply → effect → measure | 14 / 14 |
| Realized savings | Sum of observed before/after deltas for applied items | ≥ 15% of addressable spend in first quarter of use |
| Quality incidents from applied levers | Applied items reverted for user-visible regression | 0 unlocked by a stale or missing eval |
| Tail compression | p99 / p50 cost-per-task for features with runaway items applied | Reduced ≥ 50% |
| Gateway overhead | Added p50 latency excluding compression | < 30 ms |
| Governance drift | Config changes made outside the Control Plane | 0 |

---

## 14 · Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| A stale eval unlocks a harmful apply | Quality regression with a green badge | Phase 0 fix; freshness enforced in code; env override documented |
| Savings are projections that don't materialise | Loss of trust with finance | Report only observed before/after; label estimates until verified |
| Eval judge is itself an LLM | Noisy or biased scores | Dedicated rubric per lever; minimum sample size; configurable threshold; scores stored for audit |
| Trace backend scan ceiling | Metrics blind beyond ~1000 traces per window | Postgres read-model today; OLAP store in Phase 3 |
| Gateway as single point of failure | Customer outage | Fail-open hooks; stateless proxy; horizontal scaling; idempotent pushes |
| Unauthenticated Control Plane in shared deployment | Anyone on the network mints keys / changes config | Network isolation now; Phase 2 authentication |
| Un-redacted content in tracing backend | Privacy / compliance exposure | Contractual boundary today; redaction layer in Phase 2 |
| Documentation drift | Contributors build on false premises | Single prose doc; CI-checked generated artifacts; Phase 0 truth pass |

---

## 15 · Glossary

| Term | Meaning |
|---|---|
| **Action item** | A concrete, quantified saving with a button: kind, scope, dollar estimate, quality-risk label, apply payload. |
| **Eval gate** | The check that refuses to apply a saving unless a fresh quality score clears the threshold. |
| **Lever** | A configuration change that reduces cost: cheaper model, compressed prompt, cache, batch routing, budget cap. |
| **Task** | A user-visible unit of work that may involve many LLM calls. AEP measures cost per task. |
| **Tail risk** | How much worse the expensive outliers (p90, p99) are than the typical case (p50). |
| **Gateway** | The proxy your app talks to instead of the model provider. Where AEP observes and intervenes. |
| **Control Plane** | The single service allowed to change gateway configuration. |
| **Fail-open** | If a helper (policy, cache, compressor) is unavailable, traffic proceeds without it. |
| **Rung 0** | The zero-code adoption path: swap the base URL, get attribution. |

---

## 16 · Is this the product you needed?

Tick what is true for you:

- [ ] Our AI bill arrives as one number and we cannot say which team, feature or agent caused it.
- [ ] We know a cheaper model or a shorter prompt would save money, but nobody wants to own the quality risk of flipping the switch.
- [ ] Our averages look fine, yet some tasks cost 20–50× the median and we find out after the fact.
- [ ] Recommendations we get are generic — no dollar figure, no button, no evidence.
- [ ] Gateway or routing configuration is edited by hand, by several people, with no versioned audit trail.
- [ ] Adopting a FinOps tool has always meant a rewrite, a heavyweight SDK, or weeks of integration.
- [ ] We need to state our AI cost-governance rule to leadership in one sentence.

> **The one-sentence rule.** *"Every dollar of AI spend is attributed, every saving is quantified, and nothing that cuts cost ships without passing a quality eval."*
>
> That sentence is the product. The MONITOR layer that makes the first clause true is built. The gate that makes the third clause true is built. The roadmap above is the work of making the second clause true for all fourteen levers, and then making the whole thing safe to run for many tenants.
>
> **If you ticked three or more boxes, this is the product you needed.**

---

*AEP — Agent Economics Platform · PRD v1.0 · The code and its tests are the source of truth for implementation status; this document describes intent and current position.*
