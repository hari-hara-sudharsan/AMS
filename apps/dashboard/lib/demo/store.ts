import type { ActionItemRow } from '../types'
import {
  PREVIEW_ACTIONS_INITIAL,
  PREVIEW_MONTHLY_SPEND_BASE,
  PREVIEW_MONTHLY_SPEND_OPTIMIZED,
  PREVIEW_PROJECTS,
  type PreviewProjectKey,
} from './portfolio'
import type { WorkspacePeriod } from './workspace'

export interface WorkspaceNotification {
  id: string
  message: string
  tone: 'success' | 'info' | 'warning'
}

export interface WorkspaceActivity {
  id: string
  timeLabel: string
  actor: string
  message: string
}

export interface WorkspaceWorkflow {
  running: boolean
  step: number
  totalSteps: number
  label: string
}

export type PreviewScenario = 'none' | 'traffic_spike' | 'model_failure' | 'budget_breach'
export type PreviewWorkflowStage = 'pending' | 'approved' | 'executed' | 'rejected'

export interface PreviewActionItem extends ActionItemRow {
  payload: ActionItemRow['payload'] & {
    preview_priority?: 'HIGH' | 'MEDIUM' | 'LOW'
    preview_stage?: PreviewWorkflowStage
    monthly_savings_usd?: number
    confidence_pct?: number
    recommendation_title?: string
  }
}

export interface PreviewAgentRuntime {
  id: string
  name: string
  status: 'ACTIVE' | 'IDLE' | 'ALERT'
  lastRun: string
  tasksEvaluated: number
  actionsGenerated: number
  successRatePct: number
  objective: string
  projectedSavingsMo: number | null
}

export interface PreviewPolicyRow {
  id: string
  label: string
  value: string
  enabled: boolean
}

export interface PreviewPolicyEvaluation {
  id: string
  requestLabel: string
  policy: string
  result: 'PASS' | 'REVIEW REQUIRED' | 'FAIL'
}

export interface PreviewPortfolioState {
  revision: number
  period: WorkspacePeriod
  optimizationApplied: boolean
  scenario: PreviewScenario
  monthlySpendUsd: number
  pendingActions: number
  executedActions: number
  riskExposure: 'LOW' | 'MEDIUM' | 'HIGH'
  trafficMultiplier: number
  latencyMultiplier: number
  costMultiplier: number
  modelFailureModel: string | null
  modelRerouted: boolean
  budgetBreachProject: PreviewProjectKey | null
  actionItems: PreviewActionItem[]
  agents: PreviewAgentRuntime[]
  policies: PreviewPolicyRow[]
  policyEvaluations: PreviewPolicyEvaluation[]
  notifications: WorkspaceNotification[]
  activity: WorkspaceActivity[]
  workflow: WorkspaceWorkflow
  lastWalkthroughAt: string | null
}

function buildInitialActivity(): WorkspaceActivity[] {
  return [
    { id: 'act-1', timeLabel: '08:42', actor: 'Cost Optimization Agent', message: 'identified optimization opportunity' },
    { id: 'act-2', timeLabel: '08:43', actor: 'Risk Monitoring Agent', message: 'completed portfolio risk scan' },
    { id: 'act-3', timeLabel: '08:44', actor: 'Governance Agent', message: 'evaluated routing recommendation' },
    { id: 'act-4', timeLabel: '08:45', actor: 'Action Item Engine', message: 'created 7 recommendations' },
  ]
}

let activitySeq = 100

function nextActivity(actor: string, message: string, prev: WorkspaceActivity[]): WorkspaceActivity[] {
  activitySeq += 1
  const mins = 46 + (activitySeq % 20)
  const timeLabel = `08:${mins}`
  return [{ id: `act-${activitySeq}`, timeLabel, actor, message }, ...prev].slice(0, 24)
}

function nextNotification(
  message: string,
  tone: WorkspaceNotification['tone'],
  prev: WorkspaceNotification[],
  revision: number,
): WorkspaceNotification[] {
  const id = `ntf-${revision}-${prev.length}`
  return [{ id, message, tone }, ...prev].slice(0, 5)
}

function bumpRevision(next: PreviewPortfolioState): PreviewPortfolioState {
  return { ...next, revision: next.revision + 1 }
}

