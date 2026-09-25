import type {
  ActionItemListResponse,
  AgentROIResponse,
  AttributionBreakdownResponse,
  BatchResponse,
  MetricsFilters,
  MetricsOverviewV2Response,
  RunawaySessionsResponse,
  SchedulerStatus,
  TailRiskResponse,
} from '../types'
import {
  PREVIEW_COST_PER_1K,
  PREVIEW_MONTHLY_SPEND_BASE,
  PREVIEW_MONTHLY_SPEND_OPTIMIZED,
  PREVIEW_MONTHLY_SAVINGS,
  PREVIEW_SAVINGS_PCT,
  PREVIEW_PROJECTS,
  PREVIEW_REQUESTS_M,
  PREVIEW_TEAMS,
  PREVIEW_TOKEN_BILLIONS,
} from './portfolio'
import { periodScale } from './workspace'
import { getPreviewState, type PreviewActionItem } from './store'

const WINDOW = '30d'

function windowBounds() {
  const to = new Date()
  const from = new Date(to)
  from.setDate(from.getDate() - 30)
  return { from: from.toISOString(), to: to.toISOString() }
}

function portfolioScale() {
  const s = getPreviewState()
  return s.costMultiplier * periodScale(s.period)
}

function trafficScale() {
  const s = getPreviewState()
  return s.trafficMultiplier * periodScale(s.period)
}

function monthlySpend(projectKey?: string) {
  const s = getPreviewState()
  const scale = portfolioScale()
  if (!projectKey) {
    return Math.round(s.monthlySpendUsd * scale)
  }
  const p = PREVIEW_PROJECTS.find((x) => x.key === projectKey)
  if (!p) return 0
  const share = p.monthlyCostUsd / PREVIEW_MONTHLY_SPEND_BASE
  return Math.round(s.monthlySpendUsd * share * scale)
}

function taskCount(projectKey?: string) {
  const scale = trafficScale()
  if (!projectKey) {
    return Math.round(PREVIEW_REQUESTS_M * 1_000_000 * scale)
  }
  const p = PREVIEW_PROJECTS.find((x) => x.key === projectKey)
  if (!p) return 0
  const share = p.requests / PREVIEW_PROJECTS.reduce((sum, x) => sum + x.requests, 0)
  return Math.round(PREVIEW_REQUESTS_M * 1_000_000 * share * scale)
}

function filterActions(project?: string, status?: string): PreviewActionItem[] {
  const { actionItems } = getPreviewState()
  let items = [...actionItems]
  if (project) {
    const p = PREVIEW_PROJECTS.find((x) => x.key === project)
    if (p) items = items.filter((i) => i.project_id === p.id)
  }
  if (status === 'open') {
    items = items.filter((i) => i.status === 'open')
  } else if (status === 'applied') {
    items = items.filter((i) => i.status === 'applied')
  } else if (status === 'dismissed') {
    items = items.filter((i) => i.status === 'dismissed')
  }
  return items
}

