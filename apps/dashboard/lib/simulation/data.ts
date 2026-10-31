/**
 * Deterministic mock payloads + in-memory state for simulation mode.
 * Shapes mirror lib/types.ts and economics/AIE responses.
 *
 * Every metric is derived from one per-project daily ledger (seeded by project
 * + date), so totals, breakdowns, trends and percentiles stay internally
 * consistent across pages and windows, and the numbers are stable on reload.
 */
import type {
  ActionItemDetailResponse,
  ActionItemHistoryEntry,
  ActionItemRow,
  AgentGateResponse,
  AgentGuardrailCoverageResponse,
  AgentItem,
  AgentROIResponse,
  AttributionBreakdownResponse,
  AttributionTrendResponse,
  BatchResponse,
  BudgetVersion,
  ChargebackResponse,
  ComplianceResponse,
  CompressionStatsResponse,
  CostByFeatureResponse,
  CostHistogramResponse,
  CostPerOutcomeResponse,
  CostPerTaskResponse,
  CostTrendSeriesResponse,
  FeatureSettings,
  MetricsOverviewV2Response,
  ModelDistributionResponse,
  RetrySessionsResponse,
  RoutingDistributionResponse,
  RoutingTableVersion,
  RunawaySessionsResponse,
  SchedulerStatus,
  TagComplianceResponse,
  TailRiskResponse,
  TierAutoDistributionResponse,
  TokenSummaryResponse,
  TrendResponse,
  TrendSeriesPoint,
} from '@/lib/types'

// ─── Project profiles ─────────────────────────────────────────────────────────

interface AgentProfile {
  name: string
  team: string
  feature: string
  usecase: string
  share: number // share of project spend
  taskShare: number // share of project tasks
  taggedPct: number
  breachRatePct: number
  model: 'tier-high' | 'tier-mid' | 'tier-low'
}

interface ProjectProfile {
  key: string
  dailyCostUsd: number // baseline weekday spend at window start
  costPerTaskUsd: number
  growthPct: number // spend growth over 30 days
  usageGrowthPct: number
  successRate: number
  taggedPct: number
  tokensPerTask: number
  inOutRatio: number
  p99Iterations: number
  segments: Array<[string, number]>
  envs: Array<[string, number]>
  models: Array<[string, number, number]> // model, share of calls, share of cost
  agents: AgentProfile[]
}

const PROFILES: ProjectProfile[] = [
  {
    key: 'claims-intake',
    dailyCostUsd: 1_840,
    costPerTaskUsd: 0.0418,
    growthPct: 6.4,
    usageGrowthPct: 13.8,
    successRate: 0.927,
    taggedPct: 95.6,
    tokensPerTask: 3_420,
    inOutRatio: 3.1,
    p99Iterations: 4,
    segments: [['standard', 0.71], ['premium', 0.22], ['commercial', 0.07]],
    envs: [['prod', 0.86], ['staging', 0.1], ['dev', 0.04]],
    models: [['gpt-5.6-sol', 0.34, 0.66], ['gpt-5.6-terra', 0.47, 0.29], ['gpt-5.6-luna', 0.19, 0.05]],
    agents: [
      { name: 'FraudReviewAgent', team: 'claims-ops', feature: 'claims-processing', usecase: 'fraud-review', share: 0.34, taskShare: 0.27, taggedPct: 99.4, breachRatePct: 1.8, model: 'tier-high' },
      { name: 'IntakeSummarizerAgent', team: 'claims-ops', feature: 'claims-processing', usecase: 'intake-summary', share: 0.22, taskShare: 0.31, taggedPct: 98.9, breachRatePct: 0.6, model: 'tier-mid' },
      { name: 'CoverageCheckAgent', team: 'claims-ops', feature: 'coverage-validation', usecase: 'policy-lookup', share: 0.17, taskShare: 0.18, taggedPct: 97.2, breachRatePct: 0.9, model: 'tier-mid' },
      { name: 'AdjusterCopilot', team: 'field-adjusters', feature: 'adjuster-assist', usecase: 'damage-estimate', share: 0.19, taskShare: 0.14, taggedPct: 93.1, breachRatePct: 3.4, model: 'tier-high' },
      { name: 'LegacyIntakeBot', team: 'claims-ops', feature: 'claims-processing', usecase: 'intake-summary', share: 0.08, taskShare: 0.1, taggedPct: 41.0, breachRatePct: 0.0, model: 'tier-low' },
    ],
  },
  {
    key: 'retail-banking',
    dailyCostUsd: 2_610,
    costPerTaskUsd: 0.0284,
    growthPct: 11.2,
    usageGrowthPct: 9.1,
    successRate: 0.954,
    taggedPct: 97.8,
    tokensPerTask: 2_180,
    inOutRatio: 4.2,
    p99Iterations: 6,
    segments: [['retail', 0.64], ['private-banking', 0.21], ['smb', 0.15]],
    envs: [['prod', 0.91], ['staging', 0.07], ['dev', 0.02]],
    models: [['gpt-5.6-sol', 0.22, 0.52], ['gpt-5.6-terra', 0.51, 0.39], ['gpt-5.6-luna', 0.27, 0.09]],
    agents: [
      { name: 'DisputeResolutionAgent', team: 'cards-servicing', feature: 'disputes', usecase: 'chargeback-review', share: 0.29, taskShare: 0.16, taggedPct: 99.1, breachRatePct: 14.6, model: 'tier-high' },
      { name: 'KycVerificationAgent', team: 'onboarding', feature: 'kyc', usecase: 'document-verification', share: 0.24, taskShare: 0.21, taggedPct: 99.6, breachRatePct: 1.2, model: 'tier-mid' },
      { name: 'BankingAssistant', team: 'digital-channels', feature: 'customer-chat', usecase: 'faq-answering', share: 0.31, taskShare: 0.48, taggedPct: 98.2, breachRatePct: 0.4, model: 'tier-mid' },
      { name: 'LoanUnderwritingAgent', team: 'lending', feature: 'underwriting', usecase: 'credit-memo', share: 0.16, taskShare: 0.15, taggedPct: 92.4, breachRatePct: 2.7, model: 'tier-high' },
    ],
  },
  {
    key: 'patient-care',
    dailyCostUsd: 1_120,
    costPerTaskUsd: 0.0563,
    growthPct: -3.1,
    usageGrowthPct: 7.4,
    successRate: 0.912,
    taggedPct: 89.4,
    tokensPerTask: 4_960,
    inOutRatio: 2.6,
    p99Iterations: 5,
    segments: [['inpatient', 0.48], ['outpatient', 0.39], ['telehealth', 0.13]],
    envs: [['prod', 0.82], ['staging', 0.13], ['dev', 0.05]],
    models: [['gpt-5.6-sol', 0.41, 0.72], ['gpt-5.6-terra', 0.38, 0.24], ['gpt-5.6-luna', 0.21, 0.04]],
    agents: [
      { name: 'DischargeSummaryAgent', team: 'clinical-ops', feature: 'discharge', usecase: 'summary-drafting', share: 0.36, taskShare: 0.29, taggedPct: 96.8, breachRatePct: 2.1, model: 'tier-high' },
      { name: 'LabResultTriageAgent', team: 'clinical-ops', feature: 'lab-result', usecase: 'abnormal-flagging', share: 0.27, taskShare: 0.34, taggedPct: 94.3, breachRatePct: 1.4, model: 'tier-mid' },
      { name: 'PriorAuthAgent', team: 'revenue-cycle', feature: 'prior-auth', usecase: 'payer-forms', share: 0.25, taskShare: 0.22, taggedPct: 88.0, breachRatePct: 4.9, model: 'tier-high' },
      { name: 'CareNavigatorBot', team: 'patient-experience', feature: 'scheduling', usecase: 'appointment-routing', share: 0.12, taskShare: 0.15, taggedPct: 61.5, breachRatePct: 0.3, model: 'tier-low' },
    ],
  },
]

export const SIM_PROJECT_KEYS = ['claims-intake', 'retail-banking', 'patient-care'] as const

const ALL_PROJECTS = 'all'
const DAY_MS = 86_400_000
const MAX_SERIES_DAYS = 400

function profileFor(project: string): ProjectProfile | undefined {
  return PROFILES.find((p) => p.key === project)
}

// ─── Deterministic randomness ─────────────────────────────────────────────────

function hashString(s: string): number {
  let h = 2166136261
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i)
    h = Math.imul(h, 16777619)
  }
  return h >>> 0
}

/** Stable pseudo-random value in [0, 1) for a given key. */
function noise(key: string): number {
  let t = (hashString(key) + 0x6d2b79f5) >>> 0
  t = Math.imul(t ^ (t >>> 15), t | 1)
  t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296
}

