import type { MetricsFilters } from '../types'
import {
  applyPreviewOptimization,
  approvePreviewAction,
  executePreviewAction,
  getPreviewState,
  rejectPreviewAction,
  refreshSamplePortfolio,
  resetPreviewState,
  setPreviewScenario,
} from './store'
import {
  buildActionItemList,
  buildAgentRoi,
  buildAttributionBatch,
  buildAttributionBreakdown,
  buildOverviewV2,
  buildRunawaySessions,
  buildSchedulerStatus,
  buildTailRisk,
} from './responses'
import { getPreviewProjectsResponse } from './store'

function parseFilters(url: URL): MetricsFilters & { window?: string; limit?: number } {
  return {
    project: url.searchParams.get('project') ?? '',
    feature: url.searchParams.get('feature') ?? '',
    from: url.searchParams.get('from') ?? undefined,
    to: url.searchParams.get('to') ?? undefined,
    window: url.searchParams.get('window') ?? undefined,
    limit: url.searchParams.get('limit') ? Number(url.searchParams.get('limit')) : undefined,
  }
}

/** In-process BFF routing for preview mode (no network). */
export async function routePreviewApi<T>(path: string, options?: RequestInit): Promise<T> {
  const url = new URL(path, 'http://preview.local')
  const method = (options?.method ?? 'GET').toUpperCase()
  const pathname = url.pathname

  if (pathname === '/api/metrics/projects') {
    return getPreviewProjectsResponse() as T
  }

  if (pathname === '/api/metrics/overview-v2') {
    return buildOverviewV2(parseFilters(url)) as T
  }

  if (pathname === '/api/metrics/overview') {
    const v2 = buildOverviewV2(parseFilters(url))
    return {
      cost_per_task: v2.cost_per_task,
      cost_per_outcome: {
        ...v2.cost_per_task,
        cost_per_outcome_usd: 0.42,
        successful_task_count: v2.cost_per_task.task_count,
        outcome_threshold: 0.7,
      },
      tail_risk: v2.tail_risk,
      unit_trend: v2.unit_trend,
    } as T
  }

  if (pathname === '/api/metrics/tail-risk') {
    return buildTailRisk(url.searchParams.get('project') ?? '') as T
  }

  if (pathname === '/api/metrics/tag-compliance') {
    const v2 = buildOverviewV2(parseFilters(url))
    return v2.tag_compliance as T
  }

  if (pathname === '/api/metrics/agent-guardrail-coverage') {
    const v2 = buildOverviewV2(parseFilters(url))
    return v2.guardrail_coverage as T
  }

  if (pathname === '/api/metrics/model-distribution') {
    const v2 = buildOverviewV2(parseFilters(url))
    return v2.model_distribution as T
  }

  if (pathname === '/api/metrics/cost-trend-series') {
    const v2 = buildOverviewV2(parseFilters(url))
    return v2.trend_series as T
  }

  if (pathname === '/api/metrics/token-summary') {
    const v2 = buildOverviewV2(parseFilters(url))
    return v2.token_summary as T
  }

  if (pathname === '/api/metrics/compression-stats') {
    const v2 = buildOverviewV2(parseFilters(url))
    return v2.compression_stats as T
  }

  if (pathname === '/api/metrics/tier-auto-distribution') {
    const v2 = buildOverviewV2(parseFilters(url))
    return v2.tier_auto_distribution as T
  }

  if (pathname === '/api/metrics/cost-per-task') {
    const v2 = buildOverviewV2(parseFilters(url))
    return v2.cost_per_task as T
  }

  if (pathname === '/api/metrics/attribution-breakdown') {
    return buildAttributionBreakdown(url.searchParams.get('project') ?? '') as T
  }

  if (pathname === '/api/metrics/attribution-breakdown/batch') {
    const projects = (url.searchParams.get('projects') ?? '').split(',').filter(Boolean)
    return buildAttributionBatch(projects) as T
  }

  if (pathname === '/api/metrics/agent-roi') {
    return buildAgentRoi(url.searchParams.get('project') ?? '') as T
  }

  if (pathname === '/api/metrics/runaway-sessions') {
    return buildRunawaySessions(url.searchParams.get('project') ?? '') as T
  }

  if (pathname === '/api/metrics/retry-sessions') {
    return { project: '', sessions: [], truncated: false } as T
  }

  if (pathname === '/api/scheduler/status') {
    return buildSchedulerStatus() as T
  }

  if (pathname === '/api/metrics/sync' && method === 'POST') {
    refreshSamplePortfolio()
    return {
      rows_synced: 0,
      targets: 10,
      windows: 1,
      snapshots_written: 10,
      duration_ms: 420,
      error: null,
      status: 'started',
    } as T
  }

  if (pathname === '/api/metrics/refresh-status') {
    return {
      last_run_at: new Date().toISOString(),
      rows_synced: 0,
      snapshots_written: 10,
      duration_ms: 380,
      error: null,
      is_running: false,
    } as T
  }

  if (pathname === '/api/action-items') {
    const project = url.searchParams.get('project') ?? undefined
    const status = url.searchParams.get('status') ?? undefined
    return buildActionItemList(project, status) as T
  }

  const actionMatch = pathname.match(/^\/api\/action-items\/([^/]+)$/)
  if (actionMatch && method === 'GET') {
    const id = actionMatch[1]
    const item = getPreviewState().actionItems.find((i) => i.id === id)
    if (!item) throw Object.assign(new Error('Not found'), { status: 404 })
    return { ...item, rationale: (item.scope as { rationale?: string }).rationale ?? null, required_score_name: null } as T
  }

  const applyMatch = pathname.match(/^\/api\/action-items\/([^/]+)\/apply$/)
  if (applyMatch && method === 'POST') {
    executePreviewAction(applyMatch[1])
    return { status: 'applied', item_id: applyMatch[1] } as T
  }

  const dismissMatch = pathname.match(/^\/api\/action-items\/([^/]+)\/dismiss$/)
  if (dismissMatch && method === 'POST') {
    rejectPreviewAction(dismissMatch[1])
    const item = getPreviewState().actionItems.find((i) => i.id === dismissMatch[1])
    return item as T
  }

  if (pathname === '/api/control-plane/agents') {
    const agents = getPreviewState().agents.map((a) => ({
      id: a.id,
      name: a.name,
      project_id: url.searchParams.get('project_id') ?? '',
      status: a.status,
      metadata: { objective: a.objective },
    }))
    return agents as T
  }

  if (pathname.startsWith('/api/gateway/') || pathname.startsWith('/api/compressor/')) {
    if (method === 'POST') {
      return {
        content: 'Illustrative response — no live model was invoked for this workspace.',
        model: 'Claude Sonnet',
        usage: { input_tokens: 420, output_tokens: 180, total_tokens: 600 },
        policy: { result: 'PASS' },
        routing: { approved: true },
        estimated_cost_usd: 0.018,
        intent: 'Document summarization',
        complexity: 'Medium',
        risk: 'Low',
      } as T
    }
    return { status: 'ok' } as T
  }

  // Safe empty fallbacks for ancillary metrics screens.
  if (pathname.startsWith('/api/metrics/') || pathname.startsWith('/api/discovery/')) {
    return (null as unknown) as T
  }

  if (pathname.startsWith('/api/control-plane/')) {
    return ([] as unknown) as T
  }

  throw Object.assign(new Error(`Preview route not mocked: ${pathname}`), { status: 501 })
}

export function previewControl(action: string, payload?: { id?: string }) {
  switch (action) {
    case 'reset':
      resetPreviewState()
      break
    case 'apply_optimization':
      applyPreviewOptimization()
      break
    case 'traffic_spike':
      setPreviewScenario('traffic_spike')
      break
    case 'model_failure':
      setPreviewScenario('model_failure')
      break
    case 'budget_breach':
      setPreviewScenario('budget_breach')
      break
    case 'clear_scenario':
      setPreviewScenario('none')
      break
    case 'approve_action':
      if (payload?.id) approvePreviewAction(payload.id)
      break
    case 'execute_action':
      if (payload?.id) executePreviewAction(payload.id)
      break
    default:
      break
  }
}