export function buildOverviewV2(filters: MetricsFilters & { window?: string }): MetricsOverviewV2Response {
  const { from, to } = windowBounds()
  const project = filters.project || ''
  const spend = monthlySpend(project || undefined)
  const tasks = taskCount(project || undefined)
  const cpt = tasks > 0 ? spend / tasks : null
  const s = getPreviewState()
  const openItems = filterActions(project || undefined, 'open')

  const byTeam = PREVIEW_TEAMS.map((t) => ({
    team: t.team,
    cost_usd: Math.round((t.spendUsd / PREVIEW_MONTHLY_SPEND_BASE) * spend),
    task_count: Math.round(tasks * (t.sharePct / 100)),
    pct_of_total: t.sharePct,
    tagged_pct: 94,
  }))

  const agentRows = getPreviewState().agents.slice(0, 6)
  const byAgent = agentRows.map((a) => ({
    agent_name: a.name,
    task_count: Math.round(tasks * (a.tasksEvaluated / 4_760_000)),
    cost_usd: Math.round(spend * (a.tasksEvaluated / 4_760_000)),
    tagged_pct: 91,
  }))

  const models = [
    { model: 'GPT-4.1', cost_usd: spend * 0.42, call_count: tasks * 0.38, pct_calls: 38 },
    { model: 'GPT-4.1-mini', cost_usd: spend * 0.28, call_count: tasks * 0.34, pct_calls: 34 },
    { model: 'Claude Sonnet', cost_usd: spend * 0.18, call_count: tasks * 0.14, pct_calls: 14 },
    { model: 'Gemini', cost_usd: spend * 0.08, call_count: tasks * 0.1, pct_calls: 10 },
    { model: 'text-embedding-3-large', cost_usd: spend * 0.04, call_count: tasks * 0.04, pct_calls: 4 },
  ]

  return {
    project,
    window: filters.window ?? WINDOW,
    cost_per_task: {
      project,
      feature: '',
      window_from: from,
      window_to: to,
      cost_per_task_usd: cpt,
      total_cost_usd: spend,
      task_count: tasks,
      truncated: false,
    },
    unit_trend: {
      project,
      feature: '',
      window_from: from,
      window_to: to,
      classification: 'HEALTHY',
      cost_growth_pct: s.optimizationApplied ? -6.8 : 2.4,
      usage_growth_pct: s.scenario === 'traffic_spike' ? 42 : 3.1,
    },
    trend_series: {
      project,
      window_from: from,
      window_to: to,
      series: Array.from({ length: 14 }, (_, i) => {
        const d = new Date()
        d.setDate(d.getDate() - (13 - i))
        const base = spend / 14
        return {
          date: d.toISOString().slice(0, 10),
          cost_usd: Math.round(base * (0.92 + i * 0.012)),
          task_count: Math.round(tasks / 14),
          token_count: Math.round((PREVIEW_TOKEN_BILLIONS * 1e9) / 14),
        }
      }),
    },
    tag_compliance: {
      project,
      window_from: from,
      window_to: to,
      total_task_count: tasks,
      tagged_task_count: Math.round(tasks * 0.96),
      untagged_task_count: Math.round(tasks * 0.04),
      tagged_pct: 96,
      untagged_pct: 4,
      total_cost_usd: spend,
      tagged_cost_usd: spend * 0.96,
      dark_spend_usd: spend * 0.04,
      dark_spend_pct: 4,
      by_team: byTeam,
      by_agent: byAgent,
      by_environment: [
        { environment: 'production', cost_usd: spend * 0.72, task_count: Math.round(tasks * 0.72), pct_of_total: 72 },
        { environment: 'staging', cost_usd: spend * 0.2, task_count: Math.round(tasks * 0.2), pct_of_total: 20 },
        { environment: 'development', cost_usd: spend * 0.08, task_count: Math.round(tasks * 0.08), pct_of_total: 8 },
      ],
      truncated: false,
    },
    guardrail_coverage: {
      project,
      window_from: from,
      window_to: to,
      agents: PREVIEW_PROJECTS.slice(0, 8).map((p) => ({
        agent_name: p.name,
        task_count: p.requests,
        cost_usd: p.monthlyCostUsd,
        guardrail_breach_count: p.riskScore >= 70 ? 2 : 0,
        breach_rate_pct: p.riskScore >= 70 ? 1.2 : 0.1,
        risk_level: p.riskScore >= 70 ? 'HIGH' : p.riskScore >= 50 ? 'MEDIUM' : 'LOW',
      })),
      total_agents: 8,
      agents_with_breaches: s.riskExposure === 'LOW' ? 1 : 3,
      coverage_pct: s.riskExposure === 'LOW' ? 88 : 72,
      truncated: false,
    },
    model_distribution: {
      project,
      window_from: from,
      window_to: to,
      models,
    },
    token_summary: {
      project,
      window_from: from,
      window_to: to,
      input_tokens: Math.round(PREVIEW_TOKEN_BILLIONS * 0.72 * 1e9),
      output_tokens: Math.round(PREVIEW_TOKEN_BILLIONS * 0.28 * 1e9),
      total_tokens: Math.round(PREVIEW_TOKEN_BILLIONS * 1e9),
      in_out_ratio: 2.57,
      truncated: false,
    },
    tail_risk: buildTailRisk(project),
    compression_stats: {
      project,
      window_from: from,
      window_to: to,
      compression_stats: [],
      total_calls: tasks,
      eligible_calls: Math.round(tasks * 0.4),
      compressed_calls: Math.round(tasks * 0.12),
      eligibility_pct: 40,
      compression_coverage_pct: 12,
      avg_compression_ratio_overall: 2.1,
      total_tokens_saved: Math.round(PREVIEW_TOKEN_BILLIONS * 0.08 * 1e9),
      cache_hit_rate_overall: 31,
      truncated: false,
    },
    budgets: [
      {
        id: 'budget-preview-1',
        project_id: PREVIEW_PROJECTS[0].id,
        scope_type: 'project',
        scope_value: PREVIEW_PROJECTS[0].key,
        limit_usd: 200_000,
        period: 'monthly',
        action: 'alert',
      },
    ],
    action_items: { items: openItems, total: openItems.length },
    model_usage_series: {
      granularity: 'day',
      buckets: Array.from({ length: 7 }, (_, i) => {
        const d = new Date()
        d.setDate(d.getDate() - (6 - i))
        return d.toISOString().slice(0, 10)
      }),
      models: models.slice(0, 3).map((m) => ({
        model: m.model,
        cost: m.cost_usd / 7,
        tokens: (PREVIEW_TOKEN_BILLIONS * 1e9 * (m.pct_calls / 100)) / 7,
        calls: m.call_count / 7,
        latencyP95: 720 * (getPreviewState().latencyMultiplier ?? 1),
        series: Array.from({ length: 7 }, (_, i) => ({
          ts: new Date(Date.now() - (6 - i) * 86400000).toISOString(),
          cost: m.cost_usd / 7,
          tokens: (PREVIEW_TOKEN_BILLIONS * 1e9 * (m.pct_calls / 100)) / 7,
          calls: m.call_count / 7,
          latencyP95: 720,
        })),
      })),
      totals: { cost: spend, tokens: PREVIEW_TOKEN_BILLIONS * 1e9, calls: tasks, latencyP95: 740 },
    },
    tier_auto_distribution: {
      project,
      feature: null,
      window_from: from,
      window_to: to,
      total_tier_auto_calls: Math.round(tasks * 0.62),
      quality_routed_calls: Math.round(tasks * 0.48),
      fallback_calls: Math.round(tasks * 0.14),
      tiers: [
        { tier: 'frontier', call_count: tasks * 0.38, pct_calls: 38, avg_router_score: 0.82 },
        { tier: 'mid', call_count: tasks * 0.44, pct_calls: 44, avg_router_score: 0.61 },
        { tier: 'oss', call_count: tasks * 0.18, pct_calls: 18, avg_router_score: 0.42 },
      ],
      avg_router_score: 0.64,
      truncated: false,
    },
    freshness: {
      computed_at: new Date().toISOString(),
      source_watermark: new Date().toISOString(),
      age_seconds: 12,
      is_stale: false,
    },
  }
}