const round = (n: number, dp = 2): number => {
  const f = 10 ** dp
  return Math.round(n * f) / f
}
const pct = (part: number, total: number, dp = 1): number => (total > 0 ? round((part / total) * 100, dp) : 0)

function daysAgoIso(days: number): string {
  return new Date(Date.now() - days * DAY_MS).toISOString()
}

function hoursAgoIso(hours: number): string {
  return new Date(Date.now() - hours * 3_600_000).toISOString()
}

// ─── Window + ledger ──────────────────────────────────────────────────────────

export function resolveSimWindow(sp: URLSearchParams): {
  project: string
  feature: string
  from: string
  to: string
} {
  const to = sp.get('to') ?? new Date().toISOString()
  const from = sp.get('from') ?? daysAgoIso(7)
  const raw = (sp.get('project') ?? sp.get('project_id') ?? '').trim()
  const project = raw && raw !== ALL_PROJECTS ? raw : 'claims-intake'
  const feature = sp.get('feature')?.trim() || ''
  return { project, feature, from, to }
}

/** Like resolveSimWindow, but an absent project means "all projects". */
function resolveScopedWindow(sp: URLSearchParams) {
  const w = resolveSimWindow(sp)
  const raw = (sp.get('project') ?? sp.get('project_id') ?? '').trim()
  return { ...w, project: raw && raw !== ALL_PROJECTS ? raw : ALL_PROJECTS }
}

interface Ledger {
  series: TrendSeriesPoint[]
  cost: number
  tasks: number
  tokens: number
}

const ledgerCache = new Map<string, Ledger>()

function dailySeries(profile: ProjectProfile, from: string, to: string): Ledger {
  const fromMs = Date.parse(from)
  const toMs = Date.parse(to)
  const start = Number.isFinite(fromMs) ? fromMs : Date.now() - 7 * DAY_MS
  const end = Number.isFinite(toMs) ? toMs : Date.now()
  const startDay = Math.floor(start / DAY_MS)
  const endDay = Math.max(startDay, Math.floor(end / DAY_MS))
  const cacheKey = `${profile.key}|${startDay}|${endDay}`
  const cached = ledgerCache.get(cacheKey)
  if (cached) return cached

  const firstDay = Math.max(startDay, endDay - MAX_SERIES_DAYS)
  const series: TrendSeriesPoint[] = []
  let cost = 0
  let tasks = 0
  let tokens = 0
  for (let day = firstDay; day <= endDay; day++) {
    const date = new Date(day * DAY_MS)
    const iso = date.toISOString().slice(0, 10)
    const dow = date.getUTCDay()
    const weekday = dow === 0 || dow === 6 ? 0.58 : 1 + (dow === 2 || dow === 3 ? 0.06 : 0)
    // Growth anchored to today so the same calendar day always has the same value.
    const daysFromToday = day - Math.floor(Date.now() / DAY_MS)
    const growth = 1 + (profile.growthPct / 100) * (daysFromToday / 30)
    const jitter = 0.9 + noise(`${profile.key}|${iso}|cost`) * 0.2
    // Today is still in progress — only count elapsed hours.
    const partial = day === Math.floor(Date.now() / DAY_MS) ? Math.max(0.05, new Date().getUTCHours() / 24) : 1
    const dayCost = round(profile.dailyCostUsd * weekday * growth * jitter * partial, 2)
    const cptDrift = 1 + (noise(`${profile.key}|${iso}|cpt`) - 0.5) * 0.12
    const dayTasks = Math.max(1, Math.round(dayCost / (profile.costPerTaskUsd * cptDrift)))
    const dayTokens = Math.round(dayTasks * profile.tokensPerTask * (0.94 + noise(`${profile.key}|${iso}|tok`) * 0.12))
    series.push({ date: iso, cost_usd: dayCost, task_count: dayTasks, token_count: dayTokens })
    cost += dayCost
    tasks += dayTasks
    tokens += dayTokens
  }
  const ledger = { series, cost: round(cost, 2), tasks, tokens }
  if (ledgerCache.size > 256) ledgerCache.clear()
  ledgerCache.set(cacheKey, ledger)
  return ledger
}

function profilesInScope(project: string): ProjectProfile[] {
  if (project === ALL_PROJECTS) return PROFILES
  const p = profileFor(project)
  // Unknown projects (e.g. newly registered) get a scaled-down claims profile.
  if (p) return [p]
  const base = PROFILES[0]
  const scale = 0.15 + noise(project) * 0.3
  return [{ ...base, key: project, dailyCostUsd: Math.round(base.dailyCostUsd * scale) }]
}

function scopedLedger(project: string, from: string, to: string): Ledger {
  const ledgers = profilesInScope(project).map((p) => dailySeries(p, from, to))
  if (ledgers.length === 1) return ledgers[0]
  const byDate = new Map<string, TrendSeriesPoint>()
  for (const l of ledgers) {
    for (const d of l.series) {
      const e = byDate.get(d.date) ?? { date: d.date, cost_usd: 0, task_count: 0, token_count: 0 }
      e.cost_usd = round(e.cost_usd + d.cost_usd, 2)
      e.task_count += d.task_count
      e.token_count += d.token_count
      byDate.set(d.date, e)
    }
  }
  return {
    series: [...byDate.values()].sort((a, b) => a.date.localeCompare(b.date)),
    cost: round(ledgers.reduce((s, l) => s + l.cost, 0), 2),
    tasks: ledgers.reduce((s, l) => s + l.tasks, 0),
    tokens: ledgers.reduce((s, l) => s + l.tokens, 0),
  }
}

/** Agents in scope with their absolute spend/tasks for the window. */
function scopedAgents(project: string, from: string, to: string) {
  return profilesInScope(project).flatMap((p) => {
    const l = dailySeries(p, from, to)
    return p.agents.map((a) => ({
      ...a,
      project: p.key,
      cost_usd: round(l.cost * a.share, 2),
      task_count: Math.round(l.tasks * a.taskShare),
    }))
  })
}

function groupBy<T>(rows: T[], key: (r: T) => string, cost: (r: T) => number, tasks: (r: T) => number) {
  const m = new Map<string, { cost_usd: number; task_count: number }>()
  for (const r of rows) {
    const e = m.get(key(r)) ?? { cost_usd: 0, task_count: 0 }
    e.cost_usd = round(e.cost_usd + cost(r), 2)
    e.task_count += tasks(r)
    m.set(key(r), e)
  }
  return [...m.entries()].map(([k, v]) => ({ key: k, ...v })).sort((a, b) => b.cost_usd - a.cost_usd)
}

// ─── Core metrics ─────────────────────────────────────────────────────────────

export function baseCostPerTask(
  project: string,
  feature: string,
  from: string,
  to: string,
): CostPerTaskResponse {
  const l = scopedLedger(project, from, to)
  let cost = l.cost
  let tasks = l.tasks
  if (feature) {
    const rows = scopedAgents(project, from, to).filter((a) => a.feature === feature)
    cost = round(rows.reduce((s, a) => s + a.cost_usd, 0), 2)
    tasks = rows.reduce((s, a) => s + a.task_count, 0)
  }
  return {
    project,
    feature,
    window_from: from,
    window_to: to,
    cost_per_task_usd: tasks > 0 ? round(cost / tasks, 4) : null,
    total_cost_usd: cost,
    task_count: tasks,
    truncated: false,
  }
}

function weightedProfileValue(project: string, from: string, to: string, pick: (p: ProjectProfile) => number): number {
  const ps = profilesInScope(project)
  const weights = ps.map((p) => dailySeries(p, from, to).cost)
  const total = weights.reduce((s, w) => s + w, 0) || 1
  return ps.reduce((s, p, i) => s + pick(p) * (weights[i] / total), 0)
}

export function simCostPerOutcome(sp: URLSearchParams): CostPerOutcomeResponse {
  const { project, feature, from, to } = resolveScopedWindow(sp)
  const cpt = baseCostPerTask(project, feature, from, to)
  const success = weightedProfileValue(project, from, to, (p) => p.successRate)
  const successful = Math.round(cpt.task_count * success)
  return {
    project,
    feature,
    window_from: from,
    window_to: to,
    cost_per_outcome_usd: successful > 0 ? round(cpt.total_cost_usd / successful, 4) : null,
    successful_task_count: successful,
    task_count: cpt.task_count,
    outcome_threshold: 0.7,
    truncated: false,
  }
}

