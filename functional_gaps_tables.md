# AEP Functional Gaps — Reference Tables

**Branch:** `functional-gap-review` @ `7d86e2c` · **Date:** 2026-09-01
Companion to `functional_gaps_analysis.md` (v1), `_v2.md` (delivery), `_v3_delta.md` (re-run).

Two corrections to earlier reports are folded in and marked **⚠ CORRECTION**.

---

# Table 1 — Action items: which can be applied, which cannot

An action item is a recommendation the Action-Item Engine writes to Postgres. "Apply" means
the Control Plane can turn it into a real gateway configuration change. There are 14 rule
kinds.

## 1A — Can be applied (4)

| Kind | What it detects | What applying does | How it applies |
|---|---|---|---|
| `prompt_compress` | A feature's average prompt is large (>1500 tokens) and called often (>100/day) — a big static system prompt is being re-sent on every call | Turns on LLMLingua-2 compression for that feature, shrinking the prompt before it reaches the model | CP writes `feature_compression_settings`, pushes to gateway `/internal/compression/update`, and pre-seeds the compression cache with the eval-time compressed prompt |
| `model_downgrade` | More than 50% of a feature's calls use a frontier (most expensive) model tier | Pins that feature to a cheaper tier | CP writes `feature_model_overrides`, pushes to gateway `/internal/model-override/update`; gateway hook 3 rewrites the model per request |
| `enable_cache` | A feature has a low cache-hit rate but high repeated-intent rate — the same question is being asked repeatedly and paid for each time | Enrols the feature in the semantic cache so near-duplicate prompts are served from Valkey | CP writes `feature_cache_settings`, pushes to gateway `/internal/cache/update`; gateway hook 2 injects per-feature threshold/TTL |
| `runaway_risk` ⚠️ | A feature's cost distribution has an extreme tail (p99/p50 ratio) or runaway iteration counts — some tasks cost far more than typical | *Intends* to set a hard budget cap sized at p99 × 1.5 | Generic push to LiteLLM `/key/generate`. **Ineffective:** this mints a brand-new virtual key carrying the budget, and the response is discarded — production traffic uses different keys, so nothing is capped |

## 1B — Cannot be applied — genuine gaps (6 kinds surface an Apply button that does nothing)

Clicking Apply on these reaches `control-plane/routers/action_items.py:225`, logs
`"no _litellm_endpoint — skipping gateway push"`, sets `status='applied'`, stamps
`resolved_at`, writes a history row, and starts counting the item's `est_savings_usd_yr`
toward realised-savings displays. The gateway is unchanged.

| Kind | What it detects | What applying *should* do | Why it can't |
|---|---|---|---|
| `cache_drift` | Cache-hit responses are scoring measurably worse than cache-miss responses — the semantic cache is serving answers that are close enough to match but not good enough to use | Tighten the cache similarity threshold (e.g. 0.92 → 0.94) so fewer marginal matches are served | No CP handler; no gateway channel for per-feature threshold changes independent of enable/disable |
| `batch_candidate` | A usecase runs many times, carries no real-time SLA tag, and looks cron-like/bursty — it could go to a provider Batch API at ~50% cost | Route that usecase to an async batch endpoint | No CP handler; no batch routing exists in the gateway at all |
| `reasoning_effort_tuning` | More than 50% of output tokens are reasoning/thinking tokens — the model is over-thinking relative to the answer it produces | Lower `reasoning_effort` (high → medium) for that feature | No CP handler; no gateway channel for reasoning-effort injection |
| `verbose_output_detection` | Responses containing JSON are wrapped in >20% prose preamble/postamble — paying output tokens for "Here is the JSON you requested:" | Switch the feature to structured-output mode | No CP handler; no gateway channel for `response_format` injection |
| `multi_agent_optimization` | Umbrella card combining the two handoff detectors below — context growing across sub-agent hops and/or parent context duplicated into every spawn | Trim the context passed between sub-agent hops | No CP handler; context trimming would require SDK or orchestration-layer changes, not a gateway config flag |
| `swarm_duplicate_work_detection` | Sibling sub-agents spawned from the same parent are producing >60% near-duplicate outputs — parallel agents redoing each other's work | De-duplicate or serialise the sibling spawns | No CP handler; same reason as above |

## 1C — Detected but the kind is never persisted (2)

