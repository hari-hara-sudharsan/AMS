import type { ModelDistributionItem } from './types'
import { tierForModel } from './model-tiers'

// Action item kind → human-readable display name
export const KIND_DISPLAY: Record<string, string> = {
  enable_cache:    'Semantic Caching',
  cache_drift:     'Context Window Management',
  model_downgrade: 'LLM Routing & Model Tiering',
  batch_candidate: 'Batch Non-Urgent Workloads',
  prompt_compress: 'Prompt Compression',
  runaway_risk:    'Runaway Spend Guardrails',
  governance_gap:  'Governance & Attribution',
  untagged_spend:  'Cost Attribution',
  reasoning_effort_tuning:              'Reasoning Effort Tuning',
  verbose_output_detection:             'Structured Output Adoption',
  multi_agent_context_optimization:     'Multi-Agent Context Optimization',
  multi_agent_orchestration_optimization: 'Multi-Agent Orchestration Optimization',
  multi_agent_optimization:             'Multi-Agent Handoff Optimization',
  swarm_duplicate_work_detection:       'Swarm Duplicate-Work Detection',
}

// Action item kind → effort level badge
export const KIND_EFFORT: Record<string, 'low' | 'medium' | 'high'> = {
  enable_cache:    'low',
  cache_drift:     'low',
  prompt_compress: 'low',
  model_downgrade: 'low',
  batch_candidate: 'medium',
  runaway_risk:    'high',
  governance_gap:  'high',
  untagged_spend:  'high',
  reasoning_effort_tuning:              'medium',
  verbose_output_detection:             'medium',
  multi_agent_context_optimization:     'high',
  multi_agent_orchestration_optimization: 'high',
  multi_agent_optimization:             'high',
  swarm_duplicate_work_detection:       'high',
}

// Shared effort-chip treatment for Overview and Optimize action items.
export const EFFORT_CHIP_CLASS: Record<'low' | 'medium' | 'high', string> = {
  low: 'bg-emerald-50 text-emerald-700',
  medium: 'bg-amber-100 text-amber-700',
  high: 'bg-red-50 text-red-600',
}

// Action item kind → icon emoji
export const KIND_ICON: Record<string, string> = {
  enable_cache:    '🗄',
  cache_drift:     '🏷',
  model_downgrade: '⚡',
  batch_candidate: '📦',
  prompt_compress: '🔑',
  runaway_risk:    '🛡',
  governance_gap:  '📋',
  untagged_spend:  '🏷',
  reasoning_effort_tuning:              '🧠',
  verbose_output_detection:             '📐',
  multi_agent_context_optimization:     '🕸',
  multi_agent_orchestration_optimization: '🧩',
  multi_agent_optimization:             '🕸',
  swarm_duplicate_work_detection:       '🐝',
}

// Effort → sort weight (lower = sorted higher)
const EFFORT_WEIGHT: Record<string, number> = { low: 1, medium: 2, high: 4 }

export function effortSortScore(kind: string, savingsPerYr: number): number {
  const weight = EFFORT_WEIGHT[KIND_EFFORT[kind] ?? 'medium'] ?? 2
  return weight === 0 ? 0 : savingsPerYr / weight
}

// Maps model name → provider label
export function getProvider(modelName: string): string {
  const m = modelName.toLowerCase()
  if (m.includes('claude') || m.includes('anthropic')) return 'Anthropic'
  if (m.includes('gpt') || m.includes('openai') || m.includes('o1') || m.includes('o3')) return 'OpenAI'
  if (m.includes('gemini') || m.includes('google') || m.includes('palm')) return 'Google'
  if (m.includes('mistral')) return 'Mistral'
  if (m.includes('llama') || m.includes('meta')) return 'Meta'
  return 'Other'
}

// Model name → tier. Config-driven: see lib/model-tiers.ts (explicit map +
// NEXT_PUBLIC_MODEL_TIERS env override, with a keyword heuristic fallback).
// Kept as a thin re-export so existing imports keep working.
export function classifyTier(modelName: string): 'frontier' | 'mid' | 'oss' {
  return tierForModel(modelName)
}

export interface TierBreakdown {
  frontier: number        // cost_usd
  mid: number
  oss: number
  total: number
  frontierPct: number
  midPct: number
  ossPct: number
  frontierByProvider: Record<string, number>  // provider → cost_usd within frontier
}

export function classifyTierWithProvider(models: ModelDistributionItem[]): TierBreakdown {
  const breakdown: TierBreakdown = {
    frontier: 0, mid: 0, oss: 0, total: 0,
    frontierPct: 0, midPct: 0, ossPct: 0,
    frontierByProvider: {},
  }

  for (const item of models) {
    const tier = classifyTier(item.model)
    breakdown[tier] += item.cost_usd
    breakdown.total += item.cost_usd
    if (tier === 'frontier') {
      const provider = getProvider(item.model)
      breakdown.frontierByProvider[provider] = (breakdown.frontierByProvider[provider] ?? 0) + item.cost_usd
    }
  }

  if (breakdown.total > 0) {
    breakdown.frontierPct = (breakdown.frontier / breakdown.total) * 100
    breakdown.midPct      = (breakdown.mid      / breakdown.total) * 100
    breakdown.ossPct      = (breakdown.oss       / breakdown.total) * 100
  }

  // Convert frontierByProvider to percentages of total (not just frontier)
  for (const p of Object.keys(breakdown.frontierByProvider)) {
    breakdown.frontierByProvider[p] = breakdown.total > 0
      ? (breakdown.frontierByProvider[p] / breakdown.total) * 100
      : 0
  }

  return breakdown
}

// Currency formatter: full numbers with thousands separators, e.g. $1,000 / $1,234,567
export function fmt(value: number | null | undefined, decimals = 0): string {
  if (value == null) return '--'
  const abs = Math.abs(value)
  // Sub-dollar, non-zero amounts: show enough significant digits so small
  // real spend never collapses to "$0" (e.g. $0.47, $0.0033, $0.00012).
  // Keeps at least cents precision and extends for very small values.
  if (abs > 0 && abs < 1) {
    const sig = Math.min(8, Math.max(2, -Math.floor(Math.log10(abs)) + 1))
    return `$${value.toFixed(sig)}`
  }
  return `$${value.toLocaleString('en-US', { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}`
}

// Canonical currency formatter for Overview / Attribution / Agents: exactly
// 2 decimal places for dollar-scale values, while preserving useful precision
// for sub-dollar spend.
export function fmtUsd3(value: number | null | undefined): string {
  if (value == null) return '--'
  if (value !== 0 && Math.abs(value) < 1) return fmt(value)
  return `$${value.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

// Large number formatter (tokens): 6.5B / 1.2M / 450K
export function fmtTokens(value: number | null | undefined): string {
  if (value == null) return '--'
  if (value >= 1_000_000_000) return `${(value / 1_000_000_000).toFixed(1)}B`
  if (value >= 1_000_000)     return `${(value / 1_000_000).toFixed(1)}M`
  if (value >= 1_000)         return `${(value / 1_000).toFixed(1)}K`
  return String(value)
}

// Signed percentage string: ▲12.4% or ▼4.2% or --
export function fmtPct(value: number | null | undefined, decimals = 1): string {
  if (value == null) return '--'
  const abs = Math.abs(value).toFixed(decimals)
  return value >= 0 ? `▲${abs}%` : `▼${abs}%`
}