function unitTrend(project: string, feature: string, from: string, to: string): TrendResponse {
  const costGrowth = round(weightedProfileValue(project, from, to, (p) => p.growthPct), 1)
  const usageGrowth = round(weightedProfileValue(project, from, to, (p) => p.usageGrowthPct), 1)
  return {
    project,
    feature,
    window_from: from,
    window_to: to,
    classification: costGrowth <= usageGrowth ? 'HEALTHY' : 'DECAY',
    cost_growth_pct: costGrowth,
    usage_growth_pct: usageGrowth,
  }
}

function trendSeries(project: string, from: string, to: string): CostTrendSeriesResponse {
  return { project, window_from: from, window_to: to, series: scopedLedger(project, from, to).series }
}

function tagCompliance(project: string, from: string, to: string): TagComplianceResponse {
  const l = scopedLedger(project, from, to)
  const agents = scopedAgents(project, from, to)
  const taggedCost = round(agents.reduce((s, a) => s + a.cost_usd * (a.taggedPct / 100), 0), 2)
  const taggedTasks = Math.round(agents.reduce((s, a) => s + a.task_count * (a.taggedPct / 100), 0))
  const teams = groupBy(agents, (a) => a.team, (a) => a.cost_usd, (a) => a.task_count)
  const envs = profilesInScope(project).flatMap((p) => {
    const pl = dailySeries(p, from, to)
    return p.envs.map(([env, share]) => ({ env, cost: pl.cost * share, tasks: Math.round(pl.tasks * share) }))
  })
  const envRows = groupBy(envs, (e) => e.env, (e) => e.cost, (e) => e.tasks)
  return {
    project,
    window_from: from,
    window_to: to,
    total_task_count: l.tasks,
    tagged_task_count: taggedTasks,
    untagged_task_count: l.tasks - taggedTasks,
    tagged_pct: pct(taggedTasks, l.tasks),
    untagged_pct: pct(l.tasks - taggedTasks, l.tasks),
    total_cost_usd: l.cost,
    tagged_cost_usd: taggedCost,
    dark_spend_usd: round(l.cost - taggedCost, 2),
    dark_spend_pct: pct(l.cost - taggedCost, l.cost),
    by_team: teams.map((t) => {
      const members = agents.filter((a) => a.team === t.key)
      const tagged = members.reduce((s, a) => s + a.task_count * a.taggedPct, 0) / Math.max(1, t.task_count)
      return { team: t.key, cost_usd: t.cost_usd, task_count: t.task_count, pct_of_total: pct(t.cost_usd, l.cost), tagged_pct: round(tagged, 1) }
    }),
    by_agent: [...agents]
      .sort((a, b) => b.cost_usd - a.cost_usd)
      .map((a) => ({ agent_name: a.name, cost_usd: a.cost_usd, task_count: a.task_count, tagged_pct: a.taggedPct })),
    by_environment: envRows.map((e) => ({
      environment: e.key,
      cost_usd: e.cost_usd,
      task_count: e.task_count,
      pct_of_total: pct(e.cost_usd, l.cost),
    })),
    truncated: false,
  }
}

function guardrailCoverage(project: string, from: string, to: string): AgentGuardrailCoverageResponse {
  const agents = scopedAgents(project, from, to)
  const rows = agents
    .map((a) => {
      const breaches = Math.round(a.task_count * (a.breachRatePct / 100) * 0.01)
      const risk: 'HIGH' | 'MEDIUM' | 'LOW' = a.breachRatePct >= 10 ? 'HIGH' : a.breachRatePct >= 2.5 ? 'MEDIUM' : 'LOW'
      return {
        agent_name: a.name,
        cost_usd: a.cost_usd,
        task_count: a.task_count,
        guardrail_breach_count: breaches,
        breach_rate_pct: a.breachRatePct,
        risk_level: risk,
      }
    })
    .sort((a, b) => b.breach_rate_pct - a.breach_rate_pct)
  const withBreaches = rows.filter((r) => r.guardrail_breach_count > 0).length
  return {
    project,
    window_from: from,
    window_to: to,
    agents: rows,
    total_agents: rows.length,
    agents_with_breaches: withBreaches,
    coverage_pct: pct(rows.filter((r) => r.agent_name !== 'LegacyIntakeBot').length, rows.length, 0),
    truncated: false,
  }
}

function modelDistribution(project: string, from: string, to: string): ModelDistributionResponse {
  const rows = profilesInScope(project).flatMap((p) => {
    const l = dailySeries(p, from, to)
    const calls = Math.round(l.tasks * 1.65)
    return p.models.map(([model, callShare, costShare]) => ({ model, calls: Math.round(calls * callShare), cost: l.cost * costShare }))
  })
  const grouped = groupBy(rows, (r) => r.model, (r) => r.cost, (r) => r.calls)
  const totalCalls = grouped.reduce((s, g) => s + g.task_count, 0)
  return {
    project,
    window_from: from,
    window_to: to,
    models: grouped.map((g) => ({
      model: g.key,
      call_count: g.task_count,
      cost_usd: g.cost_usd,
      pct_calls: pct(g.task_count, totalCalls),
    })),
  }
}

function modelUsageSeries(project: string, from: string, to: string): NonNullable<MetricsOverviewV2Response['model_usage_series']> {
  const l = scopedLedger(project, from, to)
  const dist = modelDistribution(project, from, to)
  const totalCost = dist.models.reduce((s, m) => s + m.cost_usd, 0) || 1
  const latency: Record<string, number> = { 'gpt-5.6-sol': 4_820, 'gpt-5.6-terra': 2_140, 'gpt-5.6-luna': 860 }
  const models = dist.models.map((m) => {
    const costShare = m.cost_usd / totalCost
    const callShare = m.pct_calls / 100
    const series = l.series.map((d) => ({
      ts: `${d.date}T00:00:00Z`,
      cost: round(d.cost_usd * costShare, 2),
      tokens: Math.round(d.token_count * callShare),
      calls: Math.round(d.task_count * 1.65 * callShare),
      latencyP95: Math.round((latency[m.model] ?? 2_000) * (0.92 + noise(`${m.model}|${d.date}|lat`) * 0.16)),
    }))
    return {
      model: m.model,
      cost: m.cost_usd,
      tokens: series.reduce((s, p) => s + p.tokens, 0),
      calls: m.call_count,
      latencyP95: latency[m.model] ?? 2_000,
      series,
    }
  })
  return {
    granularity: 'day',
    buckets: l.series.map((d) => `${d.date}T00:00:00Z`),
    models,
    totals: {
      cost: l.cost,
      tokens: models.reduce((s, m) => s + m.tokens, 0),
      calls: models.reduce((s, m) => s + m.calls, 0),
      latencyP95: Math.max(...models.map((m) => m.latencyP95), 0),
    },
  }
}

function tokenSummary(project: string, from: string, to: string): TokenSummaryResponse {
  const l = scopedLedger(project, from, to)
  const ratio = round(weightedProfileValue(project, from, to, (p) => p.inOutRatio), 2)
  const input = Math.round((l.tokens * ratio) / (ratio + 1))
  return {
    project,
    window_from: from,
    window_to: to,
    total_tokens: l.tokens,
    input_tokens: input,
    output_tokens: l.tokens - input,
    in_out_ratio: ratio,
    truncated: false,
  }
}

function tailRisk(project: string, feature: string, from: string, to: string): TailRiskResponse {
  const cpt = baseCostPerTask(project, feature, from, to)
  const mean = cpt.cost_per_task_usd ?? 0.04
  const p99Iter = Math.round(weightedProfileValue(project, from, to, (p) => p.p99Iterations))
  const p50 = round(mean * 0.46, 4)
  const p95 = round(mean * 2.3, 4)
  const p99 = round(mean * (6 + p99Iter * 1.6), 4)
  const tailRatio = round(p99 / p50, 1)
  return {
    project,
    feature,
    window_from: from,
    window_to: to,
    p50_cost_usd: p50,
    p95_cost_usd: p95,
    p99_cost_usd: p99,
    max_cost_usd: round(p99 * 6.4, 2),
    tail_ratio: tailRatio,
    p99_iterations: p99Iter,
    p99_retries: Math.max(1, p99Iter - 2),
    tail_alert: tailRatio > 10,
    guardrail_alert: p99Iter >= 5,
    tail_ratio_threshold: 10,
    task_count: cpt.task_count,
    truncated: false,
  }
}

