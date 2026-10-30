/**
 * Simulation API router — returns mock JSON for dashboard BFF routes when
 * AMS_SIMULATION_MODE is enabled. Unhandled paths return null (fall through to real backends).
 * Edge-safe: called from middleware, so it must not import Node-only modules.
 */
import { type NextRequest, NextResponse } from 'next/server'
import {
  actionItemDetail,
  buildOverviewV2,
  getSimulationState,
  simAgentGate,
  simAgentRoi,
  simAgents,
  simAttributionBatch,
  simAttributionTrend,
  simCachedBatch,
  simChargeback,
  simCompliance,
  simComplianceBatch,
  simCostPerOutcome,
  simMetric,
  simProjectsResponse,
  simRetrySessions,
  simRunawaySessions,
  simSchedulerStatus,
} from '@/lib/simulation/data'
import type { ActionItemRow } from '@/lib/types'

function json(data: unknown, status = 200): NextResponse {
  return NextResponse.json(data, { status, headers: { 'x-ams-simulation': '1' } })
}

function filterActionItems(sp: URLSearchParams): { items: ActionItemRow[]; total: number } {
  const state = getSimulationState()
  const project = sp.get('project') ?? sp.get('project_id') ?? ''
  const statusRaw = sp.get('status') ?? 'open'
  const statuses = new Set(statusRaw.split(',').map((s) => s.trim()).filter(Boolean))

  let items = state.actionItems
  if (project) items = items.filter((i) => i.project_id === project)
  if (statuses.size > 0) items = items.filter((i) => statuses.has(i.status))

  return { items, total: items.length }
}

function pushHistory(item: ActionItemRow, from: string, to: string): void {
  const state = getSimulationState()
  state.history.unshift({
    id: `sim-hist-${Date.now()}`,
    action_item_id: item.id,
    project_id: item.project_id,
    kind: item.kind,
    feature: String(item.scope?.feature ?? ''),
    from_status: from,
    to_status: to,
    changed_at: new Date().toISOString(),
    payload: item.payload,
    scope: item.scope,
  })
}

/** Stable per-item eval score in [0.78, 0.94) so each gate run looks distinct. */
function evalScoreFor(id: string): number {
  let h = 0
  for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0
  return Math.round((0.78 + (h % 1600) / 10_000) * 1000) / 1000
}

// Single-metric endpoints served from the shared ledger in data.ts.
const METRIC_ENDPOINTS = new Set([
  'cost-per-task',
  'unit-trend',
  'trend',
  'cost-trend-series',
  'tag-compliance',
  'agent-guardrail-coverage',
  'model-distribution',
  'model-usage',
  'token-summary',
  'tail-risk',
  'compression-stats',
  'tier-auto-distribution',
  'routing-distribution',
  'cost-histogram',
  'cost-by-feature',
])