| Kind | Status |
|---|---|
| `multi_agent_context_optimization` | Runs as a sub-detector inside `multi_agent_optimization`'s facade (`asyncio.gather` at `multi_agent_optimization.py:33-38`). Its candidate object is read for payload values and then discarded — no action item of this kind is ever written. The `kind=` string is dead. |
| `multi_agent_orchestration_optimization` | Same. |

## 1D — Informational by design — no apply expected (2)

| Kind | What it detects | Intended response |
|---|---|---|
| `governance_gap` | Agents in `llm_call_facts` are missing required attribution tags (feature/team/agent_name/environment/usecase) | Human action: go tag the agent. Payload suggests `block_at_gateway` but no enforcement exists (OPA is out of the chain) |
| `untagged_spend` | A project's share of cost lacking full attribution exceeds 10% | Human action: investigate. **Never runs** — see finding 19 |

## 1E — Orphan

| Kind | Status |
|---|---|
| `smart_routing` | The Control Plane has a **full apply handler** for it (`action_items.py:190, 540`), including a documented `route:quality` sentinel that switches the feature to the quality router. **No rule anywhere emits `kind="smart_routing"`.** The quality router itself works; there is simply no recommendation that reaches it. |

## Summary

| Category | Count | Kinds |
|---|---|---|
| Applies and takes effect | **3** | `prompt_compress`, `model_downgrade`, `enable_cache` |
| Applies but is ineffective | 1 | `runaway_risk` |
| **Dead Apply button** | **6** | `cache_drift`, `batch_candidate`, `reasoning_effort_tuning`, `verbose_output_detection`, `multi_agent_optimization`, `swarm_duplicate_work_detection` |
| Kind never persisted | 2 | the two `multi_agent_*` sub-detectors |
| Informational by design | 2 | `governance_gap`, `untagged_spend` |
| Handler with no producer | 1 | `smart_routing` |

> **⚠ CORRECTION to v2/v3.** Earlier reports said "11 of 14 have no apply path." That count
> was correct but undifferentiated. The precise position: **6** kinds present a functioning
> Apply button that silently does nothing (the real defect), 2 are informational by design
> (not a defect), and 2 never reach the UI at all. The headline stands — 3 of 14 levers work
> end to end — but the remediation target is 6 kinds, not 11.

---

# Table 2 — The eval gate: which levers it actually guards

The gate lives at `services/action-item-engine/domains/eval_gate/`. It only engages when a
rule sets `quality_risk != "none"`. When it engages, `POST /action-items/{id}/apply` returns
HTTP 422 unless a Langfuse score `aep-eval-{id}` ≥ `AEP_EVAL_THRESHOLD` (0.7) exists.

## 2A — Per-rule gate status

| Kind | `quality_risk` | Enters gate? | Dedicated rubric? | Real before/after replay? | Net effect |
|---|---|---|---|---|---|
| `prompt_compress` | `eval_required` | ✅ | ✅ two (trace-replay + abstract) | ✅ replays the same request with the compressed prompt and compares outputs | **Genuinely gated** |
| `model_downgrade` | `eval_required` | ✅ | ✅ | ✅ replays each candidate tier and keeps the cheapest that clears | **Genuinely gated** |
| `cache_drift` | `eval_required` | ✅ | ❌ falls to `default` | ❌ | **Placebo** — runs a real LLM judge on a prompt containing no evidence of the change. Also has no apply path (1B), so it gates an impossible action |
| `enable_cache` | `none` | ❌ | — | — | **Exempt.** Stated reason: *"enabling cache does not change model behavior"* |
| `reasoning_effort_tuning` | `none` | ❌ | — | — | **Deliberately exempted**, citing "ADR-0017" |
| `verbose_output_detection` | `none` | ❌ | — | — | Same |
| `multi_agent_context_optimization` | `none` | ❌ | — | — | Same |
| `multi_agent_orchestration_optimization` | `none` | ❌ | — | — | Same |
| `swarm_duplicate_work_detection` | `none` | ❌ | — | — | Same |
| `multi_agent_optimization` | `none` | ❌ | — | — | Umbrella; inherits exemption |
| `batch_candidate` | `none` | ❌ | — | — | Defensible — changes latency, not output quality |
| `runaway_risk` | `none` | ❌ | — | — | Defensible — a budget cap, no model change |
| `governance_gap` | `none` | ❌ | — | — | Defensible — informational |
| `untagged_spend` | `none` | ❌ | — | — | Defensible — informational |