function compressionStats(project: string, from: string, to: string): CompressionStatsResponse {
  const agents = scopedAgents(project, from, to)
  const features = groupBy(agents, (a) => a.feature, (a) => a.cost_usd, (a) => a.task_count)
  const stats = features.map((f) => {
    const calls = Math.round(f.task_count * 1.65)
    const ratio = round(1.45 + noise(`${f.key}|ratio`) * 0.6, 2)
    return {
      feature: f.key,
      call_count: calls,
      avg_compression_ratio: ratio,
      tokens_saved_total: Math.round(calls * 0.42 * 1_400 * (1 - 1 / ratio)),
      avg_latency_ms: Math.round(38 + noise(`${f.key}|lat`) * 30),
      cache_hit_rate: round(18 + noise(`${f.key}|cache`) * 32, 1),
    }
  })
  const totalCalls = stats.reduce((s, x) => s + x.call_count, 0)
  const eligible = Math.round(totalCalls * 0.78)
  const compressed = Math.round(totalCalls * 0.42)
  const weighted = (pick: (x: (typeof stats)[0]) => number) =>
    totalCalls > 0 ? stats.reduce((s, x) => s + pick(x) * x.call_count, 0) / totalCalls : 0
  return {
    project,
    window_from: from,
    window_to: to,
    compression_stats: stats,
    total_calls: totalCalls,
    eligible_calls: eligible,
    compressed_calls: compressed,
    eligibility_pct: pct(eligible, totalCalls),
    compression_coverage_pct: pct(compressed, totalCalls),
    avg_compression_ratio_overall: round(weighted((x) => x.avg_compression_ratio), 2),
    total_tokens_saved: stats.reduce((s, x) => s + x.tokens_saved_total, 0),
    cache_hit_rate_overall: round(weighted((x) => x.cache_hit_rate), 1),
    truncated: false,
  }
}

function tierAutoDistribution(project: string, feature: string, from: string, to: string): TierAutoDistributionResponse {
  const l = scopedLedger(project, from, to)
  const total = Math.round(l.tasks * 1.65 * 0.58)
  const fallback = Math.round(total * 0.07)
  const routed = total - fallback
  const tiers = [
    { tier: 'tier-high', share: 0.24, score: 0.91 },
    { tier: 'tier-mid', share: 0.53, score: 0.79 },
    { tier: 'tier-low', share: 0.23, score: 0.64 },
  ].map((t) => ({
    tier: t.tier,
    call_count: Math.round(routed * t.share),
    pct_calls: round(t.share * (routed / Math.max(1, total)) * 100, 1),
    avg_router_score: t.score,
  }))
  tiers.push({ tier: 'fallback', call_count: fallback, pct_calls: pct(fallback, total), avg_router_score: 0 })
  return {
    project,
    feature: feature || null,
    window_from: from,
    window_to: to,
    total_tier_auto_calls: total,
    quality_routed_calls: routed,
    fallback_calls: fallback,
    tiers,
    avg_router_score: 0.79,
    truncated: false,
  }
}

export function simRoutingDistribution(sp: URLSearchParams): RoutingDistributionResponse {
  const { project, feature, from, to } = resolveScopedWindow(sp)
  const tad = tierAutoDistribution(project, feature, from, to)
  const actual = round(scopedLedger(project, from, to).cost * 0.58, 2)
  const frontier = round(actual * 1.74, 2)
  const saved = { 'tier-high': 0, 'tier-mid': 0.62, 'tier-low': 0.38 } as Record<string, number>
  return {
    project,
    feature: feature || null,
    window_from: from,
    window_to: to,
    routing_distribution: tad.tiers
      .filter((t) => t.tier !== 'fallback')
      .map((t) => ({
        routed_to: t.tier,
        call_count: t.call_count,
        cost_saved_usd: round((frontier - actual) * (saved[t.tier] ?? 0), 2),
        confidence_avg: t.avg_router_score,
        pct_calls: t.pct_calls,
      })),
    total_calls: tad.total_tier_auto_calls,
    total_cost_actual_usd: actual,
    total_cost_if_frontier_usd: frontier,
    cost_savings_usd: round(frontier - actual, 2),
    cost_savings_pct: pct(frontier - actual, frontier),
    router_coverage_pct: 58,
    truncated: false,
  }
}

export function simCostHistogram(sp: URLSearchParams): CostHistogramResponse {
  const { project, feature, from, to } = resolveScopedWindow(sp)
  const tr = tailRisk(project, feature, from, to)
  const edges = [0, 0.01, 0.02, 0.04, 0.08, 0.16, 0.32, 0.64, 1.28, tr.max_cost_usd ?? 2.5]
  const weights = [0.18, 0.27, 0.24, 0.16, 0.08, 0.04, 0.02, 0.007, 0.003]
  const buckets = weights.map((w, i) => ({
    bucket_min_usd: edges[i],
    bucket_max_usd: edges[i + 1],
    count: Math.round(tr.task_count * w),
    pct_of_total: round(w * 100, 1),
  }))
  return {
    project,
    window_from: from,
    window_to: to,
    buckets,
    task_count: tr.task_count,
    min_cost_usd: 0.0004,
    max_cost_usd: tr.max_cost_usd,
    mean_cost_usd: baseCostPerTask(project, feature, from, to).cost_per_task_usd,
  }
}

// ─── Action items + mutable state ─────────────────────────────────────────────

// Sample system prompts and their LLMLingua-2 style compressions, so the
// prompt-compression modal can render a real before/after diff in simulation.
const INTAKE_SYSTEM_PROMPT = `You are the Intake Summarizer Agent for the claims operations team. Your job is to read a first-notice-of-loss (FNOL) packet and produce a structured intake record that downstream agents can rely on.

Please make sure that you always read the entire packet carefully before you begin writing anything at all. The packet may contain a claimant statement, a police or incident report, photos with captions, adjuster notes, and policy excerpts. It is very important that you do not skip any of these sections, even if they appear to be repetitive or redundant.

When you write the intake record, you should always include the following fields, in this exact order:
1. Claimant name and policy number
2. Date, time, and location of the loss
3. Type of loss (auto, property, liability, or other)
4. A short narrative of what happened, in plain language
5. Injuries reported, if any
6. Estimated damage amount, if it is stated anywhere in the packet
7. Any red flags that may indicate potential fraud

Please note that you should never invent or guess any information that is not actually present in the packet. If a field cannot be determined from the packet, you should simply write "Not provided" for that field. It is also really important that you keep the narrative factual and neutral, and that you avoid making any judgments about liability or coverage, because those decisions are made by other agents and by human adjusters later on in the process.

Finally, please remember to respond only with the intake record in JSON format, and do not include any additional commentary, explanations, or apologies before or after the JSON.`

const INTAKE_SYSTEM_PROMPT_COMPRESSED = `Intake Summarizer Agent, claims operations. Read FNOL packet; produce structured intake record for downstream agents.

Read entire packet first: claimant statement, incident report, photo captions, adjuster notes, policy excerpts. Skip no section.

Fields, in order:
1. Claimant name, policy number
2. Loss date, time, location
3. Loss type (auto, property, liability, other)
4. Short plain narrative
5. Injuries reported
6. Estimated damage, if stated
7. Fraud red flags

Never invent info; missing field → "Not provided". Narrative factual, neutral; no liability/coverage judgments.

Respond only with intake record JSON, no commentary.`

const DISCHARGE_SYSTEM_PROMPT = `You are the Discharge Summary Agent working with the clinical operations team. You will be given the encounter notes for a patient who is about to be discharged from the hospital, and your task is to draft a discharge summary that a clinician will review, edit, and sign before it is shared with the patient and their primary care provider.

It is extremely important that the summary is accurate, because it becomes part of the patient's medical record. Please always base every single statement strictly on the information that is actually documented in the encounter notes. You must never add diagnoses, medications, dosages, or follow-up instructions that are not explicitly documented in the notes, even if they seem clinically reasonable or likely to be correct.

The discharge summary should always contain the following sections:
- Reason for admission
- Hospital course, written as a brief chronological narrative
- Procedures performed during the stay
- Diagnoses at discharge, listing the primary diagnosis first
- Discharge medications, clearly noting any that are new, changed, or stopped
- Follow-up appointments and any pending test results
- Patient instructions, written in plain language at roughly a sixth-grade reading level

Please keep in mind that the clinicians who review these drafts are very busy, so you should try to keep the summary as concise as you possibly can while still being complete. Avoid long paragraphs, avoid unnecessary medical jargon in the patient instructions section, and do not repeat the same information in more than one section of the summary.

If any of the required information is missing from the encounter notes, please clearly mark that section with "[Clinician to complete]" so that the reviewing clinician can easily find it and fill it in. Do not leave any section blank and do not attempt to fill in missing details yourself.`