function buildInitialActionItems(): PreviewActionItem[] {
  const rows: Array<{
    id: string
    projectKey: PreviewProjectKey
    kind: string
    title: string
    monthly: number
    priority: 'HIGH' | 'MEDIUM' | 'LOW'
    confidence: number
    rationale: string
    model?: string
    recommended?: string
  }> = [
    {
      id: 'prev-ai-001',
      projectKey: 'customer-support-copilot',
      kind: 'model_downgrade',
      title: 'Review model routing policy',
      monthly: 8_420,
      priority: 'HIGH',
      confidence: 94,
      rationale: 'Route classification workloads to GPT-4.1-mini while keeping escalation on GPT-4.1.',
      model: 'GPT-4.1',
      recommended: 'GPT-4.1-mini',
    },
    {
      id: 'prev-ai-002',
      projectKey: 'enterprise-search',
      kind: 'enable_cache',
      title: 'Increase semantic cache utilization',
      monthly: 5_180,
      priority: 'MEDIUM',
      confidence: 91,
      rationale: 'Repeated retrieval queries show low cache hit rate; raise similarity threshold.',
    },
    {
      id: 'prev-ai-003',
      projectKey: 'document-intelligence',
      kind: 'model_downgrade',
      title: 'Route low-complexity extraction workloads',
      monthly: 4_720,
      priority: 'MEDIUM',
      confidence: 88,
      rationale: 'Extraction tasks under complexity threshold can use a lower-cost model tier.',
    },
    {
      id: 'prev-ai-004',
      projectKey: 'engineering-copilot',
      kind: 'routing_policy',
      title: 'Adaptive model routing',
      monthly: 3_960,
      priority: 'MEDIUM',
      confidence: 86,
      rationale: 'Introduce tiered routing based on prompt complexity scoring.',
    },
    {
      id: 'prev-ai-005',
      projectKey: 'marketing-intelligence',
      kind: 'prompt_compress',
      title: 'Review prompt token budget',
      monthly: 2_400,
      priority: 'LOW',
      confidence: 82,
      rationale: 'Compress recurring campaign brief templates to reduce input tokens.',
    },
    {
      id: 'prev-ai-006',
      projectKey: 'fraud-detection-assistant',
      kind: 'enable_cache',
      title: 'Expand cache coverage for feature lookups',
      monthly: 620,
      priority: 'LOW',
      confidence: 79,
      rationale: 'Stable feature vectors qualify for longer TTL semantic cache.',
    },
    {
      id: 'prev-ai-007',
      projectKey: 'claims-intelligence',
      kind: 'batch_candidate',
      title: 'Batch non-urgent claim summarization',
      monthly: 840,
      priority: 'LOW',
      confidence: 77,
      rationale: 'Defer overnight batch window for non-SLA workloads.',
    },
  ]

  return rows.map((r) => {
    const project = PREVIEW_PROJECTS.find((p) => p.key === r.projectKey)!
    return {
      id: r.id,
      project_id: project.id,
      kind: r.kind,
      scope: {
        agent_name: project.name,
        team: project.team,
        project_id: project.key,
        rationale: r.rationale,
        model: r.model,
        recommended_model: r.recommended,
      },
      est_savings_usd_yr: r.monthly * 12,
      quality_risk: r.priority === 'HIGH' ? 'eval_required' : 'none',
      status: 'open',
      payload: {
        savings_band: { low: r.monthly * 10, mid: r.monthly * 12, high: r.monthly * 14 },
        preview_priority: r.priority,
        preview_stage: 'pending',
        monthly_savings_usd: r.monthly,
        confidence_pct: r.confidence,
        recommendation_title: r.title,
      },
      created_at: '2026-03-01T12:00:00.000Z',
      resolved_at: null,
    }
  })
}

