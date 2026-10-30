import type {
  AgentItem,
  TriggerEvalResult,
  EvalScoreResponse,
  CostPerTaskResponse,
  CostPerOutcomeResponse,
  TailRiskResponse,
  TrendResponse,
  MetricsOverviewResponse,
  MetricsOverviewV2Response,
  ActionItemListResponse,
  ApplyActionItemResponse,
  RevertActionItemResponse,
  MetricsFilters,
  ActionItemRow,
  CostTrendSeriesResponse,
  CostByFeatureResponse,
  ModelDistributionResponse,
  RoutingDistributionResponse,
  TierAutoDistributionResponse,
  CompressionStatsResponse,
  TagComplianceResponse,
  AttributionBreakdownResponse,
  ChargebackResponse,
  AttributionTrendResponse,
  ComplianceResponse,
  BatchResponse,
  AgentGateResponse,
  RunawaySessionsResponse,
  RetrySessionsResponse,
  CostHistogramResponse,
  AgentGuardrailCoverageResponse,
  SchedulerStatus,
  ActionItemDetailResponse,
  ActionItemHistoryResponse,
  BudgetVersion,
  BudgetCreateRequest,
  BudgetResponse,
  RoutingTableVersion,
  RoutingTableResponse,
  RevertRoutingTableResponse,
  CacheToggleRequest,
  CacheToggleResponse,
  CompressionToggleRequest,
  FeatureSettings,
  CompressionToggleResponse,
  VirtualKeyCreateRequest,
  VirtualKeyCreateResponse,
  CompressRequest,
  CompressResponse,
  CompressorHealthResponse,
  TokenSummaryResponse,
  SyncResultResponse,
  RefreshStatusResponse,
  AgentROIResponse,
} from './types'

async function apiFetch<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(path, { ...options, cache: 'no-store', credentials: 'same-origin' })
  const text = await res.text()
  const parseBody = (): unknown => {
    if (!text.trim()) return null
    try {
      return JSON.parse(text) as unknown
    } catch {
      return null
    }
  }
  if (!res.ok) {
    const body = parseBody()
    throw Object.assign(new Error(`API error ${res.status}`), { status: res.status, body })
  }
  return parseBody() as T
}

function buildUrl(base: string, filters: MetricsFilters): string {
  const url = new URL(base, window.location.origin)
  if (filters.project) url.searchParams.set('project', filters.project)
  if (filters.feature) url.searchParams.set('feature', filters.feature)
  if (filters.from) url.searchParams.set('from', filters.from)
  if (filters.to) url.searchParams.set('to', filters.to)
  return url.toString()
}

