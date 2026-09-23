import type { ActionItemRow } from './types'
import { costPerCall, inputCostPerToken } from './modelPricing'

// Normalize legacy/tier model names to pricing keys (shared across savings helpers).
const PRICING_NORMALIZE: Record<string, string> = {
  'gemini-3.1-pro-preview': 'gpt-5.6-sol',
  'gemini-3-flash-preview': 'gpt-5.6-terra',
  'gemini-3.1-flash-lite': 'gpt-5.6-luna',
  'tier-high': 'gpt-5.6-sol',
  'tier-mid': 'gpt-5.6-terra',
  'tier-low': 'gpt-5.6-luna',
}
const priceKey = (m: string) => PRICING_NORMALIZE[m] ?? m

// Default fallback assumptions (mirrors backend defaults).
const FALLBACK_MODEL = 'gpt-5.6-sol'
const FALLBACK_INPUT_TOKENS = 800
const FALLBACK_OUTPUT_TOKENS = 300

/** The engine's savings uncertainty band: conservative low, point estimate mid,
 *  optimistic high (all annual USD). */
export interface SavingsBand { low: number; mid: number; high: number }

/**
 * Read the backend-computed `savings_band` {low, mid, high} from an item payload.
 * Returns null when the payload doesn't carry one (older items / non-banded kinds).
 * This is the SINGLE SOURCE OF TRUTH for savings — the frontend never recomputes a
 * different headline from pricing; it reads the engine's estimate.
 */
function readSavingsBand(payload: Record<string, unknown> | null | undefined): SavingsBand | null {
  const b = ((payload ?? {}) as Record<string, unknown>)['savings_band'] as
    | Record<string, unknown>
    | undefined
  if (b && typeof b.mid === 'number' && b.mid > 0) {
    const mid = b.mid
    return {
      low: typeof b.low === 'number' ? b.low : mid * 0.6,
      mid,
      high: typeof b.high === 'number' ? b.high : mid * 1.4,
    }
  }
  return null
}

/**
 * Canonical annual savings for an action item — the engine's POINT ESTIMATE.
 *
 * Priority (single source of truth = backend figures; never a divergent client
 * recompute for the headline number):
 *   1. `payload.savings_band.mid` — the engine's point estimate (canonical).
 *   2. `est_savings_usd_yr`       — legacy stored value (engine's conservative low
 *                                    band) for older items with no savings_band.
 *   3. model_downgrade client fallback — only when the engine stored nothing, so
 *      the list isn't $0 for un-backfilled items.
 *
 * Shared by Overview, Optimize, Governance and the detail modal so every surface
 * shows the SAME number.
 */
export function effectiveSavingsYr(item: ActionItemRow): number {
  // Semantic caching carries no real token/model data in the payload, so any
  // dollar figure would be synthetic. Suppress it everywhere (overview totals,
  // group rows, sub-rows) — mirrors effectiveSavingsPer10k returning 0.
  if (item.kind === 'enable_cache') return 0
  const band = readSavingsBand(item.payload)
  if (band) return band.mid
  if (item.est_savings_usd_yr != null && item.est_savings_usd_yr > 0) {
    return item.est_savings_usd_yr
  }
  if (item.kind === 'model_downgrade') {
    const p = (item.payload ?? {}) as Record<string, unknown>
    const currentModel = (typeof p.current_model === 'string' && p.current_model) ? p.current_model : 'gpt-5.6-sol'
    const candidateModel = (typeof p.candidate_model === 'string' && p.candidate_model) ? p.candidate_model : 'gpt-5.6-luna'
    const rawInput = typeof p.mean_input_tokens === 'number' ? p.mean_input_tokens : 0
    const rawOutput = typeof p.mean_output_tokens === 'number' ? p.mean_output_tokens : 0
    const rawCpd = typeof p.calls_per_day === 'number' ? p.calls_per_day : 0
    const meanInput = rawInput > 10 ? rawInput : 800
    const meanOutput = rawOutput > 10 ? rawOutput : 300
    const callsPerDay = rawCpd > 0 ? rawCpd : 50
    const currentCost = costPerCall(priceKey(currentModel), meanInput, meanOutput)
    const candidateCost = costPerCall(priceKey(candidateModel), meanInput, meanOutput)
    if (currentCost != null && candidateCost != null) {
      return Math.max(0, currentCost - candidateCost) * callsPerDay * 365
    }
  }
  return 0
}

/** Effective monthly savings (annual / 12). */
export function effectiveSavingsMo(item: ActionItemRow): number {
  return effectiveSavingsYr(item) / 12
}

/**
 * Real, non-projected savings/cost actually observed in the rule's evaluation
 * window (no extrapolation) — the honest number to lead with, since it can't
 * be wrong the way an annualized projection from a short window can.
 * Returns null when the payload doesn't carry one (older items backfilled
 * without it, or non-observational kinds).
 */
export interface ObservedSavings { costUsd: number; days: number }

export function effectiveObservedSavings(item: ActionItemRow): ObservedSavings | null {
  const p = (item.payload ?? {}) as Record<string, unknown>
  const costUsd = p['observed_cost_usd']
  const days = p['observed_days']
  if (typeof costUsd === 'number' && typeof days === 'number' && days > 0) {
    return { costUsd, days }
  }
  return null
}