function buildInitialAgents(): PreviewAgentRuntime[] {
  return [
    {
      id: 'agent-cost',
      name: 'Cost Optimization Agent',
      status: 'ACTIVE',
      lastRun: '2 min ago',
      tasksEvaluated: 10,
      actionsGenerated: PREVIEW_ACTIONS_INITIAL,
      successRatePct: 96,
      objective: 'Identify portfolio-wide savings with quality guardrails',
      projectedSavingsMo: 26_680,
    },
    {
      id: 'agent-gov',
      name: 'Governance Agent',
      status: 'ACTIVE',
      lastRun: '6 min ago',
      tasksEvaluated: 48,
      actionsGenerated: 3,
      successRatePct: 99,
      objective: 'Evaluate policy compliance for high-risk workloads',
      projectedSavingsMo: null,
    },
    {
      id: 'agent-route',
      name: 'Routing Agent',
      status: 'ACTIVE',
      lastRun: '4 min ago',
      tasksEvaluated: 1_240,
      actionsGenerated: 5,
      successRatePct: 94,
      objective: 'Recommend tier-aware routing changes',
      projectedSavingsMo: 12_400,
    },
    {
      id: 'agent-risk',
      name: 'Risk Monitoring Agent',
      status: 'ACTIVE',
      lastRun: '1 min ago',
      tasksEvaluated: 10,
      actionsGenerated: 2,
      successRatePct: 97,
      objective: 'Monitor tail spend and budget utilization',
      projectedSavingsMo: null,
    },
    {
      id: 'agent-budget',
      name: 'Budget Agent',
      status: 'IDLE',
      lastRun: '18 min ago',
      tasksEvaluated: 10,
      actionsGenerated: 1,
      successRatePct: 100,
      objective: 'Forecast spend against monthly limits',
      projectedSavingsMo: null,
    },
    {
      id: 'agent-anomaly',
      name: 'Anomaly Detection Agent',
      status: 'IDLE',
      lastRun: '22 min ago',
      tasksEvaluated: 4_760_000,
      actionsGenerated: 0,
      successRatePct: 93,
      objective: 'Detect traffic and cost anomalies',
      projectedSavingsMo: null,
    },
  ]
}

export function createInitialPreviewState(): PreviewPortfolioState {
  activitySeq = 100
  return {
    revision: 0,
    period: '30d',
    optimizationApplied: false,
    scenario: 'none',
    monthlySpendUsd: PREVIEW_MONTHLY_SPEND_BASE,
    pendingActions: PREVIEW_ACTIONS_INITIAL,
    executedActions: 0,
    riskExposure: 'MEDIUM',
    trafficMultiplier: 1,
    latencyMultiplier: 1,
    costMultiplier: 1,
    modelFailureModel: null,
    modelRerouted: false,
    budgetBreachProject: null,
    actionItems: buildInitialActionItems(),
    agents: buildInitialAgents(),
    policies: [
      { id: 'p1', label: 'Monthly budget limit', value: '$200K / month', enabled: true },
      { id: 'p2', label: 'Model allowlist', value: 'Enabled', enabled: true },
      { id: 'p3', label: 'High-risk workload approval', value: 'Required', enabled: true },
      { id: 'p4', label: 'Production deployment approval', value: 'Required', enabled: true },
    ],
    policyEvaluations: [
      {
        id: 'e1',
        requestLabel: 'Customer Support workload',
        policy: 'Budget compliance',
        result: 'PASS',
      },
      {
        id: 'e2',
        requestLabel: 'High-cost model for low-complexity task',
        policy: 'Cost optimization',
        result: 'REVIEW REQUIRED',
      },
    ],
    notifications: [],
    activity: buildInitialActivity(),
    workflow: { running: false, step: 0, totalSteps: 14, label: '' },
    lastWalkthroughAt: null,
  }
}

let state: PreviewPortfolioState = createInitialPreviewState()
const listeners = new Set<() => void>()

export function getPreviewState(): PreviewPortfolioState {
  return state
}