**2 of 14 kinds are genuinely gated. 1 is gated by a placebo. 11 never enter the gate.**

## 2B — The placebo mechanism, and the team's own record of it

`domains/eval_gate/runner.py:612-625` builds the "after" artifact for two kinds only:

```python
replayed_output = ""
if kind == "model_downgrade":     replayed_output = await _replay(...)
elif kind == "prompt_compress":   replayed_output = await _replay_compressed_prompt(...)
sv, reasoning = await _judge(gw, sample, replayed_output, tier or "")
```

For any other kind the rubric renders with `candidate_output=""` / `new_output=""` — the
judge is shown the original output and asked whether "this optimization" preserves quality,
with nothing to compare against.

**The team found this independently.** Five rule docstrings say so explicitly, e.g.
`multi_agent_context_optimization.py:8-11`:

> *quality_risk: none (ADR-0017: eval_runner has no real replay path for this kind — the
> generic fallback judge never replays a trimmed-context call, so the "eval_required" gate
> was rubber-stamping every candidate. Ships unverified until real replay logic is built;
> see knowledge/decisions/ADR-0017.)*

This reframes the finding in two ways, one better and one worse:

- **Better:** the placebo is known, and the chosen mitigation — mark the lever `none` and
  ship it unverified — is at least honest rather than accidental. It is a documented
  trade-off, not a bug.
- **Worse:** **ADR-0017 does not exist.** The pre-refactor tree contained only ADR-0001
  through ADR-0009 plus a TEMPLATE; `git log --all` finds no ADR-0017 ever committed; and
  `knowledge/` has now been deleted entirely. So five rules justify bypassing the platform's
  single non-negotiable invariant by citing a decision record that was never written and a
  path that no longer exists. There is no approval trail, no stated risk acceptance, and no
  owner for "ships unverified."

## 2C — Two internal contradictions worth resolving

1. **`enable_cache` claims caching cannot affect quality, and `cache_drift` exists to detect
   exactly that.** `enable_cache.py:5` justifies `quality_risk: none` with *"enabling cache
   does not change model behavior."* Strictly true — the model isn't changed. But the
   semantic cache serves a **stored answer to a different-but-similar prompt** at 0.92
   cosine similarity, which changes what the *caller* receives. `cache_drift`'s entire
   purpose is detecting that cache-hit responses score worse than cache-miss ones. The
   codebase therefore ships a rule to detect quality damage from caching and a rule that
   asserts caching cannot cause quality damage.
2. **CLAUDE.md names cache as a gated lever.** *"no cost lever (model downgrade,
   compression, **cache**) ships or auto-applies without a quality guardrail."* The rule sets
   `none`, so cache never reaches the gate — meaning the bypass happens at the source, before
   any of the downstream gate weaknesses matter.

## 2D — Gate strength when it *does* engage

| Control | Value | Issue |
|---|---|---|
| Score threshold | `AEP_EVAL_THRESHOLD` = 0.7 | Single global value; no per-lever thresholds |
| **Score freshness** | `AEP_EVAL_FRESHNESS_HOURS` = **9,999,999 h (~1,141 yrs)** | `gate.py:33`. The same file's SAFETY-CRITICAL comment says "(default 24)". Set in no compose/deploy/env file. Tests `monkeypatch.setenv(..., "24")` to exercise it — so freshness is **tested at 24 h and shipped at effectively infinite** |
| Production-sample floor | `MIN_SAMPLE_SIZE` = 10 | Only applied to `model_downgrade`; waived when a fresh durable score exists |
| Judge model | gateway `tier-low` | Judge calls are themselves un-netted LLM spend |

---

# Table 3 — Limits, ceilings and edges

## 3A — Data-scan ceilings (the "1000 records" class)

One decision (Langfuse-only analytics, ~1000-trace scan ceiling) has become **five
different numbers in three services**. Only one is configurable; only one is visible to users.