export async function simulateApiRequest(request: NextRequest): Promise<NextResponse | null> {
  const { pathname } = request.nextUrl
  const method = request.method.toUpperCase()
  const sp = request.nextUrl.searchParams

  if (method === 'GET' && pathname === '/api/metrics/projects') {
    return json(simProjectsResponse())
  }
  if (method === 'GET' && pathname === '/api/metrics/overview-v2') {
    return json(buildOverviewV2(sp))
  }
  if (method === 'GET' && pathname === '/api/metrics/overview') {
    const v2 = buildOverviewV2(sp)
    return json({
      cost_per_task: v2.cost_per_task,
      cost_per_outcome: simCostPerOutcome(sp),
      tail_risk: v2.tail_risk,
      unit_trend: v2.unit_trend,
    })
  }
  if (method === 'GET' && pathname === '/api/metrics/cost-per-outcome') {
    return json(simCostPerOutcome(sp))
  }
  if (method === 'GET' && pathname === '/api/metrics/cached-batch') {
    return json(simCachedBatch(sp))
  }
  const metricMatch = pathname.match(/^\/api\/metrics\/([a-z-]+)$/)
  if (method === 'GET' && metricMatch && METRIC_ENDPOINTS.has(metricMatch[1])) {
    return json(simMetric(metricMatch[1], sp))
  }
  if (method === 'POST' && pathname === '/api/metrics/agent-roi/refresh') {
    return json({ status: 'started' })
  }
  if (method === 'GET' && pathname === '/api/metrics/agent-roi') {
    return json(simAgentRoi(sp))
  }
  if (method === 'GET' && pathname === '/api/metrics/attribution-breakdown/batch') {
    return json(simAttributionBatch(sp))
  }
  if (method === 'GET' && pathname === '/api/metrics/attribution-breakdown') {
    const project = sp.get('project')?.trim() || 'claims-intake'
    const batch = simAttributionBatch(new URLSearchParams({ ...Object.fromEntries(sp), projects: project }))
    return json(batch.results[project])
  }
  if (method === 'GET' && pathname === '/api/metrics/chargeback') {
    return json(simChargeback(sp))
  }
  if (method === 'GET' && pathname === '/api/metrics/attribution-trend') {
    return json(simAttributionTrend(sp))
  }
  if (method === 'GET' && pathname === '/api/metrics/compliance/batch') {
    return json(simComplianceBatch(sp))
  }
  if (method === 'GET' && pathname === '/api/metrics/compliance') {
    return json(simCompliance(sp))
  }
  if (method === 'GET' && pathname === '/api/metrics/agent-gate') {
    return json(simAgentGate(sp))
  }
  if (method === 'GET' && pathname === '/api/metrics/runaway-sessions') {
    return json(simRunawaySessions(sp))
  }
  if (method === 'GET' && pathname === '/api/metrics/retry-sessions') {
    return json(simRetrySessions(sp))
  }
  if (method === 'GET' && pathname === '/api/metrics/tail-risk-sync-status') {
    const state = getSimulationState()
    return json({
      last_run_at: state.lastSyncAt,
      snapshots_written: 36,
      duration_ms: 1_340,
      error: null,
    })
  }
  if (method === 'POST' && pathname === '/api/metrics/tail-risk-sync') {
    getSimulationState().lastSyncAt = new Date().toISOString()
    return json({ status: 'started' })
  }
  if (method === 'POST' && pathname === '/api/metrics/sync') {
    getSimulationState().lastSyncAt = new Date().toISOString()
    return json({
      rows_synced: 1200,
      targets: 8,
      windows: 3,
      snapshots_written: 24,
      duration_ms: 900,
      error: null,
      status: 'started',
    })
  }
  if (method === 'GET' && pathname === '/api/metrics/refresh-status') {
    const state = getSimulationState()
    return json({
      last_run_at: state.lastSyncAt,
      rows_synced: 1200,
      snapshots_written: 24,
      duration_ms: 900,
      error: null,
      is_running: false,
    })
  }

  if (method === 'GET' && pathname === '/api/action-items') {
    return json(filterActionItems(sp))
  }
  if (method === 'GET' && pathname === '/api/action-items/history') {
    return json({ history: getSimulationState().history })
  }
  if (method === 'GET' && pathname === '/api/scheduler/status') {
    return json(simSchedulerStatus())
  }

  const actionItemMatch = pathname.match(/^\/api\/action-items\/([^/]+)(\/[^/]+)?$/)
  if (actionItemMatch) {
    const id = decodeURIComponent(actionItemMatch[1])
    const sub = actionItemMatch[2] ?? ''
    const state = getSimulationState()
    const item = state.actionItems.find((i) => i.id === id)

    if (method === 'GET' && !sub) {
      if (!item) return json({ error: 'not found' }, 404)
      return json(actionItemDetail(item))
    }
    if (method === 'GET' && sub === '/eval-score') {
      const score = state.evalScores[id]
      if (score === undefined) {
        return json({ eval_score: null, threshold: 0.7, eval_score_at: null, per_trace_scores: [] })
      }
      return json({
        eval_score: score,
        threshold: 0.7,
        eval_score_at: new Date().toISOString(),
        per_trace_scores: Array.from({ length: 12 }, (_, i) => {
          const s = Math.min(1, Math.max(0, score + (((i * 37) % 11) - 5) / 50))
          return { trace_id: `${id}-trace-${String(i + 1).padStart(2, '0')}`, score: s, passed: s >= 0.7 }
        }),
      })
    }
    if (method === 'POST' && sub === '/trigger-eval') {
      const score = evalScoreFor(id)
      state.evalScores[id] = score
      return json({
        traces_sampled: 12,
        scores_submitted: 12,
        mean_score: score,
        gate_passed: score >= 0.7,
        threshold: 0.7,
      })
    }
    if (method === 'POST' && sub === '/apply') {
      if (!item) return json({ error: 'not found' }, 404)
      if (item.quality_risk === 'eval_required' && (state.evalScores[id] ?? 0) < 0.7) {
        return json(
          { eval_status: 'pending', required_score: `aep-eval-${id}`, threshold: 0.7 },
          422,
        )
      }
      pushHistory(item, item.status, 'applied')
      item.status = 'applied'
      item.resolved_at = new Date().toISOString()
      return json({ id, status: 'applied', litellm_response: { simulation: true }, warn: null })
    }
    if (method === 'POST' && sub === '/dismiss') {
      if (!item) return json({ error: 'not found' }, 404)
      pushHistory(item, item.status, 'dismissed')
      item.status = 'dismissed'
      item.resolved_at = new Date().toISOString()
      return json(item)
    }
    if (method === 'POST' && sub === '/reopen') {
      if (!item) return json({ error: 'not found' }, 404)
      pushHistory(item, item.status, 'open')
      item.status = 'open'
      item.resolved_at = null
      return json(item)
    }
    if (method === 'POST' && sub === '/revert') {
      if (!item) return json({ error: 'not found' }, 404)
      pushHistory(item, item.status, 'reverted')
      item.status = 'reverted'
      return json({ id, status: 'reverted', warn: null })
    }
  }

  if (method === 'GET' && pathname === '/api/discovery/pending') {
    return json({
      pending: [
        {
          project_key: 'legacy-intake',
          spend_usd_7d: 612.4,
          call_count_7d: 14_820,
          missing_tags: ['ae.agent_name', 'ae.team'],
        },
      ],
    })
  }
  if (method === 'GET' && pathname === '/api/models') {
    // Null body = "registry unavailable": the dashboard keeps its static pricing table.
    return json(null)
  }
  if (method === 'GET' && pathname === '/api/discovery/agents') {
    return json({
      agents: [
        { agent_name: 'LegacyIntakeBot', project_key: 'claims-intake', missing_tags: ['ae.agent_name'] },
      ],
    })
  }
  if (method === 'POST' && (pathname === '/api/discovery/register' || pathname === '/api/discovery/review')) {
    return json({ status: 'ok', simulation: true })
  }
  if (method === 'GET' && pathname === '/api/control-plane/agents') {
    const projectId = sp.get('project_id') ?? 'claims-intake'
    return json(simAgents(projectId))
  }
  if (method === 'GET' && pathname === '/api/control-plane/budgets') {
    return json(getSimulationState().budgets)
  }
  if (method === 'POST' && pathname === '/api/control-plane/budgets') {
    return json({ id: `sim-budget-${Date.now()}`, status: 'created', simulation: true })
  }
  if (method === 'GET' && pathname === '/api/control-plane/routing-tables') {
    return json(getSimulationState().routingTables)
  }
  if (method === 'POST' && pathname === '/api/control-plane/routing-tables') {
    return json({ id: `sim-route-${Date.now()}`, status: 'created', simulation: true })
  }
  if (method === 'POST' && pathname.match(/^\/api\/control-plane\/routing-tables\/[^/]+\/revert$/)) {
    return json({ status: 'reverted', simulation: true })
  }
  if (method === 'POST' && (pathname === '/api/control-plane/cache/toggle' || pathname === '/api/control-plane/compression/toggle')) {
    return json({ status: 'ok', simulation: true })
  }
  const featureSettingsMatch = pathname.match(
    /^\/api\/control-plane\/projects\/([^/]+)\/feature-settings$/,
  )
  if (method === 'GET' && featureSettingsMatch) {
    const settings = getSimulationState().featureSettings
    return json({ ...settings, project_id: decodeURIComponent(featureSettingsMatch[1]) })
  }
  if (method === 'POST' && featureSettingsMatch) {
    return json({ status: 'ok', simulation: true })
  }

  if (method === 'GET' && pathname === '/api/playground/workflows') {
    return json(getSimulationState().workflows)
  }
  if (method === 'POST' && pathname === '/api/playground/workflows') {
    return json({ id: `sim-wf-${Date.now()}`, status: 'saved', simulation: true })
  }
  if (method === 'DELETE' && pathname.startsWith('/api/playground/workflows/')) {
    return new NextResponse(null, { status: 204 })
  }
  if (method === 'POST' && pathname === '/api/compressor/compress') {
    let text = 'Sample prompt text for compression simulation.'
    try {
      const body = await request.json()
      if (typeof body?.text === 'string') text = body.text
    } catch {
      /* ignore */
    }
    // Drop filler words and collapse whitespace — a cheap stand-in for LLMLingua-2.
    const FILLER = /\b(the|a|an|please|kindly|very|really|just|that|which|in order to|basically)\b\s*/gi
    const compressed = text.replace(FILLER, '').replace(/\s+/g, ' ').trim()
    const before = Math.max(1, Math.round(text.length / 4))
    const after = Math.max(1, Math.round(compressed.length / 4))
    return json({
      compressed,
      ratio: Math.round((before / after) * 100) / 100,
      tokens_before: before,
      tokens_after: after,
      source: 'local',
    })
  }
  if (method === 'GET' && pathname === '/api/compressor/health') {
    return json({ status: 'ok', simulation: true })
  }
  // /api/gateway/* routes handle simulation themselves (Node runtime), so fall through.
  return null
}
