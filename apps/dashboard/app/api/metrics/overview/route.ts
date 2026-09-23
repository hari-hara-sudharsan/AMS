import { type NextRequest } from 'next/server'
import { proxyFetch, serviceBase } from '../../_proxy'

export async function GET(request: NextRequest) {
  const sp = request.nextUrl.searchParams
  const project = sp.get('project') ?? ''
  const feature = sp.get('feature') ?? ''
  const from = sp.get('from') ?? ''
  const to = sp.get('to') ?? ''

  if (!project) return Response.json({ error: 'project required' }, { status: 400 })

  const base = serviceBase('ECONOMICS_SERVICE_URL')
  const url = new URL('/metrics/overview', base)
  url.searchParams.set('project', project)
  if (feature) url.searchParams.set('feature', feature)
  if (from) url.searchParams.set('from', from)
  if (to) url.searchParams.set('to', to)

  const response = await proxyFetch(url.toString())
  if (!response.ok) {
    return Response.json(emptyOverview(project, feature, from, to))
  }
  return response
}

function emptyOverview(project: string, feature: string, from: string, to: string) {
  return {
    cost_per_task: {
      project,
      feature,
      window_from: from,
      window_to: to,
      cost_per_task_usd: null,
      total_cost_usd: 0,
      task_count: 0,
      truncated: false,
      note: 'Economics Service unavailable; showing empty fallback data.',
    },
    cost_per_outcome: {
      project,
      feature,
      window_from: from,
      window_to: to,
      cost_per_outcome_usd: null,
      successful_task_count: 0,
      task_count: 0,
      outcome_threshold: 0.7,
      truncated: false,
      note: 'Economics Service unavailable; showing empty fallback data.',
    },
    tail_risk: {
      project,
      feature,
      window_from: from,
      window_to: to,
      p50_cost_usd: null,
      p95_cost_usd: null,
      p99_cost_usd: null,
      max_cost_usd: null,
      tail_ratio: null,
      p99_iterations: null,
      tail_alert: false,
      guardrail_alert: false,
      tail_ratio_threshold: 3,
      task_count: 0,
      truncated: false,
    },
    unit_trend: {
      project,
      feature,
      window_from: from,
      window_to: to,
      classification: 'INSUFFICIENT_DATA',
      cost_growth_pct: null,
      usage_growth_pct: null,
    },
  }
}