export const api = {
  metrics: {
    overview: (f: MetricsFilters) =>
      apiFetch<MetricsOverviewResponse>(buildUrl('/api/metrics/overview', f)),
    overviewV2: (f: MetricsFilters & { window?: string }, options?: RequestInit) => {
      const url = new URL('/api/metrics/overview-v2', window.location.origin)
      if (f.project) url.searchParams.set('project', f.project)
      if (f.feature) url.searchParams.set('feature', f.feature)
      if (f.from) url.searchParams.set('from', f.from)
      if (f.to) url.searchParams.set('to', f.to)
      if (f.window) url.searchParams.set('window', f.window)
      return apiFetch<MetricsOverviewV2Response>(url.toString(), options)
    },
    costPerTask: (f: MetricsFilters) =>
      apiFetch<CostPerTaskResponse>(buildUrl('/api/metrics/cost-per-task', f)),
    costPerOutcome: (f: MetricsFilters) =>
      apiFetch<CostPerOutcomeResponse>(buildUrl('/api/metrics/cost-per-outcome', f)),
    tailRisk: (f: MetricsFilters) =>
      apiFetch<TailRiskResponse>(buildUrl('/api/metrics/tail-risk', f)),
    unitTrend: (f: MetricsFilters) =>
      apiFetch<TrendResponse>(buildUrl('/api/metrics/unit-trend', f)),
    costTrendSeries: (f: MetricsFilters) =>
      apiFetch<CostTrendSeriesResponse>(buildUrl('/api/metrics/cost-trend-series', f)),
    costByFeature: (f: MetricsFilters) =>
      apiFetch<CostByFeatureResponse>(buildUrl('/api/metrics/cost-by-feature', f)),
    modelDistribution: (f: MetricsFilters) =>
      apiFetch<ModelDistributionResponse>(buildUrl('/api/metrics/model-distribution', f)),
    routingDistribution: (f: MetricsFilters) =>
      apiFetch<RoutingDistributionResponse>(buildUrl('/api/metrics/routing-distribution', f)),
    tierAutoDistribution: (f: MetricsFilters) =>
      apiFetch<TierAutoDistributionResponse>(buildUrl('/api/metrics/tier-auto-distribution', f)),
    compressionStats: (f: MetricsFilters) =>
      apiFetch<CompressionStatsResponse>(buildUrl('/api/metrics/compression-stats', f)),
    tagCompliance: (f: MetricsFilters) =>
      apiFetch<TagComplianceResponse>(buildUrl('/api/metrics/tag-compliance', f)),
    attributionBreakdown: (f: MetricsFilters) =>
      apiFetch<AttributionBreakdownResponse>(buildUrl('/api/metrics/attribution-breakdown', f)),
    attributionBreakdownBatch: (projects: string[], from?: string, to?: string) => {
      const url = new URL('/api/metrics/attribution-breakdown/batch', window.location.origin)
      url.searchParams.set('projects', projects.join(','))
      if (from) url.searchParams.set('from', from)
      if (to) url.searchParams.set('to', to)
      return apiFetch<BatchResponse<AttributionBreakdownResponse>>(url.toString())
    },
    chargeback: (f: MetricsFilters) =>
      apiFetch<ChargebackResponse>(buildUrl('/api/metrics/chargeback', f)),
    attributionTrend: (f: MetricsFilters) =>
      apiFetch<AttributionTrendResponse>(buildUrl('/api/metrics/attribution-trend', f)),
    compliance: (f: MetricsFilters) =>
      apiFetch<ComplianceResponse>(buildUrl('/api/metrics/compliance', f)),
    complianceBatch: (projects: string[], from?: string, to?: string) => {
      const url = new URL('/api/metrics/compliance/batch', window.location.origin)
      url.searchParams.set('projects', projects.join(','))
      if (from) url.searchParams.set('from', from)
      if (to) url.searchParams.set('to', to)
      return apiFetch<BatchResponse<ComplianceResponse>>(url.toString())
    },
    agentGate: (f: MetricsFilters) =>
      apiFetch<AgentGateResponse>(buildUrl('/api/metrics/agent-gate', f)),
    runawaySessions: (f: MetricsFilters & { limit?: number }) => {
      const url = new URL('/api/metrics/runaway-sessions', window.location.origin)
      if (f.project) url.searchParams.set('project', f.project)
      if (f.feature) url.searchParams.set('feature', f.feature)
      if (f.from) url.searchParams.set('from', f.from)
      if (f.to) url.searchParams.set('to', f.to)
      if (f.limit) url.searchParams.set('limit', String(f.limit))
      return apiFetch<RunawaySessionsResponse>(url.toString())
    },
    retrySessions: (f: MetricsFilters & { limit?: number }) => {
      const url = new URL('/api/metrics/retry-sessions', window.location.origin)
      if (f.project) url.searchParams.set('project', f.project)
      if (f.feature) url.searchParams.set('feature', f.feature)
      if (f.from) url.searchParams.set('from', f.from)
      if (f.to) url.searchParams.set('to', f.to)
      if (f.limit) url.searchParams.set('limit', String(f.limit))
      return apiFetch<RetrySessionsResponse>(url.toString())
    },
    costHistogram: (f: MetricsFilters) =>
      apiFetch<CostHistogramResponse>(buildUrl('/api/metrics/cost-histogram', f)),
    agentGuardrailCoverage: (f: MetricsFilters) =>
      apiFetch<AgentGuardrailCoverageResponse>(buildUrl('/api/metrics/agent-guardrail-coverage', f)),
    tokenSummary: (f: MetricsFilters) =>
      apiFetch<TokenSummaryResponse>(buildUrl('/api/metrics/token-summary', f)),
    sync: () =>
      apiFetch<SyncResultResponse>('/api/metrics/sync', { method: 'POST' }),
    refreshStatus: () =>
      apiFetch<RefreshStatusResponse>('/api/metrics/refresh-status'),
    agentROI: (f: MetricsFilters) =>
      apiFetch<AgentROIResponse>(buildUrl('/api/metrics/agent-roi', f)),
    refreshAgentROI: () => apiFetch<{ status: string }>('/api/metrics/agent-roi/refresh', { method: 'POST' }),
  },
  actionItems: {
    list: (projectId?: string, status?: string) => {
      const url = new URL('/api/action-items', window.location.origin)
      if (projectId) url.searchParams.set('project', projectId)
      if (status) url.searchParams.set('status', status)
      return apiFetch<ActionItemListResponse>(url.toString())
    },
    get: (id: string, projectId?: string) => {
      const url = new URL(`/api/action-items/${id}`, window.location.origin)
      if (projectId) url.searchParams.set('project_id', projectId)
      return apiFetch<ActionItemDetailResponse>(url.toString())
    },
    apply: (id: string, projectId?: string, overrides?: { max_budget?: number }) => {
      const url = new URL(`/api/action-items/${id}/apply`, window.location.origin)
      if (projectId) url.searchParams.set('project_id', projectId)
      return apiFetch<ApplyActionItemResponse>(url.toString(), {
        method: 'POST',
        ...(overrides ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(overrides) } : {}),
      })
    },
    dismiss: (id: string, projectId?: string) => {
      const url = new URL(`/api/action-items/${id}/dismiss`, window.location.origin)
      if (projectId) url.searchParams.set('project_id', projectId)
      return apiFetch<ActionItemRow>(url.toString(), { method: 'POST' })
    },
    reopen: (id: string, projectId?: string) => {
      const url = new URL(`/api/action-items/${id}/reopen`, window.location.origin)
      if (projectId) url.searchParams.set('project_id', projectId)
      return apiFetch<ActionItemRow>(url.toString(), { method: 'POST' })
    },
    revert: (id: string, projectId?: string) => {
      const url = new URL(`/api/action-items/${id}/revert`, window.location.origin)
      if (projectId) url.searchParams.set('project_id', projectId)
      return apiFetch<RevertActionItemResponse>(url.toString(), { method: 'POST' })
    },
    evalScore: (id: string, projectId?: string) => {
      const url = new URL(`/api/action-items/${id}/eval-score`, window.location.origin)
      if (projectId) url.searchParams.set('project_id', projectId)
      return apiFetch<EvalScoreResponse>(url.toString())
    },
    triggerEval: (id: string, projectId?: string) => {
      const url = new URL(`/api/action-items/${id}/trigger-eval`, window.location.origin)
      if (projectId) url.searchParams.set('project_id', projectId)
      return apiFetch<TriggerEvalResult>(url.toString(), { method: 'POST' })
    },
    history: (projectId?: string, feature?: string) => {
      const url = new URL('/api/action-items/history', window.location.origin)
      if (projectId) url.searchParams.set('project_id', projectId)
      if (feature) url.searchParams.set('feature', feature)
      return apiFetch<ActionItemHistoryResponse>(url.toString())
    },
  },
  scheduler: {
    status: () => apiFetch<SchedulerStatus>('/api/scheduler/status'),
  },
  controlPlane: {
    toggleCache: (req: CacheToggleRequest) =>
      apiFetch<CacheToggleResponse>('/api/control-plane/cache/toggle', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(req),
      }),
    getFeatureSettings: (projectId: string) =>
      apiFetch<FeatureSettings>(
        new URL(
          `/api/control-plane/projects/${encodeURIComponent(projectId)}/feature-settings`,
          window.location.origin,
        ).toString(),
      ),
    toggleCompression: (req: CompressionToggleRequest) =>
      apiFetch<CompressionToggleResponse>('/api/control-plane/compression/toggle', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(req),
      }),
    listBudgets: (projectId: string) => {
      const url = new URL('/api/control-plane/budgets', window.location.origin)
      url.searchParams.set('project_id', projectId)
      return apiFetch<BudgetVersion[]>(url.toString())
    },
    createBudget: (req: BudgetCreateRequest) =>
      apiFetch<BudgetResponse>('/api/control-plane/budgets', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(req),
      }),
    listRoutingTables: (projectId: string) => {
      const url = new URL('/api/control-plane/routing-tables', window.location.origin)
      url.searchParams.set('project_id', projectId)
      return apiFetch<RoutingTableVersion[]>(url.toString())
    },
    createRoutingTable: (payload: Record<string, unknown>) =>
      apiFetch<RoutingTableResponse>('/api/control-plane/routing-tables', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ payload }),
      }),
    revertRoutingTable: (versionId: string, projectId: string) => {
      const url = new URL(`/api/control-plane/routing-tables/${versionId}/revert`, window.location.origin)
      url.searchParams.set('project_id', projectId)
      return apiFetch<RevertRoutingTableResponse>(url.toString(), { method: 'POST' })
    },
    createVirtualKey: (projectId: string, req: VirtualKeyCreateRequest) =>
      apiFetch<VirtualKeyCreateResponse>(`/api/control-plane/projects/${projectId}/virtual-keys`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(req),
      }),
  },
  agents: {
    list: (projectId: string) => {
      const url = new URL('/api/control-plane/agents', window.location.origin)
      url.searchParams.set('project_id', projectId)
      return apiFetch<AgentItem[]>(url.toString())
    },
  },
  compressor: {
    compress: (req: CompressRequest) =>
      apiFetch<CompressResponse>('/api/compressor/compress', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(req),
      }),
    health: () =>
      apiFetch<CompressorHealthResponse>('/api/compressor/health'),
  },
}

export type { ActionItemRow }