/**
 * Savings per 10,000 calls — deterministic, independent of call volume.
 * ALWAYS returns a number (never null). Uses payload data where available;
 * falls back to conservative assumptions (gpt-5.6-sol, 800 input / 300 output)
 * so every kind produces a per-10k figure and no /yr fallback is needed.
 *
 * Derivation per kind:
 *  model_downgrade  — (currentCost - candidateCost) × 10k  [exact, or 800/300 fallback]
 *  batch_candidate  — syncCost × 50% × 10k                 [exact, or gpt-5.6-sol/800/300]
 *  prompt_compress  — tokensSaved × inputCostPerToken × 10k [ratio from preview or 0.3 default]
 *  enable_cache     — repeatedIntentRate × syncCost × 10k   [rate from payload or 0.3 default]
 *  cache_drift      — drift × syncCost × 10k               [drift from payload or 0.05 default]
 *  untagged_spend   — (untagged_cost / untagged_calls) × 10k
 *  runaway_risk     — 0 (risk item, no direct per-call saving)
 *  governance_gap   — 0 (governance item, no direct per-call saving)
 */
export function effectiveSavingsPer10k(item: ActionItemRow): number {
  const p = (item.payload ?? {}) as Record<string, unknown>
  const num = (v: unknown): number | null => (typeof v === 'number' && isFinite(v) ? v : null)

  if (item.kind === 'model_downgrade') {
    const currentModel = (typeof p.current_model === 'string' && p.current_model) ? p.current_model : FALLBACK_MODEL
    const candidateModel = (typeof p.candidate_model === 'string' && p.candidate_model) ? p.candidate_model : 'gpt-5.6-luna'
    const rawInput = num(p.mean_input_tokens) ?? 0
    const rawOutput = num(p.mean_output_tokens) ?? 0
    const meanInput = rawInput > 10 ? rawInput : FALLBACK_INPUT_TOKENS
    const meanOutput = rawOutput > 10 ? rawOutput : FALLBACK_OUTPUT_TOKENS
    const currentCost = costPerCall(priceKey(currentModel), meanInput, meanOutput)
    const candidateCost = costPerCall(priceKey(candidateModel), meanInput, meanOutput)
    if (currentCost != null && candidateCost != null) {
      return Math.max(0, currentCost - candidateCost) * 10_000
    }
    return 0
  }

  if (item.kind === 'batch_candidate') {
    const rawModel = typeof p.current_model === 'string' ? p.current_model
      : typeof p.model === 'string' ? p.model : FALLBACK_MODEL
    const rawInput = num(p.mean_input_tokens) ?? 0
    const rawOutput = num(p.mean_output_tokens) ?? 0
    const meanInput = rawInput > 10 ? rawInput : FALLBACK_INPUT_TOKENS
    const meanOutput = rawOutput > 10 ? rawOutput : FALLBACK_OUTPUT_TOKENS
    const syncCost = costPerCall(priceKey(rawModel), meanInput, meanOutput)
    if (syncCost != null) return syncCost * 0.5 * 10_000
    return 0
  }

  if (item.kind === 'prompt_compress') {
    const modelName = typeof p.model_name === 'string' ? p.model_name : FALLBACK_MODEL
    const sysTokens = num(p.system_prompt_tokens) ?? num(p.mean_input_tokens) ?? FALLBACK_INPUT_TOKENS * 0.5
    // Compression ratio: from preview if available, else backend default 0.3
    const preview = (p.compressed_system_preview ?? p.compressed_user_preview) as Record<string, unknown> | null | undefined
    const ratioAchieved = preview ? num(preview?.ratio_achieved) : null
    const ratio = ratioAchieved != null && ratioAchieved > 0 && ratioAchieved < 1 ? ratioAchieved : 0.3
    const tokensSaved = sysTokens * ratio
    const costPerTok = inputCostPerToken(priceKey(modelName)) ?? inputCostPerToken(FALLBACK_MODEL) ?? 0
    return tokensSaved * costPerTok * 10_000
  }

  if (item.kind === 'enable_cache') {
    // No per-10k cost/savings estimate is shown for semantic caching: the frontend
    // has no real token/model data in the payload, so any figure would be synthetic
    // (FALLBACK_MODEL + 800/300 tokens). Returning 0 suppresses the savings display
    // in the table, drawer, and optimize-page totals/levers.
    return 0
  }

  if (item.kind === 'cache_drift') {
    // drift represents additional hit-rate gain from tightening the threshold
    const drift = num(p.drift) ?? 0.05
    const effectiveDrift = Math.max(0, Math.min(1, drift))
    const syncCost = costPerCall(FALLBACK_MODEL, FALLBACK_INPUT_TOKENS, FALLBACK_OUTPUT_TOKENS)
    return effectiveDrift * (syncCost ?? 0) * 10_000
  }

  if (item.kind === 'untagged_spend') {
    const cost = num(p.untagged_cost_usd) ?? 0
    const calls = num(p.untagged_calls) ?? 0
    if (calls > 0 && cost > 0) return (cost / calls) * 10_000
    return 0
  }

  // runaway_risk, governance_gap: governance/risk items, no direct per-call saving
  return 0
}

/**
 * The {low, mid, high} annual savings band for uncertainty display. Uses the
 * backend `savings_band` when present; otherwise synthesises a ±40% band around
 * the effective point value so the range is always available and internally
 * consistent with `effectiveSavingsYr` (whose value equals `.mid`).
 */
export function effectiveSavingsBand(item: ActionItemRow): SavingsBand {
  const band = readSavingsBand(item.payload)
  if (band) return band
  const v = effectiveSavingsYr(item)
  return { low: v * 0.6, mid: v, high: v * 1.4 }
}
