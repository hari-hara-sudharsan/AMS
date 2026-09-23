# Functional Gaps Analysis — v3 (delta re-run)

**Branch analysed:** `functional-gap-review` @ `7d86e2c`
**Baseline:** `0e1676e` (the tree v1 and v2 were written against)
**Diff scope:** 290 files, +10,244 / −59,157, 171 deleted, 69 added
**Date:** 2026-09-01

This is a **delta report**. It does not re-issue v1/v2 — it states which findings the
branch fixed, which survived, and what is new. Read it alongside
`functional_gaps_analysis.md` (security/correctness) and
`functional_gaps_analysis_v2.md` (delivery).

---

## Executive Summary

The branch is a **structural refactor (ADR-0010, Phases 1–4) plus a documentation
deletion**. It is well executed: I verified endpoint parity, typecheck and lint, and
found no defect introduced by the split. It is also, deliberately, **not a fix branch** —
the commit prefixes are all `refactor:` and `chore:`, and that is exactly what the code
shows.

**Of the 18 critical findings across v1 and v2, 15 are byte-for-byte unchanged, 2 are
fixed, and 1 is partially fixed.** The entire control-plane, the entire gateway, the OPA
policy, the dashboard auth layer, `compute_compression.py`, `fetchers.py` and `levers.ts`
are untouched — I confirmed this with `git diff --numstat` per file, not by re-reading.

What the refactor *did* change is visibility, and that produced **five new findings**. The
most serious is one I missed in v1/v2 and which the refactor surfaced by moving it into a
file that advertises itself as safety-critical:

> `services/action-item-engine/domains/eval_gate/gate.py:33`
> `_DEFAULT_EVAL_FRESHNESS_HOURS = 9999999`

That is ~1,141 years. Five lines above it, the same file's `SAFETY-CRITICAL` comment
block states *"Every score path is time-scoped by `AEP_EVAL_FRESHNESS_HOURS` (default
24)"* and *"A stale-but-passing eval score must NEVER unlock an apply."* The env override
is set in **no** compose file, deploy script, or env template — and the test suite
monkeypatches it to `"24"` in an autouse fixture in order to exercise the logic. So the
freshness protection is tested at 24 hours and shipped at effectively infinite.

The documentation deletion also changes the character of the drift findings rather than
resolving them. `knowledge/` (including all nine ADRs), `docs/`, `.planning/`,
`services/docs/` and the `examples/` guides are gone; CLAUDE.md is now, by its own
statement, *"the only prose documentation in the repo."* Deleting ADR-0001 did not remove
the 1000-trace ceiling, and the four load-bearing false claims from v1/v2 all survived
into the new CLAUDE.md — now concentrated in the single file every contributor and agent
reads first.

**Net position:** the codebase is meaningfully better organised and marginally leaner in
dependencies. Its functional gaps are where they were. The delivery matrix from v2 Part A
is unchanged: **2 of 14 optimizations complete detect → gate → apply → effect → measure.**

---

## Part 1 — Verification of all 18 critical findings

`unchanged` = the cited file is byte-identical to baseline. `moved` = logic carried
forward verbatim to a new path; re-verified at the new location.