const DISCHARGE_SYSTEM_PROMPT_COMPRESSED = `Discharge Summary Agent, clinical operations. Given encounter notes for discharging patient, draft discharge summary for clinician review and signature before sharing with patient and PCP.

Accuracy critical — part of medical record. Base every statement strictly on documented notes. Never add undocumented diagnoses, medications, dosages, or follow-up.

Sections:
- Reason for admission
- Hospital course, brief chronological
- Procedures
- Discharge diagnoses, primary first
- Discharge medications; mark new/changed/stopped
- Follow-up appointments, pending results
- Patient instructions, plain language, ~6th-grade level

Concise but complete; short paragraphs, no jargon in instructions, no repetition across sections.

Missing info → mark section "[Clinician to complete]". No blank sections; never fill missing details.`

const approxTokens = (text: string): number => Math.max(1, Math.round(text.length / 4))

/**
 * Builds a prompt_compress payload whose before/after preview, ratio and call
 * volume all reconcile with the item's yearly savings estimate.
 */
function compressPayload(
  feature: string,
  original: string,
  compressed: string,
  modelName: string,
  inputCostPerToken: number,
  estSavingsUsdYr: number,
  meanInputTokens: number,
): Record<string, unknown> {
  const before = approxTokens(original)
  const after = approxTokens(compressed)
  const ratio = round(before / after, 2)
  const savedPerCall = (before - after) * inputCostPerToken
  return {
    feature,
    model_name: modelName,
    compression_ratio_est: ratio,
    avg_prompt_tokens: meanInputTokens,
    mean_input_tokens: meanInputTokens,
    calls_per_day: Math.round(estSavingsUsdYr / (savedPerCall * 365)),
    compressed_system_preview: {
      original_text: original,
      compressed_text: compressed,
      original_tokens: before,
      compressed_tokens: after,
      ratio_achieved: ratio,
      fallback_used: false,
    },
  }
}

export function createInitialActionItems(): ActionItemRow[] {
  const item = (
    id: string,
    hoursAgo: number,
    row: Omit<ActionItemRow, 'id' | 'status' | 'created_at' | 'resolved_at'>,
  ): ActionItemRow => ({ id, status: 'open', created_at: hoursAgoIso(hoursAgo), resolved_at: null, ...row })
  return [
    item('sim-ai-001', 3, {
      project_id: 'claims-intake',
      kind: 'model_downgrade',
      scope: { feature: 'claims-processing', agent_name: 'FraudReviewAgent' },
      est_savings_usd_yr: 148_600,
      quality_risk: 'eval_required',
      payload: {
        current_model: 'gpt-5.6-sol',
        candidate_model: 'gpt-5.6-terra',
        feature: 'claims-processing',
        sample_size: 1_240,
        current_cost_per_task: 0.0521,
        candidate_cost_per_task: 0.0187,
      },
    }),
    item('sim-ai-002', 5, {
      project_id: 'claims-intake',
      kind: 'prompt_compress',
      scope: { feature: 'claims-processing', agent_name: 'IntakeSummarizerAgent' },
      est_savings_usd_yr: 41_300,
      quality_risk: 'eval_required',
      payload: compressPayload('claims-processing', INTAKE_SYSTEM_PROMPT, INTAKE_SYSTEM_PROMPT_COMPRESSED, 'gpt-5.6-sol', 5e-6, 41_300, 6_240),
    }),
    item('sim-ai-003', 9, {
      project_id: 'retail-banking',
      kind: 'runaway_risk',
      scope: { feature: 'disputes', agent_name: 'DisputeResolutionAgent' },
      est_savings_usd_yr: 63_800,
      quality_risk: 'high',
      payload: { p99_iterations: 6, max_budget: 2.5, sessions_over_budget_7d: 37 },
    }),
    item('sim-ai-004', 14, {
      project_id: 'claims-intake',
      kind: 'enable_cache',
      scope: { feature: 'coverage-validation', agent_name: 'CoverageCheckAgent' },
      est_savings_usd_yr: 27_900,
      quality_risk: 'none',
      payload: { feature: 'coverage-validation', similarity_threshold: 0.92, duplicate_prompt_pct: 31.4 },
    }),
    item('sim-ai-005', 20, {
      project_id: 'patient-care',
      kind: 'governance_gap',
      scope: { team: 'patient-experience', agent_name: 'CareNavigatorBot' },
      est_savings_usd_yr: 0,
      quality_risk: 'none',
      payload: { missing_tags: ['ae.agent_name', 'ae.usecase'], untagged_pct: 38.5 },
    }),
    item('sim-ai-006', 26, {
      project_id: 'retail-banking',
      kind: 'model_downgrade',
      scope: { feature: 'customer-chat', agent_name: 'BankingAssistant' },
      est_savings_usd_yr: 92_400,
      quality_risk: 'eval_required',
      payload: { current_model: 'gpt-5.6-terra', candidate_model: 'gpt-5.6-luna', feature: 'customer-chat', sample_size: 2_310 },
    }),
    item('sim-ai-007', 31, {
      project_id: 'patient-care',
      kind: 'prompt_compress',
      scope: { feature: 'discharge', agent_name: 'DischargeSummaryAgent' },
      est_savings_usd_yr: 36_700,
      quality_risk: 'eval_required',
      payload: compressPayload('discharge', DISCHARGE_SYSTEM_PROMPT, DISCHARGE_SYSTEM_PROMPT_COMPRESSED, 'gpt-5.6-terra', 2.5e-6, 36_700, 9_870),
    }),
    item('sim-ai-008', 40, {
      project_id: 'retail-banking',
      kind: 'batch_candidate',
      scope: { feature: 'kyc', agent_name: 'KycVerificationAgent' },
      est_savings_usd_yr: 44_100,
      quality_risk: 'none',
      payload: { feature: 'kyc', latency_tolerance_s: 3_600, batch_discount_pct: 50 },
    }),
    item('sim-ai-009', 52, {
      project_id: 'claims-intake',
      kind: 'untagged_spend',
      scope: { agent_name: 'LegacyIntakeBot' },
      est_savings_usd_yr: 0,
      quality_risk: 'none',
      payload: { missing_tags: ['ae.agent_name'], untagged_spend_usd_7d: 612 },
    }),
  ]
}

export interface SimulationState {
  actionItems: ActionItemRow[]
  history: ActionItemHistoryEntry[]
  evalScores: Record<string, number>
  workflows: Array<{ id: string; name: string; updated_at: string }>
  featureSettings: FeatureSettings
  budgets: BudgetVersion[]
  routingTables: RoutingTableVersion[]
  lastSyncAt: string
}

function seedHistory(): ActionItemHistoryEntry[] {
  const entry = (
    id: string,
    hoursAgo: number,
    project: string,
    kind: string,
    feature: string,
    to: string,
    payload: Record<string, unknown>,
  ): ActionItemHistoryEntry => ({
    id: `sim-hist-${id}`,
    action_item_id: `sim-ai-h${id}`,
    project_id: project,
    kind,
    feature,
    from_status: 'open',
    to_status: to,
    changed_at: hoursAgoIso(hoursAgo),
    payload,
    scope: { feature },
  })
  return [
    entry('01', 30, 'retail-banking', 'enable_cache', 'customer-chat', 'applied', { similarity_threshold: 0.94, est_savings_usd_yr: 38_200 }),
    entry('02', 74, 'claims-intake', 'model_downgrade', 'coverage-validation', 'applied', { current_model: 'gpt-5.6-sol', candidate_model: 'gpt-5.6-terra', est_savings_usd_yr: 52_900 }),
    entry('03', 120, 'patient-care', 'cache_drift', 'lab-result', 'dismissed', { reason: 'expected seasonal variance' }),
    entry('04', 196, 'retail-banking', 'prompt_compress', 'underwriting', 'applied', { compression_ratio_est: 1.71, est_savings_usd_yr: 19_400 }),
  ]
}