export function subscribePreviewState(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

function commit(next: PreviewPortfolioState) {
  state = bumpRevision(next)
  listeners.forEach((l) => l())
}

export function setWorkspacePeriod(period: WorkspacePeriod) {
  commit({ ...state, period })
}

export function setWorkflowProgress(step: number, label: string, running = true) {
  commit({
    ...state,
    workflow: { ...state.workflow, running, step, label, totalSteps: 14 },
  })
}

export function clearWorkflowProgress() {
  commit({
    ...state,
    workflow: { running: false, step: 0, totalSteps: 14, label: '' },
  })
}

export function dismissNotification(id: string) {
  commit({
    ...state,
    notifications: state.notifications.filter((n) => n.id !== id),
  })
}

export function setPreviewScenarioWithFeedback(scenario: PreviewScenario) {
  setPreviewScenario(scenario)
  let activity = state.activity
  let notifications = state.notifications
  let agents = state.agents
  let modelRerouted = state.modelRerouted

  if (scenario === 'traffic_spike') {
    activity = nextActivity('Anomaly Detection Agent', 'detected elevated traffic volatility', activity)
    notifications = nextNotification('Traffic anomaly detected — review adaptive routing.', 'warning', notifications, state.revision)
    agents = agents.map((a) =>
      a.id === 'agent-anomaly' ? { ...a, status: 'ACTIVE', lastRun: 'Just now' } : a,
    )
  } else if (scenario === 'model_failure') {
    activity = nextActivity('Routing Agent', 'rerouted affected workload', activity)
    notifications = nextNotification('Model unavailable — traffic rerouted to alternate tier.', 'warning', notifications, state.revision)
    modelRerouted = true
  } else if (scenario === 'budget_breach') {
    activity = nextActivity('Budget Agent', 'flagged budget threshold for Customer Support Copilot', activity)
    notifications = nextNotification('Budget threshold approaching — governance review required.', 'warning', notifications, state.revision)
  }

  commit({ ...state, activity, notifications, agents, modelRerouted })
}

export function restoreFailedModel() {
  if (!state.modelFailureModel) return
  const activity = nextActivity('Routing Agent', 'restored primary model availability', state.activity)
  const notifications = nextNotification('Primary model restored.', 'success', state.notifications, state.revision)
  commit({
    ...state,
    modelFailureModel: null,
    modelRerouted: false,
    riskExposure: state.optimizationApplied ? 'LOW' : 'MEDIUM',
    activity,
    notifications,
  })
}

export function resetPreviewState() {
  commit(createInitialPreviewState())
}

export function applyPreviewOptimization() {
  const activity = nextActivity('Optimization Engine', 'applied portfolio adjustment', state.activity)
  const notifications = nextNotification('Optimization executed — risk exposure reduced.', 'success', state.notifications, state.revision)
  const next = { ...state, optimizationApplied: true, activity, notifications }
  next.monthlySpendUsd = PREVIEW_MONTHLY_SPEND_OPTIMIZED
  next.riskExposure = 'LOW'
  next.pendingActions = countOpenActions(next.actionItems)
  next.agents = next.agents.map((a) =>
    a.id === 'agent-cost'
      ? { ...a, projectedSavingsMo: 26_680, actionsGenerated: 7, lastRun: 'Just now' }
      : a,
  )
  commit(next)
}

function countOpenActions(items: PreviewActionItem[]) {
  return items.filter((i) => i.status === 'open' && i.payload.preview_stage !== 'rejected').length
}

export function setPreviewScenario(scenario: PreviewScenario) {
  const next = { ...state, scenario }
  if (scenario === 'traffic_spike') {
    next.trafficMultiplier = 1.42
    next.latencyMultiplier = 1.18
    next.costMultiplier = 1.31
    next.riskExposure = 'HIGH'
    next.actionItems = ensureSpikeAction(next.actionItems)
  } else if (scenario === 'model_failure') {
    next.modelFailureModel = 'GPT-4.1'
    next.riskExposure = 'HIGH'
  } else if (scenario === 'budget_breach') {
    next.budgetBreachProject = 'customer-support-copilot'
    next.riskExposure = 'HIGH'
    next.actionItems = ensureBudgetAction(next.actionItems)
  } else {
    next.trafficMultiplier = 1
    next.latencyMultiplier = 1
    next.costMultiplier = 1
    next.modelFailureModel = null
    next.budgetBreachProject = null
  }
  next.pendingActions = countOpenActions(next.actionItems)
  commit(next)
}

function ensureSpikeAction(items: PreviewActionItem[]): PreviewActionItem[] {
  if (items.some((i) => i.id === 'prev-ai-spike')) return items
  const project = PREVIEW_PROJECTS[0]
  return [
    ...items,
    {
      id: 'prev-ai-spike',
      project_id: project.id,
      kind: 'routing_policy',
      scope: {
        agent_name: project.name,
        team: project.team,
        rationale: 'Peak-hour traffic detected — enable adaptive routing for burst traffic.',
      },
      est_savings_usd_yr: 6_000,
      quality_risk: 'eval_required',
      status: 'open',
      payload: {
        savings_band: { low: 4_800, mid: 6_000, high: 7_200 },
        preview_priority: 'HIGH',
        preview_stage: 'pending',
        monthly_savings_usd: 500,
        recommendation_title: 'Enable adaptive routing for peak traffic',
      },
      created_at: new Date().toISOString(),
      resolved_at: null,
    },
  ]
}

function ensureBudgetAction(items: PreviewActionItem[]): PreviewActionItem[] {
  if (items.some((i) => i.id === 'prev-ai-budget')) return items
  const project = PREVIEW_PROJECTS[0]
  return [
    ...items,
    {
      id: 'prev-ai-budget',
      project_id: project.id,
      kind: 'governance_gap',
      scope: {
        agent_name: project.name,
        team: project.team,
        rationale: 'Budget utilization at 96% — review workload routing before threshold is exceeded.',
      },
      est_savings_usd_yr: 0,
      quality_risk: 'high',
      status: 'open',
      payload: {
        preview_priority: 'HIGH',
        preview_stage: 'pending',
        monthly_savings_usd: 0,
        recommendation_title: 'Review workload routing before budget threshold',
      },
      created_at: new Date().toISOString(),
      resolved_at: null,
    },
  ]
}

export function approvePreviewAction(id: string) {
  const items = state.actionItems.map((item) => {
    if (item.id !== id) return item
    return {
      ...item,
      payload: { ...item.payload, preview_stage: 'approved' as PreviewWorkflowStage },
    }
  })
  commit({ ...state, actionItems: items, pendingActions: countOpenActions(items) })
}

export function executePreviewAction(id: string) {
  const items = state.actionItems.map((item) => {
    if (item.id !== id) return item
    const monthly = item.payload.monthly_savings_usd ?? 0
    const applied = {
      ...item,
      status: 'applied' as const,
      payload: { ...item.payload, preview_stage: 'executed' as PreviewWorkflowStage },
      resolved_at: new Date().toISOString(),
    }
    if (monthly > 0 && !state.optimizationApplied) {
      // Partial savings until full optimization run
    }
    return applied
  })
  const executedSavings = items
    .filter((i) => i.payload.preview_stage === 'executed')
    .reduce((s, i) => s + (i.payload.monthly_savings_usd ?? 0), 0)
  const spend = Math.max(
    PREVIEW_MONTHLY_SPEND_OPTIMIZED,
    PREVIEW_MONTHLY_SPEND_BASE - Math.min(executedSavings, PREVIEW_MONTHLY_SPEND_BASE - PREVIEW_MONTHLY_SPEND_OPTIMIZED),
  )
  const executed = items.filter((i) => i.payload.preview_stage === 'executed').length
  const title = items.find((i) => i.id === id)?.payload.recommendation_title ?? 'Recommendation'
  const activity = nextActivity('Optimization Engine', `executed ${title}`, state.activity)
  const notifications = nextNotification('Routing optimization approved and executed.', 'success', state.notifications, state.revision)
  commit({
    ...state,
    actionItems: items,
    monthlySpendUsd: state.optimizationApplied ? PREVIEW_MONTHLY_SPEND_OPTIMIZED : spend,
    pendingActions: countOpenActions(items),
    executedActions: executed,
    activity,
    notifications,
  })
}

export function approveAndExecuteAction(id: string) {
  approvePreviewAction(id)
  executePreviewAction(id)
}

export function bulkApproveAndExecute(ids: string[]) {
  for (const id of ids) {
    approvePreviewAction(id)
    executePreviewAction(id)
  }
  pushNotificationBulk(`${ids.length} items approved and executed.`)
}

function pushNotificationBulk(message: string) {
  const notifications = nextNotification(message, 'success', state.notifications, state.revision)
  commit({ ...state, notifications })
}

export function rejectPreviewAction(id: string) {
  const items = state.actionItems.map((item) => {
    if (item.id !== id) return item
    return {
      ...item,
      status: 'dismissed' as const,
      payload: { ...item.payload, preview_stage: 'rejected' as PreviewWorkflowStage },
      resolved_at: new Date().toISOString(),
    }
  })
  commit({ ...state, actionItems: items, pendingActions: countOpenActions(items) })
}

export function markWalkthroughComplete() {
  commit({ ...state, lastWalkthroughAt: new Date().toISOString() })
}

export function refreshSamplePortfolio() {
  const activity = nextActivity('Portfolio Sync', 'refreshed illustrative portfolio metrics', state.activity)
  const notifications = nextNotification('Portfolio refreshed.', 'info', state.notifications, state.revision)
  commit({ ...state, activity, notifications })
}

export function getPreviewProjectsResponse() {
  const projectMap: Record<string, string> = {}
  const projects: string[] = []
  for (const p of PREVIEW_PROJECTS) {
    projectMap[p.id] = p.key
    projects.push(p.key)
  }
  return { projects, projectMap, features: ['support', 'claims', 'search', 'engineering', 'marketing'] }
}