| # | Limit | Value | Where | Configurable | Surfaced to user | What it silently caps |
|---|---|---|---|---|---|---|
| L1 | Trace scan per metric query | **1000 traces** | `economics/fetchers.py:41` | ✅ `ECONOMICS_MAX_TRACES` | ✅ `truncated` flag on ~20 endpoints | The 4 Langfuse-path metrics (3B). Honest at the API; discarded by most of the UI |
| L2 | Observation scan | **1000 obs** | `economics/fetchers.py:529` `_OBS_CAP` | ❌ | ❌ | Observation-derived economics fields |
| L3 | AIE shared trace helper | **2000 traces** (20 pages × 100) | `rules/_langfuse_util.py:22` | ❌ | ❌ log warning only | The 3 rules that use the shared helper |
| L4 | AIE score fetch | **5000 scores** | `rules/_langfuse_util.py:23` | ❌ | ❌ | Score-based rules (`cache_drift`) |
| L5 | **Per-rule observation scan** | **1000 obs each** (`_MAX_OBS_PAGES=10` × `_PAGE_SIZE=100`) | copy-pasted into **8 rule files** | ❌ | ❌ | **Every savings estimate.** See 3B |
| L6 | Langfuse page size | 100 | everywhere | ❌ | — | Pagination granularity |

**L5 is the consequential one.** `rules/prompt_compress.py:228,271`:

```python
calls_per_day = len(scoped_obs) / max(window_hours, 1) * 24     # len() capped at 1000
est_savings   = tokens_saved_per_call * input_cost * calls_per_day * 365
```

`calls_per_day` **saturates at 1000**. A feature doing 50,000 calls/day receives the same
`est_savings_usd_yr` as one doing 1,000. That field is the dashboard's sort key, so
prioritisation flattens exactly at the top of the value distribution. The same pattern is in
`model_downgrade.py:140,185`, `multi_agent_context_optimization.py:142,145` and
`multi_agent_orchestration_optimization.py:240`.

Nothing records that saturation occurred: no `sample_truncated` field on the candidate,
nothing on `/scheduler/status`, no UI indicator.

## 3B — Which metrics are still bound by the ceiling

The read-model migration moved 22 metrics to uncapped Postgres (`truncated` is always
`False` there — `read_model_metrics.py:17-19`). Four were left on the capped Langfuse path,
and they are the four that measure whether optimization worked.

| Metric | Still capped | Feeds |
|---|---|---|
| `/metrics/compression-stats` | ✅ 1000 traces | Optimize page compression panels |
| `/metrics/routing-distribution` | ✅ | Routing/tier views |
| `/metrics/tier-auto-distribution` | ✅ | `TierAutoDistributionPanel` (the one component that *does* show the truncation warning) |
| `/metrics/agent-roi` | ✅ | Agents page |

## 3C — Truncation visibility in the UI

| Surface | Shows `truncated`? |
|---|---|
| `TierAutoDistributionPanel` | ✅ *"Window truncated at the 1000-trace scan ceiling — counts are a lower bound"* |
| Attribution → Breakdown | ✅ *"⚠ 1,000-trace cap hit — values may be approximate"* |
| Platform Admin → cost-per-task | ✅ |
| **Overview** | ❌ **hardcodes `truncated: false`** at `features/overview/components/OverviewView.tsx:290, 409` |
| **Optimize / Tail Risk / Agents / Governance** | ❌ never referenced |
| Overview BFF fallback | ❌ asserts `truncated: false` on data it never fetched (`app/api/metrics/overview/route.ts:37-49`) |

## 3D — Detection thresholds (what makes a rule fire)

Useful as an edge inventory: every one is a single global default with no per-project tuning.

| Rule | Threshold | Default |
|---|---|---|
| `prompt_compress` | mean input tokens / calls per day | 1500 / 100 |
| `model_downgrade` | frontier model share | 50% |
| `enable_cache` | cache-hit rate / repeated-intent rate | `CACHE_HIT_THRESHOLD` / `CACHE_INTENT_THRESHOLD` |
| `cache_drift` | miss-score minus hit-score | `CACHE_DRIFT_THRESHOLD` |
| `reasoning_effort_tuning` | reasoning-token share | 0.5 |
| `verbose_output_detection` | non-JSON preamble share | 0.2 |
| `multi_agent_context_optimization` | hop-over-hop input growth | 1.5× |
| `multi_agent_orchestration_optimization` | parent→child verbatim overlap | 0.5 |
| `swarm_duplicate_work_detection` | sibling output similarity | 0.6 |
| `untagged_spend` | untagged cost share | 0.1 |
| `batch_candidate` | occurrence count + batchability confidence | `BATCH_MIN_COUNT` / `BATCH_CONFIDENCE_THRESHOLD` |
| `runaway_risk` | tail ratio / p99 iterations | `RUNAWAY_TAIL_RATIO_T` / `RUNAWAY_P99_ITER_N` |
| **All rules** | minimum savings to surface | **$120/yr** (`MIN_SAVINGS_USD_YR`) |
| **All rules** | savings confidence band | **fixed ±40%** (`savings_band`, `low_factor=0.6`, `high_factor=1.4`) — unrelated to sample size, variance, or truncation |