export function createInitialState(): SimulationState {
  return {
    actionItems: createInitialActionItems(),
    history: seedHistory(),
    // One gate already cleared so /scores and the eval panel show a passed state.
    evalScores: { 'sim-ai-006': 0.884 },
    workflows: [
      { id: 'sim-wf-claims', name: 'Claims intake — fraud triage', updated_at: hoursAgoIso(2) },
      { id: 'sim-wf-disputes', name: 'Card dispute resolution', updated_at: daysAgoIso(1) },
      { id: 'sim-wf-discharge', name: 'Discharge summary drafting', updated_at: daysAgoIso(4) },
    ],
    featureSettings: {
      project_id: 'claims-intake',
      cache: [
        { feature: 'claims-processing', enabled: true, similarity_threshold: 0.92, ttl: 3600 },
        { feature: 'coverage-validation', enabled: false, similarity_threshold: 0.95, ttl: 1800 },
      ],
      compression: [
        { feature: 'claims-processing', enabled: false, prompt_hash: null },
        { feature: 'adjuster-assist', enabled: true, prompt_hash: 'a41f9c2e' },
      ],
      model_overrides: [],
    },
    budgets: [
      { id: 'sim-budget-1', project_id: 'claims-intake', scope_type: 'project', scope_value: 'claims-intake', limit_usd: 60_000, period: 'month', action: 'active' },
      { id: 'sim-budget-2', project_id: 'claims-intake', scope_type: 'team', scope_value: 'field-adjusters', limit_usd: 12_000, period: 'month', action: 'active' },
      { id: 'sim-budget-3', project_id: 'retail-banking', scope_type: 'project', scope_value: 'retail-banking', limit_usd: 85_000, period: 'month', action: 'active' },
      { id: 'sim-budget-4', project_id: 'patient-care', scope_type: 'project', scope_value: 'patient-care', limit_usd: 36_000, period: 'month', action: 'active' },
    ],
    routingTables: [
      { id: 'sim-route-3', version: 3, active: true, applied_at: daysAgoIso(2), payload: { 'tier-high': 'gpt-5.6-sol', 'tier-mid': 'gpt-5.6-terra', 'tier-low': 'gpt-5.6-luna' } },
      { id: 'sim-route-2', version: 2, active: false, applied_at: daysAgoIso(16), payload: { 'tier-high': 'gpt-5.6-sol', 'tier-mid': 'gpt-5.6-sol', 'tier-low': 'gpt-5.6-terra' } },
      { id: 'sim-route-1', version: 1, active: false, applied_at: daysAgoIso(41), payload: { 'tier-high': 'gpt-5.2-chat', 'tier-mid': 'gpt-4o', 'tier-low': 'gpt-4o-mini' } },
    ],
    lastSyncAt: new Date(Date.now() - 4 * 60_000).toISOString(),
  }
}

declare global {
  var __amsSimulationState: SimulationState | undefined
}

export function getSimulationState(): SimulationState {
  if (!globalThis.__amsSimulationState) {
    globalThis.__amsSimulationState = createInitialState()
  }
  return globalThis.__amsSimulationState
}

export function resetSimulationState(): void {
  globalThis.__amsSimulationState = createInitialState()
}

export function simProjectsResponse() {
  const projectMap: Record<string, string> = {}
  for (const key of SIM_PROJECT_KEYS) projectMap[key] = key
  const features = [...new Set(PROFILES.flatMap((p) => p.agents.map((a) => a.feature)))]
  return { projects: [...SIM_PROJECT_KEYS], projectMap, features }
}

// ─── Endpoint builders ────────────────────────────────────────────────────────

/** Single-metric endpoints that are slices of the overview bundle. */
export function simMetric(name: string, sp: URLSearchParams): unknown {
  const { project, feature, from, to } = resolveScopedWindow(sp)
  switch (name) {
    case 'cost-per-task': return baseCostPerTask(project, feature, from, to)
    case 'cost-per-outcome': return simCostPerOutcome(sp)
    case 'unit-trend':
    case 'trend': return unitTrend(project, feature, from, to)
    case 'cost-trend-series': return trendSeries(project, from, to)
    case 'tag-compliance': return tagCompliance(project, from, to)
    case 'agent-guardrail-coverage': return guardrailCoverage(project, from, to)
    case 'model-distribution': return modelDistribution(project, from, to)
    case 'model-usage': return modelUsageSeries(project, from, to)
    case 'token-summary': return tokenSummary(project, from, to)
    case 'tail-risk': return tailRisk(project, feature, from, to)
    case 'compression-stats': return compressionStats(project, from, to)
    case 'tier-auto-distribution': return tierAutoDistribution(project, feature, from, to)
    case 'routing-distribution': return simRoutingDistribution(sp)
    case 'cost-histogram': return simCostHistogram(sp)
    case 'cost-by-feature': return simCostByFeature(sp)
    default: return undefined
  }
}

/** `/metrics/cached-batch` — results keyed `${project}|${endpoint}`. */
export function simCachedBatch(sp: URLSearchParams): { results: Record<string, unknown> } {
  const projects = sp.get('projects')?.split(',').map((p) => p.trim()).filter(Boolean) ?? [...SIM_PROJECT_KEYS]
  const endpoints = sp.get('endpoints')?.split(',').map((e) => e.trim()).filter(Boolean) ?? []
  const results: Record<string, unknown> = {}
  for (const p of projects) {
    const psp = new URLSearchParams(sp)
    psp.set('project', p)
    for (const e of endpoints) {
      const value = simMetric(e, psp)
      if (value !== undefined) results[`${p}|${e}`] = value
    }
  }
  return { results }
}

export function buildOverviewV2(sp: URLSearchParams): MetricsOverviewV2Response {
  const { project, feature, from, to } = resolveScopedWindow(sp)
  const state = getSimulationState()
  const inScope = (pid: string | null | undefined) => project === ALL_PROJECTS || pid === project
  const openItems = state.actionItems.filter((i) => i.status === 'open' && inScope(i.project_id))
  const ageSeconds = Math.max(0, Math.round((Date.now() - Date.parse(state.lastSyncAt)) / 1000))

  return {
    project,
    window: sp.get('window') ?? '7d',
    cost_per_task: baseCostPerTask(project, feature, from, to),
    unit_trend: unitTrend(project, feature, from, to),
    trend_series: trendSeries(project, from, to),
    tag_compliance: tagCompliance(project, from, to),
    guardrail_coverage: guardrailCoverage(project, from, to),
    model_distribution: modelDistribution(project, from, to),
    model_usage_series: modelUsageSeries(project, from, to),
    token_summary: tokenSummary(project, from, to),
    tail_risk: tailRisk(project, feature, from, to),
    compression_stats: compressionStats(project, from, to),
    tier_auto_distribution: tierAutoDistribution(project, feature, from, to),
    budgets: state.budgets.filter((b) => inScope(b.project_id)),
    action_items: { items: openItems, total: openItems.length },
    freshness: {
      computed_at: new Date().toISOString(),
      source_watermark: state.lastSyncAt,
      age_seconds: ageSeconds,
      is_stale: ageSeconds > 3_600,
    },
  }
}

type BreakdownRow = AttributionBreakdownResponse['dimensions']['team'][0]

function breakdownForProject(project: string, from: string, to: string): AttributionBreakdownResponse {
  const l = scopedLedger(project, from, to)
  const agents = scopedAgents(project, from, to)
  const toRows = (groups: ReturnType<typeof groupBy>): BreakdownRow[] =>
    groups.map((g) => ({
      tag_value: g.key,
      spend_usd: g.cost_usd,
      pct_of_total: pct(g.cost_usd, l.cost),
      task_count: g.task_count,
      cost_per_task: g.task_count > 0 ? round(g.cost_usd / g.task_count, 4) : 0,
      avg_tokens_per_task: Math.round(l.tokens / Math.max(1, l.tasks) * (0.8 + noise(`${g.key}|tok`) * 0.4)),
      mom_pct: round((noise(`${g.key}|mom`) - 0.35) * 30, 1),
      badge: g.task_count > 0 && g.cost_usd / g.task_count > (l.cost / Math.max(1, l.tasks)) * 1.3 ? 'HIGH_COST_TASK' : null,
    }))
  const shareRows = (pick: (p: ProjectProfile) => Array<[string, number]>) =>
    profilesInScope(project).flatMap((p) => {
      const pl = dailySeries(p, from, to)
      return pick(p).map(([k, share]) => ({ k, cost: pl.cost * share, tasks: Math.round(pl.tasks * share) }))
    })
  const teams = groupBy(agents, (a) => a.team, (a) => a.cost_usd, (a) => a.task_count)
  const features = groupBy(agents, (a) => a.feature, (a) => a.cost_usd, (a) => a.task_count)
  const heatRows = teams.slice(0, 5).map((t) => t.key)
  const heatCols = features.slice(0, 5).map((f) => f.key)
  const cell = (team: string, feature: string) => agents.filter((a) => a.team === team && a.feature === feature)
  return {
    project,
    window_from: from,
    window_to: to,
    total_cost_usd: l.cost,
    total_task_count: l.tasks,
    dimensions: {
      team: toRows(teams),
      feature: toRows(features),
      environment: toRows(groupBy(shareRows((p) => p.envs), (r) => r.k, (r) => r.cost, (r) => r.tasks)),
      user_segment: toRows(groupBy(shareRows((p) => p.segments), (r) => r.k, (r) => r.cost, (r) => r.tasks)),
      agent_name: toRows(groupBy(agents, (a) => a.name, (a) => a.cost_usd, (a) => a.task_count)),
      usecase: toRows(groupBy(agents, (a) => a.usecase, (a) => a.cost_usd, (a) => a.task_count)),
    },
    heatmap: {
      rows: heatRows,
      cols: heatCols,
      spend: heatRows.map((r) => heatCols.map((c) => round(cell(r, c).reduce((s, a) => s + a.cost_usd, 0), 2))),
      cost_per_task: heatRows.map((r) =>
        heatCols.map((c) => {
          const rows = cell(r, c)
          const tasks = rows.reduce((s, a) => s + a.task_count, 0)
          return tasks > 0 ? round(rows.reduce((s, a) => s + a.cost_usd, 0) / tasks, 4) : 0
        }),
      ),
    },
    truncated: false,
  }
}