| # | Finding (v1/v2 ref) | Status | Evidence in new tree |
|---|---|---|---|
| 1 | 11 of 14 levers have no apply path | **unchanged** | `control-plane/routers/action_items.py` byte-identical; still 3 `item.kind` branches; still only `enable_cache`/`runaway_risk` set `_litellm_endpoint` |
| 2 | Eval gate real for 2 of 14 kinds; `enable_cache` exempt | **unchanged** | `grep -c 'quality_risk="eval_required"'` → still exactly `prompt_compress`, `model_downgrade`, `cache_drift`. `rules/enable_cache.py:165` still `"none"` |
| 3 | Compression savings unmeasurable (wrong Langfuse field) | **unchanged** | `compute_compression.py` byte-identical; new caller `domains/usage/router.py:731,740` imports the same `compute_compression_stats` |
| 4 | Savings arithmetic saturates at scan ceiling | **unchanged** | `rules/prompt_compress.py`, `_MAX_OBS_PAGES=10` in 8 files, all untouched |
| 5 | Compressor never runs LLMLingua-2; prod uses out-of-repo service | **unchanged** | `compressor/pyproject.toml:18-19` still `[gpu]`-only; `Dockerfile` has no `gpu` reference; `deploy/vm/deploy.sh:84` still points at `aep-model-hub…azurecontainerapps.io` |
| 6 | Budget enforcement does not exist | **unchanged** | `control-plane/routers/budgets.py` byte-identical |
| 7 | OPA removed from gateway callback chain | **unchanged** | `proxy_config.yaml` **and** `proxy_config.remote.yaml` both byte-identical |
| 8 | `X-AEP-API-Key` validated by nobody; `AEP_CONTROL_PLANE_KEY` dead | **moved** | `_proxy.ts` byte-identical. AIE→CP call now at `domains/lifecycle/router.py:384-385` and `:464-465` — still no headers, still no `httpx` exception handling |
| 9 | Gateway `/internal/*` unauthenticated | **unchanged** | `hooks/cache_control_hook.py` byte-identical |
| 10 | CP mutations unauthenticated incl. virtual-key minting | **unchanged** | `virtual_keys.py`, `deps.py` byte-identical |
| 11 | `AUTH_SESSION_SECRET` fallback; `admin` never enforced | **unchanged** | `lib/auth/session.ts`, `middleware.ts` byte-identical |
| 12 | `applied → dismissed` dead end | **moved** | `domains/lifecycle/router.py:415-427` — dismiss still has no status guard; revert at `:463` still requires `applied`; still no `reopen` anywhere |
| 13 | Rego falls back per-entry, not per-field | **unchanged** | `deploy/opa/policies/aep.rego` byte-identical |
| 14 | Cache toggle global; no read-back | **unchanged** | `cache.py`, `compression.py`, `schemas.py` byte-identical; still no `GET` for feature settings |
| 15 | Read-model migration skipped the 4 OPTIMIZE metrics | **unchanged** | `compression-stats`, `routing-distribution`, `tier-auto-distribution`, `agent-roi` still on the Langfuse path (now in `domains/usage/`, `domains/agent_roi/`) |
| 16 | `Improve` commented out of nav; Governance stubs stale | **unchanged** | `DemoShell.tsx:17,25` still commented; `governance/page.tsx` still 8 `WipBlock` references, still fetches only `/metrics/projects` + action items |
| 17 | UI promises Experiment Tracker / shadow traffic / ROUGE-L | **unchanged** | `lib/levers.ts` byte-identical |
| 18 | `untagged_spend` imported, never called | **unchanged** | `scheduler.py:39` is still the only occurrence of `untagged` in the file |

**Also re-verified as surviving:** the `scope_data = row.get("scope", {})` missing
`_parse_jsonb` bug (v1 M7) is now at `domains/lifecycle/router.py:265` — **directly below
line 263, which does use `_parse_jsonb` for `payload`**, in a file that imports the helper
at line 36. The refactor made the inconsistency visually adjacent without resolving it.

---

## Part 2 — What this branch fixed

Credit where due; all three verified.

### ✅ F1 — `roi_evaluator.py` deleted (v2 F1)

`d134701 chore(economics): remove uncalled roi_evaluator.py`. This was the dead module
with undeclared `ae` and `openai` imports that would have `ModuleNotFoundError`'d in the
economics container. Correctly resolved by deletion rather than by adding the dependencies.

### ✅ F2 — `examples/*` removed from the uv workspace (v2 F1)

```toml
[tool.uv.workspace]
members = ["packages/*", "services/*"]     # was: packages/*, examples/*, services/*
```

Verified effect on the shared lock: **271 → 240 packages**, with `langgraph`,
`langchain-openai` and `google-adk` all gone. This was the finding about a demo agent's
dependency bump being able to churn the lock every production service shares.