## 3E — Timeouts and operational edges

| Limit | Value | Issue |
|---|---|---|
| OPA policy call | **0.05 s** | `opa_hook.py:37`. Module docstring says 0.5 s. Fail-open by default → a `default deny` policy behind a 50 ms fail-open client is a *default allow* in practice. Currently moot: OPA is out of the callback chain |
| OPA hard cap | **$1.00 per call**, global static | `deploy/opa/data/aep.json`. No per-project limits; nothing writes `PUT /v1/data/aep/limits` |
| Compressor call — gateway side | **30 s** (`AEP_SYS_COMPRESS_TIMEOUT`) | The caller gives up before the callee |
| Compressor call — compressor side | **120 s** (`COMPRESSOR_LLM_TIMEOUT`) | So large system prompts ship uncompressed *and* the cache never populates |
| User-prompt compression floor | 2000 est. tokens | Below this, user prompts are never compressed; tool-role messages never at all |
| Semantic cache similarity | 0.92 (system) / **0.8 (UI default)** | `ControlsPanel.tsx:27` pre-fills 0.8 — accepting the form silently loosens the cache |
| Per-rule execution timeout | 60 s | `governance_gap` was previously disabled for exceeding it |
| Rule evaluation interval | 3600 s | `RULE_EVAL_INTERVAL_SECONDS` |
| Dashboard → backend proxy | 15 s | `PROXY_UPSTREAM_TIMEOUT_MS` |
| AIE DB pool | max 3 connections | shared Azure PG has ~50 slots |
| Session lifetime | 8 h, stateless | no revocation; logout only clears the cookie |
| Valkey/Redis | **no socket timeout** | `proxy_config.remote.yaml:24-26`: *"An unreachable host HANGS every completion."* The only dependency that does not degrade gracefully |

---

# Table 4 — Critical findings, explained for a non-code reader

Only the findings requested: 1, 2, 3, 4, 5, 7, 13, 14, 15, 16, 18, 19.