export function simAttributionBatch(sp: URLSearchParams): BatchResponse<AttributionBreakdownResponse> {
  const projects =
    sp.get('projects')?.split(',').map((p) => p.trim()).filter(Boolean) ?? [...SIM_PROJECT_KEYS]
  const { from, to } = resolveSimWindow(sp)
  const results: Record<string, AttributionBreakdownResponse> = {}
  for (const p of projects) results[p] = breakdownForProject(p, from, to)
  return { window: sp.get('window') ?? '7d', results, errors: {} }
}

export function simChargeback(sp: URLSearchParams): ChargebackResponse {
  const { project, from, to } = resolveScopedWindow(sp)
  const tc = tagCompliance(project, from, to)
  const agents = scopedAgents(project, from, to)
  const teams = groupBy(agents, (a) => a.team, (a) => a.cost_usd, (a) => a.task_count)
  const ledger = teams.map((t) => {
    const members = agents.filter((a) => a.team === t.key)
    const tagged = members.reduce((s, a) => s + a.taggedPct * a.task_count, 0) / Math.max(1, t.task_count)
    return {
      team: t.key,
      cost_usd: t.cost_usd,
      task_count: t.task_count,
      cost_per_task: round(t.cost_usd / Math.max(1, t.task_count), 4),
      attribution_pct: pct(t.cost_usd, tc.total_cost_usd),
      status: (tagged >= 95 ? 'ready' : 'partial') as ChargebackResponse['ledger'][0]['status'],
      features: groupBy(members, (a) => a.feature, (a) => a.cost_usd, (a) => a.task_count).map((f) => ({
        feature: f.key,
        cost_usd: f.cost_usd,
        task_count: f.task_count,
        cost_per_task: round(f.cost_usd / Math.max(1, f.task_count), 4),
        attribution_pct: pct(f.cost_usd, tc.total_cost_usd),
        agents: members
          .filter((a) => a.feature === f.key)
          .map((a) => ({
            agent_name: a.name,
            cost_usd: a.cost_usd,
            task_count: a.task_count,
            cost_per_task: round(a.cost_usd / Math.max(1, a.task_count), 4),
            attribution_pct: pct(a.cost_usd, tc.total_cost_usd),
          })),
      })),
    }
  })
  const untagged = agents.filter((a) => a.taggedPct < 95)
  return {
    project,
    window_from: from,
    window_to: to,
    total_spend_usd: tc.total_cost_usd,
    attributed_spend_usd: tc.tagged_cost_usd,
    unattributed_spend_usd: tc.dark_spend_usd,
    attributed_pct: round(100 - tc.dark_spend_pct, 1),
    teams_total: ledger.length,
    teams_chargeback_ready: ledger.filter((l) => l.status === 'ready').length,
    ledger,
    environment_split: tc.by_environment.map((e) => ({ environment: e.environment, cost_usd: e.cost_usd, pct_of_total: e.pct_of_total })),
    unattributable: untagged.map((a) => ({
      tags_present: ['ae.project', 'ae.environment', 'ae.team'],
      tags_missing: a.taggedPct < 70 ? ['ae.agent_name', 'ae.usecase'] : ['ae.usecase'],
      call_count: Math.round(a.task_count * (1 - a.taggedPct / 100) * 1.65),
      est_cost_usd: round(a.cost_usd * (1 - a.taggedPct / 100), 2),
    })),
    truncated: false,
  }
}

export function simAttributionTrend(sp: URLSearchParams): AttributionTrendResponse {
  const { project } = resolveScopedWindow(sp)
  const now = new Date()
  const months = Array.from({ length: 6 }, (_, i) => {
    const start = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - (5 - i), 1))
    const end = i === 5 ? now : new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth() + 1, 1) - 1)
    const l = scopedLedger(project, start.toISOString(), end.toISOString())
    // Tag coverage improves month over month as teams adopt the SDK.
    const attributedPct = round(Math.min(98.5, 86.5 + i * 1.9 + noise(`${project}|${i}|attr`) * 0.8), 1)
    const attributed = round((l.cost * attributedPct) / 100, 2)
    return {
      month: start.toISOString().slice(0, 7),
      label: start.toLocaleString('en-US', { month: 'short', year: 'numeric', timeZone: 'UTC' }),
      attributed_usd: attributed,
      unattributed_usd: round(l.cost - attributed, 2),
      attributed_pct: attributedPct,
    }
  })
  return { project, months, truncated: false }
}

export function simCompliance(sp: URLSearchParams): ComplianceResponse {
  const { project, from, to } = resolveScopedWindow(sp)
  const tc = tagCompliance(project, from, to)
  const base = tc.tagged_pct
  const dims: Array<[ComplianceResponse['dimensions'][0]['dimension'], number]> = [
    ['team', 2.4],
    ['feature', 0.8],
    ['environment', 3.6],
    ['agent_name', -1.9],
    ['usecase', -3.8],
    ['user_segment', -6.2],
  ]
  const l = scopedLedger(project, from, to)
  return {
    project,
    window_from: from,
    window_to: to,
    total_task_count: tc.total_task_count,
    dimensions: dims.map(([dimension, offset]) => {
      const coverage = round(Math.min(99.8, base + offset), 1)
      return {
        dimension,
        coverage_pct: coverage,
        miss_pct: round(100 - coverage, 1),
        delta_pp: round((noise(`${project}|${dimension}|delta`) - 0.3) * 3, 1),
        dollar_impact_usd: round((l.cost * (100 - coverage)) / 100, 2),
      }
    }),
    trend: l.series.map((d, i) => ({
      date: d.date,
      coverage: Object.fromEntries(
        dims.map(([dim, offset]) => [
          dim,
          round(Math.min(99.8, base + offset - (l.series.length - 1 - i) * 0.12 + (noise(`${d.date}|${dim}`) - 0.5)), 1),
        ]),
      ),
    })),
    truncated: false,
  }
}

export function simComplianceBatch(sp: URLSearchParams): BatchResponse<ComplianceResponse> {
  const projects =
    sp.get('projects')?.split(',').map((p) => p.trim()).filter(Boolean) ?? [...SIM_PROJECT_KEYS]
  const { from, to } = resolveSimWindow(sp)
  const results: Record<string, ComplianceResponse> = {}
  for (const p of projects) results[p] = simCompliance(new URLSearchParams({ project: p, from, to }))
  return { window: sp.get('window') ?? '7d', results, errors: {} }
}

export function simAgentGate(sp: URLSearchParams): AgentGateResponse {
  const { project, from, to } = resolveScopedWindow(sp)
  const agents = scopedAgents(project, from, to).map((a) => ({
    agent_name: a.name,
    team: a.team,
    task_count: a.task_count,
    cost_usd: a.cost_usd,
    compliant: a.taggedPct >= 90,
    missing_tags: a.taggedPct >= 90 ? [] : a.taggedPct < 70 ? ['ae.agent_name', 'ae.usecase'] : ['ae.usecase'],
  }))
  return {
    project,
    window_from: from,
    window_to: to,
    agents,
    total: agents.length,
    non_compliant: agents.filter((a) => !a.compliant).length,
    truncated: false,
  }
}

function traceId(seed: string): string {
  return Array.from({ length: 4 }, (_, i) => Math.floor(noise(`${seed}|${i}`) * 0xffffffff).toString(16).padStart(8, '0')).join('')
}