**Partially fixed:** `torch`, `transformers`, `litellm[proxy]` and `prisma` remain in the
lock — `torch`/`transformers` because the compressor still *declares* the `[gpu]` extra
(which nothing installs, finding #5), and `litellm[proxy]`/`prisma` because they are still
root dependencies in `pyproject.toml`.

### ✅ F3 — Pricing parity properly closed (v2 Appendix B)

`scripts/check_pricing_parity.py` was deleted and replaced by a real codegen pipeline:
`packages/ae-contracts/ae_contracts/pricing.py` (authoring source) →
`rules/_pricing_generated.py` (per-token) + `lib/generated/modelPricing.generated.ts`
(per-1M), with `rules/_pricing.py` retained as a stable facade so no caller changed.

I checked the two things that usually make this kind of change hollow, and both hold:

- **The generated artifact is actually consumed.** `rules/_pricing.py:21` imports from
  `_pricing_generated`; `_model_registry.py:36` and `domains/eval_gate/runner.py:741`
  import through the facade. Nothing reads a hand-maintained table.
- **CI genuinely fails on drift.** `ci.yml` runs `python scripts/sync_contracts.py --diff`.
  I initially flagged this as a gap because CLAUDE.md documents `--check` as the CI mode —
  but `sync_contracts.py:55,58` shows `--diff` *implies* `--check`, and `:91-97` returns
  `1` when stale. So `--diff` is strictly better than `--check`: it fails **and** prints
  what drifted. `ae-contracts` tests were also added to the CI matrix.

This is the one gap from either report that was closed properly rather than deleted around.

---

## Part 3 — New findings

### N1 — The eval gate's freshness window defaults to ~1,141 years, in the file that calls itself safety-critical

`services/action-item-engine/domains/eval_gate/gate.py:25-36`:

```python
# SAFETY-CRITICAL (p5-eval-gate-freshness): the eval gate authorizes applying cost
# levers (e.g. model_downgrade). A stale-but-passing eval score must NEVER unlock an
# apply. Every score path is time-scoped by AEP_EVAL_FRESHNESS_HOURS (default 24) and
# fails closed when the freshness timestamp is missing or the score is too old.
...
_DEFAULT_EVAL_FRESHNESS_HOURS = 9999999

def _get_eval_freshness_hours() -> float:
    return float(os.environ.get("AEP_EVAL_FRESHNESS_HOURS", str(_DEFAULT_EVAL_FRESHNESS_HOURS)))
```

The comment says 24. The constant is 9,999,999 hours. `AEP_EVAL_FRESHNESS_HOURS` appears
in **no** `.yml`, `.yaml`, `.sh`, or `.example` file in the repository — not
`docker-compose.yml`, not `deploy/vm/docker-compose.secure.yml`, not `deploy/vm/deploy.sh`,
not `env.docker.example`. So no environment overrides it.

Worse, the test suite configures around it. `tests/unit/test_eval_gate_freshness.py:26-34`:

```python
@pytest.fixture(autouse=True)
def _clear_eval_cache(monkeypatch):
    # The code default AEP_EVAL_FRESHNESS_HOURS is intentionally very large
    # (effectively no expiry) so demo/long-lived envs keep a passed gate. These
    # tests exercise the freshness LOGIC, so pin an explicit 24h window via the
    # documented env override … matching how a strict prod env is configured.
    monkeypatch.setenv("AEP_EVAL_FRESHNESS_HOURS", "24")
```

The team is honest about the intent, and the reasoning is defensible for a demo. But
*"matching how a strict prod env is configured"* is aspirational — no env is configured
that way. The result is a test suite that proves the freshness mechanism works in a
configuration no deployment uses, and a `SAFETY-CRITICAL` comment that misstates the
shipped default by six orders of magnitude.

**Failure scenario:** a `model_downgrade` on `claims:triage` is evaluated in March and
passes at 0.82. The prompt is rewritten in June and the model is repointed in July. In
September an operator clicks Apply. `_fresh_durable_eval_score` reads
`payload._eval_score_at` from March, computes an age of ~190 days against a 1,141-year
window, and returns the stale score. The gate passes. The lever applies against a system
that no longer resembles what was evaluated — the exact outcome the comment says must
never happen.

This is pre-existing, not introduced here (`0e1676e:routers/action_items.py:172` had the
same constant). I missed it in v1/v2 and should have caught it; the refactor's value is
that isolating the gate into `gate.py` made it visible.

### N2 — The new codegen closed two of three copies of the rate card; the uncovered one is the authoritative one

`packages/ae-contracts` is described as *"**Authoring** source of truth for facts
duplicated across services."* It renders into AIE and the dashboard. There is a **third**
copy it does not cover — `services/gateway/proxy_config.yaml:29-30, 42-43, 55-56` and the
`tier-auto` trio:

```yaml
    model_info:
      metadata:
        tier_name: high
        input_cost_per_token: 0.000005
        output_cost_per_token: 0.000015
```

`scripts/sync_contracts.py` and `ae_contracts/codegen.py` have no `proxy_config` target
(verified: no match for `proxy_config` in either file).

The values currently agree — the rate card's `"5.00"/"15.00"` per-1M maps correctly to
`0.000005/0.000015` per-token across all three tiers, so **there is no live drift today**.
The structural point is what matters: the two copies now guarded by CI drive *rule
estimates* (`est_savings_usd_yr`), while the unguarded copy is what LiteLLM uses to compute
`response_cost` — the number that lands in spend logs, flows into `llm_call_facts`, and
becomes every reported cost figure. **The drift guard covers the estimates and not the
ground truth.** A gateway repricing will silently diverge from the rate card, and because
`_model_registry` warms from the gateway's `/model/info` at boot, the divergence propagates
into AIE at runtime with the guarded table as fallback.

### N3 — The overview BFF now knows Economics is down and says so in a field nothing renders

New in this branch's route shape, `apps/dashboard/app/api/metrics/overview/route.ts:20-49`:

```typescript
const response = await proxyFetch(url.toString())
if (!response.ok) {
  return Response.json(emptyOverview(project, feature, from, to))
}
...
      total_cost_usd: 0,
      task_count: 0,
      truncated: false,
      note: 'Economics Service unavailable; showing empty fallback data.',
```

This is a genuine improvement over the bare `proxyFetchSafe` null (v1 M5) — the payload is
correctly shaped and carries an explicit diagnosis. But a repo-wide search for a consumer
of `.note` across `features/`, `app/` and `components/` returns **nothing**. The field is
written and never read, so the rendered outcome is identical to before: the Overview page
displays `$0.00` spend and `0` tasks during an outage, as fact.

Two smaller issues in the same fallback: `truncated: false` is asserted on data that was
never fetched, and `tail_ratio_threshold: 3` disagrees with the `10.0` the real endpoint
returns — so a fallback render could classify tail-risk differently from a live one.

### N4 — Deleting the documentation removed the record of the constraints, not the constraints

The branch deleted `knowledge/` (INDEX, 13 concept files, **all nine ADRs**, playbooks,
`memory/STATE.md` and `LOG.md`), `docs/` (REQUIREMENTS, DEVELOPER_MANUAL, USER_MANUAL,
STACK, SECURE_DEPLOYMENT_PLAN, OPTIMIZE-TRIGGERS, DOCKER_DEPLOY), `.planning/`,
`services/docs/` (27 files), `.github/copilot-instructions.md`, `.github/instructions/`,
`CONTRIBUTING.md`, `services/gateway/HOW_IT_WORKS.md` and the `examples/` integration
guides.

Two of those deletions resolve v2 findings cleanly: the orphaned `services/docs` Starlight
site (v2 C5) is gone rather than left unwired, and the stale ADR text can no longer
mislead. That is a legitimate way to close a drift finding.

But the deletions do not touch the underlying facts, and three consequences follow:

1. **ADR-0001 is gone; its ceiling is not.** The 1000-trace scan limit, the un-redacted PII
   path, the inert RLS and the deferred-provider scope all still exist in code exactly as
   before. What is gone is the record of the decision, its rationale, and — most
   consequentially — its **revisit triggers** (trace volume >100K/month, tenant count >10,
   any regulatory PII requirement). v2 finding B6 argued those triggers were set two orders
   of magnitude too high; they are now set nowhere. Nothing will prompt the escalation.
2. **CLAUDE.md is now the single point of documentation failure, and it still carries the
   four false claims.** All of these survived into the rewritten file: the gateway described
   as a *"**6-hook callback chain** (opa → …)"* when OPA is absent from both proxy configs
   (finding #7); *"budget enforcement"* in the opening sentence (#6); *"SDK keeps **zero
   heavy deps**"* against seven hard dependencies including `openai` and `typer`; and
   `AEP_CONTROL_PLANE_KEY | AIE → control-plane auth` in the env table, for a variable read
   by zero source files (#8). Previously this drift was spread across many documents most
   readers skipped. It is now concentrated in the one file whose first instruction is *"Read
   this first."*
3. **A small count error, as an indicator.** CLAUDE.md says *"13 rules"*; `rules/` contains
   14 non-private modules and 14 distinct `kind=` strings. Trivial in itself — but it is the
   kind of drift the deleted `knowledge/` tree at least made cross-checkable, and there is
   now no second source to reconcile against.

The stated rationale — *"the code and its tests are the source of truth"* — is sound and I
would not argue against it. It just does not hold for the four claims above, because they
are assertions **about** the code that the code contradicts. Those need to be corrected or
removed, not relocated.

### N5 — CLAUDE.md documents the TSX-split lint trap; CI still does not run the linter

CLAUDE.md's new "Silent-breakage traps" section states:

> *"**Mechanical TSX splits need a lint sweep.** Identifier scanning cannot tell code from
> prose, and will import names matched from comments or JSX text (`Route`, `Loading`,
> `Empty` have all done this). `tsc` does not catch it; `eslint` does."*

This branch performed the largest mechanical TSX split in the repo's history (Phase 4:
four dashboard `features/` domains, ~33 new files). `ci.yml` runs `pnpm run test:run` and
**not** `pnpm lint` or `pnpm build`.

I ran both checks manually rather than assume, and the split is clean:

- `npx tsc --noEmit` → 3 errors, all pre-existing local module-resolution noise in
  `lib/auth/*` (`pg`/`bcryptjs`); both packages *are* correctly declared in
  `package.json:19,37`, so this is an artifact of my invocation, not a defect. No errors in
  any refactored file.
- `npx next lint` → one benign warning:
  `features/attribution/components/AttributionView.tsx:170 — useCallback has unnecessary
  dependencies: 'projects' and 'timeWindow'`.

So there is **no live defect** here — the refactor was done carefully. The finding is that
the mitigation for a trap the team considered important enough to write down is manual, on
the very change type that triggers it, with no CI gate. Adding `pnpm lint` to `ci.yml` is a
two-line change.

---

## Part 4 — Refactor quality assessment

Worth stating plainly, because it is the strongest part of the branch and none of it is a
gap. I checked for the failure modes this kind of refactor usually produces:

| Check | Method | Result |
|---|---|---|
| Economics endpoint parity across the 8-way split | extracted `@router.get/post` paths from `0e1676e:routers/metrics.py` vs all `domains/*/router.py`, sorted, `comm` | **40 → 40, zero lost, zero added** |
| AIE endpoint parity across the 3-domain split | same method on `routers/action_items.py` vs `domains/*/router.py` | **10 → 10, zero lost** |
| FastAPI route-order regression (literal vs parameterized) | read `routers/action_items.py` aggregator | Correct — `eval_gate` mounted before `lifecycle`; a structural test asserts it; the hazard is documented in-file and in CLAUDE.md |
| Type safety after the split | `npx tsc --noEmit` | Clean in all refactored files |
| Lint after the mechanical TSX split | `npx next lint` | One benign `exhaustive-deps` warning |
| Codegen actually wired (not just added) | traced `_pricing_generated` → `_pricing` facade → all call sites | Correctly wired; CI fails on drift |
| Dead code removed rather than orphaned | `roi_evaluator.py`, `_validate_bfs.mts`, `services/docs` | Deleted, not left unreferenced |

The `domains/eval_gate/gate.py` isolation deserves specific credit: extracting the gate so
that *"did this change touch the eval gate?"* is answerable from a diff path is good design,
and it is what made N1 findable.

---

## Part 5 — Revised action plan

The v1 G-series and v2 G-series remain valid and unchanged in priority, since the
underlying code is unchanged. Three additions and one removal:

**Add, at the top of the list — one-line changes with real safety impact:**

1. **Set `_DEFAULT_EVAL_FRESHNESS_HOURS = 24`** in `domains/eval_gate/gate.py:33`, or set
   `AEP_EVAL_FRESHNESS_HOURS` explicitly in `docker-compose.yml`,
   `deploy/vm/docker-compose.secure.yml` and `deploy/vm/deploy.sh`, and delete the
   `monkeypatch.setenv` from the autouse fixture so the tests exercise the shipped default
   (N1). If the long window is genuinely wanted for demo environments, invert it: make 24
   the code default and set the large value in the demo env only.
2. **Add `pnpm lint` and `pnpm build` to `ci.yml`** (N5).
3. **Correct the four false claims in CLAUDE.md** — the OPA hook chain, budget enforcement,
   zero-heavy-deps, and `AEP_CONTROL_PLANE_KEY` (N4). With every other prose file deleted,
   this file's accuracy is now the whole documentation surface.

**Add, medium priority:**

4. **Add `proxy_config.yaml` as a codegen target in `scripts/sync_contracts.py`**, or state
   in `ae-contracts` that the gateway rate card is deliberately out of scope and why (N2).
   The guard currently protects the estimates and not the billed cost.
5. **Render the fallback `note`** in the Overview KPI components, or drop the field (N3).
6. **Preserve the ADR revisit triggers somewhere executable** — e.g. an assertion or a
   scheduled check on trace volume and tenant count. The thresholds were the only mechanism
   that would ever have prompted the OTel/ClickHouse escalation, and they now exist nowhere
   (N4).

**Remove from the plan (done):** v2 G6 items 23 (`examples/*` out of the workspace) and 24
(`roi_evaluator.py`), and the pricing-parity element of Appendix B.

---

## Appendix — Claims I drafted and withdrew during this re-run

Same discipline as v2 Appendix C.

1. **"CI runs `--diff` instead of `--check`, so the contracts drift guard is a no-op."**
   False. `sync_contracts.py:55,58` — `--diff` implies `--check`, and `:91-97` returns 1
   when stale. `--diff` is the better choice of the two.
2. **"`rules/_pricing.py` and `rules/_pricing_generated.py` are a dual source of truth; the
   live importers still read the hand-maintained table."** False. `_pricing.py` was
   converted into a pure re-export facade over `_pricing_generated` (`:21`), which is why no
   caller needed to change. The codegen is genuinely wired.
3. **"`bcryptjs` and `@types/pg` are undeclared, so dashboard login is broken."** False.
   Both are in `package.json:19,37`. The `tsc` errors came from my invocation resolving `pg`
   out of a hoisted parent `node_modules`, not from the project.
4. **"`multi_agent_context_optimization` / `orchestration` became unregistered when the
   scheduler changed."** False — the `scheduler.py` diff is three lines, all import-path
   updates for the eval-gate move. The facade pattern from v2 Appendix C.2 is intact.