export function buildTailRisk(project: string): TailRiskResponse {
  const { from, to } = windowBounds()
  const s = getPreviewState()
  const spend = monthlySpend()
  const p95 = (spend / taskCount()) * 4.2 * s.costMultiplier
  const p99 = p95 * 1.65
  return {
    project,
    feature: '',
    window_from: from,
    window_to: to,
    p50_cost_usd: p95 * 0.45,
    p95_cost_usd: p95,
    p99_cost_usd: p99,
    max_cost_usd: p99 * 1.2,
    tail_ratio: s.riskExposure === 'LOW' ? 2.1 : 3.4,
    p99_iterations: 8,
    p99_retries: 2,
    tail_alert: s.riskExposure !== 'LOW',
    guardrail_alert: s.scenario === 'budget_breach',
    tail_ratio_threshold: 3.0,
    task_count: taskCount(),
    truncated: false,
  }
}

function breakdownRow(tag: string, spendUsd: number, total: number, tasks: number): AttributionBreakdownResponse['dimensions']['team'][number] {
  return {
    tag_value: tag,
    spend_usd: spendUsd,
    pct_of_total: (spendUsd / total) * 100,
    task_count: tasks,
    cost_per_task: tasks > 0 ? spendUsd / tasks : 0,
    avg_tokens_per_task: 380,
    mom_pct: -2.4,
    badge: spendUsd / total > 0.25 ? 'HIGH_VOLUME' : null,
  }
}

export function buildAttributionBreakdown(project: string): AttributionBreakdownResponse {
  const { from, to } = windowBounds()
  const spend = monthlySpend()
  const tasks = taskCount()
  const teamRows = PREVIEW_TEAMS.map((t) =>
    breakdownRow(t.team, Math.round((t.spendUsd / PREVIEW_MONTHLY_SPEND_BASE) * spend), spend, Math.round(tasks * (t.sharePct / 100))),
  )
  return {
    project,
    window_from: from,
    window_to: to,
    total_cost_usd: spend,
    total_task_count: tasks,
    dimensions: {
      team: teamRows,
      feature: [
        breakdownRow('inference', spend * 0.78, spend, Math.round(tasks * 0.78)),
        breakdownRow('search', spend * 0.12, spend, Math.round(tasks * 0.12)),
        breakdownRow('batch', spend * 0.1, spend, Math.round(tasks * 0.1)),
      ],
      environment: [
        breakdownRow('production', spend * 0.74, spend, Math.round(tasks * 0.74)),
        breakdownRow('staging', spend * 0.18, spend, Math.round(tasks * 0.18)),
      ],
      user_segment: [breakdownRow('enterprise', spend * 0.62, spend, Math.round(tasks * 0.62))],
      agent_name: PREVIEW_PROJECTS.slice(0, 5).map((p) =>
        breakdownRow(p.name, p.monthlyCostUsd, spend, p.requests),
      ),
      usecase: [breakdownRow('copilot', spend * 0.55, spend, Math.round(tasks * 0.55))],
    },
    heatmap: {
      rows: PREVIEW_TEAMS.map((t) => t.team),
      cols: ['GPT-4.1', 'GPT-4.1-mini', 'Claude Sonnet'],
      spend: PREVIEW_TEAMS.map((t) => [
        (t.spendUsd / PREVIEW_MONTHLY_SPEND_BASE) * spend * 0.5,
        (t.spendUsd / PREVIEW_MONTHLY_SPEND_BASE) * spend * 0.35,
        (t.spendUsd / PREVIEW_MONTHLY_SPEND_BASE) * spend * 0.15,
      ]),
      cost_per_task: PREVIEW_TEAMS.map(() => [0.031, 0.018, 0.024]),
    },
    truncated: false,
  }
}