export function simRunawaySessions(sp: URLSearchParams): RunawaySessionsResponse {
  const { project, from, to } = resolveScopedWindow(sp)
  const tr = tailRisk(project, '', from, to)
  const risky = scopedAgents(project, from, to)
    .filter((a) => a.model === 'tier-high')
    .sort((a, b) => b.breachRatePct - a.breachRatePct)
  const sessions = Array.from({ length: Math.min(8, risky.length * 3) }, (_, i) => {
    const a = risky[i % risky.length]
    const iterations = 4 + Math.floor(noise(`${a.name}|${i}|it`) * 5)
    const cost = round((tr.p95_cost_usd ?? 0.1) * (8 + noise(`${a.name}|${i}|c`) * 22), 2)
    return {
      trace_id: traceId(`${a.name}|runaway|${i}`),
      name: `${a.name} · ${a.usecase}`,
      cost_usd: cost,
      timestamp: hoursAgoIso(2 + i * 9 + noise(`${a.name}|${i}|t`) * 6),
      agent_name: a.name,
      feature: a.feature,
      guardrail_breached: a.breachRatePct >= 2.5 || cost > 1.5,
      iterations,
      retries: Math.max(1, iterations - 2),
    }
  }).sort((a, b) => b.cost_usd - a.cost_usd)
  const above = Math.round(tr.task_count * 0.0012)
  return {
    project,
    window_from: from,
    window_to: to,
    sessions,
    p95_threshold_usd: tr.p95_cost_usd ?? 0.1,
    total_above_threshold: above,
    max_cost_usd: tr.max_cost_usd ?? 2.5,
    estimated_waste_usd: round(above * ((tr.p99_cost_usd ?? 0.4) - (tr.p95_cost_usd ?? 0.1)), 2),
    truncated: false,
  }
}

export function simRetrySessions(sp: URLSearchParams): RetrySessionsResponse {
  const { project, from, to } = resolveScopedWindow(sp)
  const agents = scopedAgents(project, from, to)
  const sessions = Array.from({ length: Math.min(8, agents.length * 2) }, (_, i) => {
    const a = agents[i % agents.length]
    const retries = 2 + Math.floor(noise(`${a.name}|${i}|r`) * 3)
    return {
      trace_id: traceId(`${a.name}|retry|${i}`),
      name: `${a.name} · self-correction loop`,
      cost_usd: round((a.cost_usd / Math.max(1, a.task_count)) * (retries + 1) * 1.4, 3),
      timestamp: hoursAgoIso(1 + i * 7 + noise(`${a.name}|${i}|t`) * 5),
      agent_name: a.name,
      feature: a.feature,
      guardrail_breached: false,
      iterations: retries + 1,
      retries,
    }
  })
  const total = scopedLedger(project, from, to).tasks
  return {
    project,
    window_from: from,
    window_to: to,
    sessions,
    total_retry_sessions: Math.round(total * 0.0031),
    truncated: false,
  }
}

export function simCostByFeature(sp: URLSearchParams): CostByFeatureResponse {
  const { project, from, to } = resolveScopedWindow(sp)
  const l = scopedLedger(project, from, to)
  const features = groupBy(scopedAgents(project, from, to), (a) => a.feature, (a) => a.cost_usd, (a) => a.task_count)
  return {
    project,
    window_from: from,
    window_to: to,
    features: features.map((f) => ({
      feature: f.key,
      cost_usd: f.cost_usd,
      task_count: f.task_count,
      pct_of_total: pct(f.cost_usd, l.cost),
    })),
  }
}

export function simAgentRoi(sp: URLSearchParams): AgentROIResponse {
  const { project, from, to } = resolveScopedWindow(sp)
  const l = scopedLedger(project, from, to)
  const days = Math.max(1, Math.round((Date.parse(to) - Date.parse(from)) / DAY_MS))
  const items = getSimulationState().actionItems
  return {
    project,
    window_from: from,
    window_to: to,
    monthly_normalization_days: 30,
    calculated_at: new Date().toISOString(),
    status: 'ok',
    agents: scopedAgents(project, from, to)
      .sort((a, b) => b.cost_usd - a.cost_usd)
      .map((a) => {
        const success = profileFor(a.project)?.successRate ?? 0.92
        const savingsYr = items
          .filter((i) => i.scope?.agent_name === a.name && i.status === 'open')
          .reduce((s, i) => s + (i.est_savings_usd_yr ?? 0), 0)
        const monthly = round((a.cost_usd / days) * 30, 2)
        const judged = Math.round(a.task_count * 0.012)
        return {
          agent_name: a.name,
          feature: a.feature,
          project: a.project,
          window_from: from,
          window_to: to,
          window_days: days,
          monthly_run_rate_spend_usd: monthly,
          total_tasks: a.task_count,
          successful_tasks: Math.round(a.task_count * success),
          judged_tasks: judged,
          unjudged_tasks: Math.round(judged * 0.3),
          observed_llm_spend_usd: a.cost_usd,
          pct_of_total_spend: pct(a.cost_usd, l.cost),
          cost_per_task_usd: round(a.cost_usd / Math.max(1, a.task_count), 4),
          optimization_savings_usd: round(savingsYr / 12, 2),
          optimization_pct: monthly > 0 ? round(Math.min(60, (savingsYr / 12 / monthly) * 100), 1) : 0,
          status: 'active',
          evidence_summary: savingsYr > 0
            ? `${items.filter((i) => i.scope?.agent_name === a.name && i.status === 'open').length} open optimization(s) worth $${Math.round(savingsYr).toLocaleString('en-US')}/yr.`
            : 'No open optimizations — running at target efficiency.',
        }
      }),
  }
}

export function simSchedulerStatus(): SchedulerStatus {
  const now = Date.now()
  const lastRun = now - (now % 3_600_000)
  return {
    last_run_at: new Date(lastRun).toISOString(),
    next_run_at: new Date(lastRun + 3_600_000).toISOString(),
    last_item_count: getSimulationState().actionItems.filter((i) => i.status === 'open').length,
    last_error: null,
  }
}

const AGENT_PROMPTS: Record<string, string> = {
  FraudReviewAgent: 'Review claim documents for fraud indicators and return a risk score with cited evidence.',
  IntakeSummarizerAgent: 'Summarize first-notice-of-loss packets into a structured intake record for downstream agents.',
  CoverageCheckAgent: 'Validate the claim against the active policy and list covered and excluded items.',
  AdjusterCopilot: 'Assist field adjusters with damage estimates from photos and repair-shop quotes.',
  LegacyIntakeBot: 'Extract claimant details from free-text emails.',
  DisputeResolutionAgent: 'Investigate card disputes, gather merchant evidence and recommend a chargeback decision.',
  KycVerificationAgent: 'Verify identity documents and flag mismatches against application data.',
  BankingAssistant: 'Answer customer banking questions using the approved knowledge base.',
  LoanUnderwritingAgent: 'Draft a credit memo from financial statements and bureau data.',
  DischargeSummaryAgent: 'Draft patient discharge summaries from encounter notes for clinician review.',
  LabResultTriageAgent: 'Flag abnormal lab results and route them to the responsible clinician.',
  PriorAuthAgent: 'Complete payer prior-authorization forms from the clinical record.',
  CareNavigatorBot: 'Route patient scheduling requests to the right department.',
}

export function simAgents(projectId: string): AgentItem[] {
  const profile = profileFor(projectId) ?? PROFILES[0]
  return profile.agents.map((a, i) => ({
    id: `sim-agent-${profile.key}-${i + 1}`,
    project_id: projectId,
    key: a.name.replace(/([a-z])([A-Z])/g, '$1-$2').toLowerCase(),
    name: a.name,
    system_prompt: AGENT_PROMPTS[a.name] ?? `${a.name} system prompt.`,
    model: a.model,
    created_at: daysAgoIso(20 + i * 11),
    updated_at: hoursAgoIso(3 + i * 17),
  }))
}

export function actionItemDetail(row: ActionItemRow): ActionItemDetailResponse {
  const agent = String(row.scope?.agent_name ?? row.scope?.feature ?? row.project_id)
  const rationale: Record<string, string> = {
    model_downgrade: `${agent} quality on the candidate model matched the current model within 2% on sampled traces; most calls are short extraction tasks that do not need a frontier model.`,
    prompt_compress: `${agent} sends long, repetitive system prompts; LLMLingua-2 compression preserves task-critical tokens at the estimated ratio.`,
    runaway_risk: `${agent} has sessions looping past the p99 iteration budget, driving most of the project's tail spend.`,
    enable_cache: `${agent} receives a high share of near-duplicate prompts; semantic caching at the given threshold avoids repeat calls.`,
    batch_candidate: `${agent} workloads tolerate hour-scale latency and qualify for discounted batch processing.`,
    governance_gap: `${agent} is missing required attribution tags, so its spend cannot be charged back.`,
    untagged_spend: `${agent} emits calls without ae.agent_name, creating dark spend in chargeback reports.`,
  }
  return {
    ...row,
    rationale: rationale[row.kind] ?? 'Detected from recent telemetry with a stable savings estimate.',
    required_score_name: row.quality_risk === 'eval_required' ? `aep-eval-${row.id}` : null,
  }
}