| # | Finding | What is actually going on | Business consequence |
|---|---|---|---|
| **1** | **6 optimizations have a working Apply button that changes nothing** | AEP's job is to detect waste and then fix it on one click. Detection works for all 14 rules. But only 3 have code in the Control Plane that translates the recommendation into a real gateway setting. For six others — batching, reasoning-effort tuning, verbose-output trimming, multi-agent handoff trimming, swarm de-duplication and cache-threshold tightening — the Apply button is fully wired in the UI, the API returns success, the item is marked "applied", and **the gateway is never touched**. See Table 1B | An operator applies a recommendation, sees it succeed, and believes the saving is banked. It isn't. Worse, applied items feed the "captured savings" figure, so the dashboard reports money saved that was never saved. Three of the six lever tabs on the Optimize page are in this state |
| **2** | **The quality gate protects 2 of 14 optimizations, and the cache lever is exempt at source** | The "golden rule" is that no cost-cutting change ships without proving quality didn't drop. That check works properly for prompt compression and model downgrade — the system re-runs the same request the new way and has an LLM judge compare old vs new output. For everything else there is no re-run, so the judge is handed the *original* output and asked whether "this optimization" preserved quality, with nothing to compare against. The team found this themselves and responded by marking those rules "no quality risk", so they skip the gate entirely and, in their words, "ship unverified". Separately, `enable_cache` was marked "no quality risk" on the grounds that caching doesn't change the model — yet a *different* rule (`cache_drift`) exists specifically to detect quality damage caused by caching. See Table 2 | Cost levers that alter what the model receives or returns can go live with no quality evidence. The written justification points at "ADR-0017" — **a decision record that was never created**, in a `knowledge/` folder that has since been deleted. So there is no approval trail and no named owner for the decision to ship unverified |
| **3** | **A passing quality score never expires — the window is ~1,141 years** | When a lever passes the gate, the score is stored with a timestamp, and the gate is supposed to reject scores older than a freshness window. The default window is set to 9,999,999 hours. The comment five lines above the constant says the default is 24 hours. The environment variable that would override it is set in no deployment file. The test suite sets it to 24 in order to test the logic | A quality result from March can unlock an apply in September, after the prompt has been rewritten and the model repointed. The protection is *tested* at 24 hours and *shipped* at effectively infinite — so the test suite passes while validating a configuration nobody runs |
| **4** | **Compression savings always read as zero** | The gateway records how many tokens compression saved. It writes those figures into one location in Langfuse; the endpoint that reports compression effectiveness reads a *different, older* location. A second reader (the Postgres read-model) was updated to the new location; this one wasn't. On top of that, once a compressed prompt is cached — which is the normal steady state, since compressions are cached permanently — the gateway stops emitting a savings figure at all | The single number that proves the platform's core value reports 0 tokens saved, 0% coverage, 0 ratio, indefinitely. An operator looking at the Optimize page would reasonably conclude compression doesn't work and turn it off. The more effective the cache, the closer reported savings get to zero |
| **5** | **Savings estimates stop growing above 1,000 calls/day, so the priority list is wrong at the top** | Each rule estimates annual savings as *tokens saved per call × price × calls per day × 365*. "Calls per day" is measured by counting the calls the rule fetched — and the fetch is hard-capped at 1,000 records. So any feature above ~1,000 calls/day is counted as exactly 1,000. See Table 3A | A feature doing 50,000 calls/day is valued identically to one doing 1,000 — a 50× understatement. Because the dashboard sorts recommendations by estimated savings, **the ranking is flattest precisely where the money is**. The cheap-to-fix, high-volume wins do not rise to the top. Nothing tells the operator the number was capped |
| **7** | **Budgets can be created but nothing enforces them** | Four independent breaks. (a) Setting a budget calls LiteLLM to create a new API key carrying that budget — and the key is thrown away, so real traffic (which uses different keys) is never subject to it. (b) The budget is written to a Postgres table that no component ever reads. (c) The "Action on Exceed: block / warn" dropdown is stored and never sent anywhere — no `warn` path exists at all: no webhook, no alert, no counter. (d) The one component with a real cost cap (OPA) is switched off — see finding 8 in the full report | "Budget enforcement" is in AEP's one-line product description. A finance owner sets a $500/month cap on a team, sees "Budget created and pushed to gateway", and is not protected. Trying to lower it later is impossible — there is no edit or delete, so they create a second contradictory row and cannot remove either |
| **13** | **Dismissing an already-applied recommendation strands live configuration with no way back** | *What is being dismissed:* an action item — the recommendation card on the Optimize page. Its lifecycle is: **open** → **applied** (setting is live in the gateway) → **reverted** (setting removed, item back to open); or **open** → **dismissed** (rejected and hidden). "Dismiss" is the reject/X control. *The defect:* Dismiss does not check the item's current status. Revert only accepts items whose status is exactly `applied`. So dismissing an already-applied item moves it to `dismissed` while its gateway setting stays live — and Revert now refuses to touch it, because the status is no longer `applied`. There is no reopen or un-dismiss endpoint anywhere in the API or UI | The natural operator instinct — "I don't want this any more, dismiss it" — is the one action that makes the change permanent. A model downgrade or compression setting stays live on production traffic, the recommendation disappears from the list, and recovery requires hand-written SQL plus a manual gateway push. The UI offers Apply, Dismiss and Revert side by side with no status-based disabling |
| **14** | **Giving one project its own policy limit accidentally blocks 100% of that project's traffic** | *Background:* OPA is the policy engine. It holds a rulebook and a settings file. The settings file has a `default` block, and can optionally hold a per-project block to override one value for one tenant. The rulebook checks four things per request: cost cap, allowed models, required tags, allowed topics. For each check, the intended logic is "use this project's value if it has one, otherwise use the default". *The defect:* the "otherwise" is written as *"does this project have **any** settings block at all?"* rather than *"does this project have **this specific** setting?"*. So the moment you create a project block for **one** value — say a higher cost cap — the other three checks find no project-level value **and refuse to fall back to the default**, because a project block now exists. Those checks return "undefined", and the rulebook's master rule is `default allow := false`. Every request from that project is denied | You attempt a routine, documented operation — raise one tenant's cost ceiling — and instead take that tenant's entire AI workload offline with 403s. The failure is silent in review: the settings file looks correct and the rulebook looks correct; only the interaction breaks. This is currently dormant only because OPA is switched off; it becomes live the moment policy enforcement is restored |
| **15** | **The cache switch is global, and the settings screen always shows the wrong state** | Two related defects in Settings → Controls. (a) The Semantic Cache toggle sends no project or feature — the request has no tenant field at all — so one operator's change applies across every tenant on the gateway. (b) There is no API to *read* current cache/compression settings, so the panel cannot show reality. It hardcodes its initial display to Off / similarity 0.8 / TTL 3600 on every page load, regardless of what is actually configured. The system default similarity is 0.92, so the pre-filled 0.8 is also wrong | An operator opens Settings to check whether caching is on for their project. It always says Off. They switch it On to "turn it on for us" — and change the cache behaviour for **every tenant**, at a looser similarity threshold than the platform default, with no record of who changed it or what it was before |
| **16** | **The uncapped-data migration covered cost reporting and skipped optimization reporting** | The 1,000-record ceiling (finding 5) was solved for most metrics by moving them off Langfuse onto a Postgres table with no cap — 22 metrics migrated. Four were left behind: compression effectiveness, routing distribution, tier-auto distribution, and agent ROI. Those four are precisely the metrics that answer "did the optimization work?" | The half of the platform that reports **spend** is accurate at any scale. The half that reports **value delivered** silently under-reports above 1,000 records. Combined with finding 4, the compression lever is both uncapped-in-theory and unmeasured-in-practice |
| **18** | **Aspirational quality-gate promises are still in the code, but are not shown to users** ⚠ **CORRECTED** | `lib/levers.ts` defines a `validateGate` string per lever promising things that do not exist: an "Experiment Tracker in Governance", "eval score ≥ 0.85 on shadow traffic", "ROUGE-L ≥ 0.90", and "≥20% cost reduction before shipping". None are implemented — there is no A/B or experiment tracking anywhere, no shadow-traffic mechanism, and no ROUGE metric; there is one global 0.7 threshold. *Correction:* v2 and v3 stated these are displayed to the operator before applying. **They are not.** The only render site is the Optimize page, and that block is commented out (`app/(demo)/optimize/page.tsx:288-294`); nothing else reads the field | Downgraded from critical to minor. There is no false promise on screen today. What remains is misleading specification inside the codebase — a developer reading `levers.ts` would reasonably believe per-lever thresholds and an experiment tracker exist. The underlying capability gap (no per-lever thresholds, no A/B, no ROUGE) is real and is covered by findings 2 and 3 |
| **19** | **The untagged-spend rule never runs, so untagged cost never appears as an actionable item** | *What the scheduler is:* a background timer (APScheduler) inside the Action-Item Engine. Every hour (`RULE_EVAL_INTERVAL_SECONDS`, default 3600) it walks every active project and feature, executes each rule, and writes the resulting recommendations to Postgres. Its heartbeat is visible in the dashboard beneath the action-item table — "Last run … · Next run … · Found N items". *The defect:* `untagged_spend` is imported at the top of `scheduler.py` and then never added to either rule list, so it is never executed on the hourly cycle. Its only entry point is a manual debug endpoint. *Where its output should appear:* **Overview → Opportunities**, as a dollar-valued row (it is not in the hidden-kinds list, so it would render), and **Governance → open action items** (that page is currently removed from the navigation). *What is still visible:* **Attribution → Tag Compliance** tab, which reads separate metric endpoints and works fine | Tag *coverage percentages* are visible on the Attribution page. What is missing is the actionable, dollar-valued "you have $X of untagged spend this window" item on the Overview page. This matters more than it sounds: the six-tag contract is enforced in the SDK, but the base-URL-only adoption path (the advertised 5-minute onboarding) uses no SDK. With OPA off and gateway fallback tagging removed, **nothing detects untagged spend on any automatic path** — the server-side half of the tagging contract is unenforced and unreported |

## Corrections carried in this document

| Finding | Change |
|---|---|
| **18** | **Downgraded critical → minor.** The `validateGate` promises are not rendered; the only render site is commented out. v2 and v3 asserted they are shown to operators — that was wrong. |
| **1** | **Refined.** "11 of 14 have no apply path" is arithmetically right but conflates three cases. The actionable defect is **6** kinds with a dead Apply button; 2 are informational by design and 2 never reach the UI. |
| **2** | **Reframed.** The placebo rubric is a *known, documented trade-off* (five rule docstrings), not an accidental bug — but the cited authority, ADR-0017, was never written, and `knowledge/` has since been deleted. |