export function buildAttributionBatch(projects: string[]): BatchResponse<AttributionBreakdownResponse> {
  const results: Record<string, AttributionBreakdownResponse> = {}
  const errors: Record<string, string> = {}
  for (const key of projects) {
    results[key] = buildAttributionBreakdown(key)
  }
  return { window: WINDOW, results, errors }
}

export function buildActionItemList(projectId?: string, status?: string): ActionItemListResponse {
  const items = filterActions(projectId, status)
  return { items, total: items.length }
}

export function buildAgentRoi(project: string): AgentROIResponse {
  const { from, to } = windowBounds()
  const spend = monthlySpend()
  return {
    project,
    window_from: from,
    window_to: to,
    monthly_normalization_days: 30,
    calculated_at: new Date().toISOString(),
    status: 'ok',
    agents: PREVIEW_PROJECTS.slice(0, 6).map((p) => ({
      agent_name: p.name,
      feature: 'inference',
      project: p.key,
      window_from: from,
      window_to: to,
      window_days: 30,
      monthly_run_rate_spend_usd: p.monthlyCostUsd,
      total_tasks: p.requests,
      successful_tasks: Math.round(p.requests * (1 - p.errorRatePct / 100)),
      judged_tasks: Math.round(p.requests * 0.4),
      unjudged_tasks: Math.round(p.requests * 0.6),
      observed_llm_spend_usd: p.monthlyCostUsd,
      pct_of_total_spend: (p.monthlyCostUsd / spend) * 100,
      optimization_savings_usd: p.optimizationUsdMo * 12,
      optimization_pct: (p.optimizationUsdMo / p.monthlyCostUsd) * 100,
      status: 'active',
      evidence_summary: 'Illustrative portfolio metrics',
    })),
  }
}

export function buildRunawaySessions(project: string): RunawaySessionsResponse {
  const { from, to } = windowBounds()
  const s = getPreviewState()
  return {
    project,
    window_from: from,
    window_to: to,
    sessions: s.scenario === 'traffic_spike'
      ? [
          {
            trace_id: 'trace-preview-1',
            name: 'Customer Support Copilot burst',
            cost_usd: 842,
            timestamp: to,
            feature: 'support',
            agent_name: 'Customer Support Copilot',
            guardrail_breached: false,
          },
        ]
      : [],
    p95_threshold_usd: 12.4,
    total_above_threshold: s.scenario === 'traffic_spike' ? 3 : 0,
    max_cost_usd: 842,
    estimated_waste_usd: s.scenario === 'traffic_spike' ? 420 : 0,
    truncated: false,
  }
}

export function buildSchedulerStatus(): SchedulerStatus {
  return {
    last_run_at: new Date().toISOString(),
    next_run_at: new Date(Date.now() + 3600_000).toISOString(),
    last_item_count: getPreviewState().pendingActions,
    last_error: null,
  }
}

export function previewKpis() {
  const s = getPreviewState()
  const spend = monthlySpend()
  const optimized = s.optimizationApplied
  return {
    monthlySpend: spend,
    projectedSpend: optimized ? PREVIEW_MONTHLY_SPEND_OPTIMIZED : spend - PREVIEW_MONTHLY_SAVINGS,
    savingsOpportunity: PREVIEW_MONTHLY_SAVINGS,
    savingsPct: PREVIEW_SAVINGS_PCT,
    tokenBillions: PREVIEW_TOKEN_BILLIONS,
    requestsM: PREVIEW_REQUESTS_M * s.trafficMultiplier,
    costPer1k: PREVIEW_COST_PER_1K * (spend / PREVIEW_MONTHLY_SPEND_BASE),
    budgetUtil: s.budgetBreachProject ? 96 : 72.4,
    risk: s.riskExposure,
    opportunities: 12,
    pendingActions: s.pendingActions,
    spendTrendPct: optimized ? -6.8 : -6.8,
  }
}
