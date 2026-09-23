// Types mirroring backend Pydantic response shapes
// Economics Service (port 8001)
export interface AgentROIItem {
  agent_name: string; feature: string; project: string; window_from: string; window_to: string; window_days: number
  monthly_run_rate_spend_usd: number; total_tasks: number; successful_tasks: number; judged_tasks: number; unjudged_tasks: number
  observed_llm_spend_usd: number; pct_of_total_spend: number; cost_per_task_usd?: number | null; cost_per_outcome_usd?: number | null
  outcome_unit?: string | null; outcome_count_label?: string | null
  spend_per_successful_task_usd?: number | null; human_minutes_per_task?: number | null
  human_hours_saved?: number | null; speed_improvement_pct?: number | null; market_hourly_rate?: number | null; market_currency?: string | null
  human_role?: string | null; geography?: string | null; human_value_avoided_usd?: number | null; net_value_usd?: number | null
  roi_pct?: number | null; optimization_savings_usd: number; optimization_pct: number; confidence?: number | null
  status: string; evidence_summary?: string | null; calculation_timestamp?: string | null
}
export interface AgentROIResponse { project: string; window_from: string; window_to: string; monthly_normalization_days: number; calculated_at?: string | null; status: string; agents: AgentROIItem[] }
export interface CostPerTaskResponse {
  project: string
  feature: string
  window_from: string
  window_to: string
  cost_per_task_usd: number | null
  total_cost_usd: number
  task_count: number
  truncated: boolean
  note?: string
}

export interface CostPerOutcomeResponse {
  project: string
  feature: string
  window_from: string
  window_to: string
  cost_per_outcome_usd: number | null
  successful_task_count: number
  task_count: number
  outcome_threshold: number
  truncated: boolean
  note?: string
}

export interface TailRiskResponse {
  project: string
  feature: string
  window_from: string
  window_to: string
  p50_cost_usd: number | null
  p95_cost_usd: number | null
  p99_cost_usd: number | null
  max_cost_usd: number | null
  tail_ratio: number | null
  p99_iterations: number | null
  p99_retries?: number | null
  tail_alert: boolean
  guardrail_alert: boolean
  tail_ratio_threshold: number
  task_count: number
  truncated: boolean
}

export type TrendClassification = 'HEALTHY' | 'DECAY' | 'INSUFFICIENT_DATA'

export interface TrendResponse {
  project: string
  feature: string
  window_from: string
  window_to: string
  classification: TrendClassification
  cost_growth_pct: number | null
  usage_growth_pct: number | null
}

export interface MetricsOverviewResponse {
  cost_per_task: CostPerTaskResponse
  cost_per_outcome: CostPerOutcomeResponse
  tail_risk: TailRiskResponse
  unit_trend: TrendResponse
}

export interface OverviewFreshness {
  computed_at: string | null
  source_watermark: string | null
  age_seconds: number | null
  is_stale: boolean
}

export interface MetricsOverviewV2Response {
  project: string
  window: string
  cost_per_task: CostPerTaskResponse
  unit_trend: TrendResponse
  trend_series: CostTrendSeriesResponse
  tag_compliance: TagComplianceResponse
  guardrail_coverage: AgentGuardrailCoverageResponse
  model_distribution: ModelDistributionResponse
  token_summary: TokenSummaryResponse
  tail_risk: TailRiskResponse
  compression_stats: CompressionStatsResponse
  model_usage_series?: {
    granularity: string
    buckets: string[]
    models: Array<{ model: string; cost: number; tokens: number; calls: number; latencyP95: number; series: Array<{ ts: string; cost: number; tokens: number; calls: number; latencyP95: number }> }>
    totals: { cost: number; tokens: number; calls?: number; latencyP95?: number }
  }
  tier_auto_distribution?: TierAutoDistributionResponse
  budgets: BudgetVersion[]
  action_items: ActionItemListResponse
  freshness: OverviewFreshness
}

export interface SyncResultResponse {
  rows_synced: number
  targets: number
  windows: number
  snapshots_written: number
  duration_ms: number
  error: string | null
  // 202 async contract: 'started' when a background cycle was kicked off,
  // 'already_running' when one was already in flight. Absent on the legacy
  // synchronous 200 response (which returns the full summary above).
  status?: 'started' | 'already_running'
}

export interface RefreshStatusSyncState {
  last_seen_start_time: string | null
  last_success_at: string | null
  last_error: string | null
  rows_processed: number
}

export interface RefreshStatusResponse {
  last_run_at: string | null
  rows_synced: number | null
  snapshots_written: number | null
  duration_ms: number | null
  error: string | null
  // Present once the async sync contract lands: true while a cycle is running.
  is_running?: boolean
  targets?: number
  windows?: number
  sync_state?: RefreshStatusSyncState
}

// Action-Item Engine (port 8002)
export type QualityRisk = 'none' | 'eval_required' | 'high'
export type ActionItemStatus = 'open' | 'applied' | 'dismissed' | 'reverted'

export interface ActionItemRow {
  id: string
  project_id: string | null
  kind: string
  scope: Record<string, unknown>
  est_savings_usd_yr: number | null
  quality_risk: QualityRisk
  status: ActionItemStatus
  payload: Record<string, unknown>
  created_at: string | null
  resolved_at: string | null
}

export interface ActionItemListResponse {
  items: ActionItemRow[]
  total: number
}

// Eval-gate HTTP 422 detail shape from AIE
export interface EvalGateError {
  eval_status: 'pending'
  required_score: string  // e.g. 'aep-eval-{id}'
  threshold: number       // e.g. 0.7
}

// Control Plane (port 8003)
export interface ApplyActionItemResponse {
  id: string
  status: 'applied'
  litellm_response: Record<string, unknown> | null
  warn: string | null
}

export interface RevertActionItemResponse {
  id: string
  status: 'reverted'
  warn: string | null
}

export interface ActionItemHistoryEntry {
  id: string
  action_item_id: string
  project_id: string | null
  kind: string
  feature: string
  from_status: string
  to_status: string
  changed_at: string | null
  payload: Record<string, unknown>
  scope: Record<string, unknown>
}

export interface ActionItemHistoryResponse {
  history: ActionItemHistoryEntry[]
}

// Filter types for UI components
export interface MetricsFilters {
  project?: string
  feature?: string
  from?: string   // ISO datetime string
  to?: string     // ISO datetime string
}

// Phase 07 additions
export interface TrendSeriesPoint {
  date: string
  cost_usd: number
  task_count: number
  token_count: number
}

export interface CostTrendSeriesResponse {
  project: string
  window_from: string
  window_to: string
  series: TrendSeriesPoint[]
}

export interface FeatureBreakdownItem {
  feature: string
  cost_usd: number
  task_count: number
  pct_of_total: number
}

export interface CostByFeatureResponse {
  project: string
  window_from: string
  window_to: string
  features: FeatureBreakdownItem[]
}

export interface ModelDistributionItem {
  model: string
  call_count: number
  cost_usd: number
  pct_calls: number
}

export interface ModelDistributionResponse {
  project: string
  window_from: string
  window_to: string
  models: ModelDistributionItem[]
}

export interface SchedulerStatus {
  last_run_at: string | null
  next_run_at: string | null
  last_item_count: number | null
  last_error: string | null
}

export interface ActionItemDetailResponse extends ActionItemRow {
  rationale: string | null
  required_score_name: string | null
}

export interface PerTraceScore {
  trace_id: string | null
  score: number
  passed?: boolean
  reasoning?: string
  input_preview?: string
  original_output?: string
  candidate_output?: string
  candidate_label?: string
}

export interface EvalScoreResponse {
  eval_score: number | null
  threshold: number | null
  eval_score_at?: string | null
  per_trace_scores?: PerTraceScore[]
  langfuse_host?: string
}

export interface TriggerEvalResult {
  traces_sampled: number
  scores_submitted: number
  mean_score: number
  gate_passed: boolean
  threshold?: number
  langfuse_scores_persisted?: number
  per_trace_scores?: PerTraceScore[]
  langfuse_host?: string
}

// Phase 08: Wave 3 - Optimization Impact

export interface RoutingDistributionItem {
  routed_to: string
  call_count: number
  cost_saved_usd: number
  confidence_avg: number
  pct_calls: number
}

export interface RoutingDistributionResponse {
  project: string
  feature: string | null
  window_from: string
  window_to: string
  routing_distribution: RoutingDistributionItem[]
  total_calls: number
  total_cost_actual_usd: number
  // B8: null when there is no real token basis (we don't fabricate a $0 savings).
  total_cost_if_frontier_usd: number | null
  cost_savings_usd: number | null
  cost_savings_pct: number | null
  router_coverage_pct: number
  truncated: boolean
  note?: string
}

export interface TierAutoTierItem {
  tier: string // tier-high | tier-mid | tier-low | fallback
  call_count: number
  pct_calls: number
  avg_router_score: number
}

export interface TierAutoDistributionResponse {
  project: string
  feature: string | null
  window_from: string
  window_to: string
  total_tier_auto_calls: number
  quality_routed_calls: number
  fallback_calls: number
  tiers: TierAutoTierItem[]
  avg_router_score: number | null
  truncated: boolean
  note?: string
}

export interface CompressionStatsItem {
  feature: string
  call_count: number
  avg_compression_ratio: number
  tokens_saved_total: number
  avg_latency_ms: number
  cache_hit_rate: number
}

export interface CompressionStatsResponse {
  project: string
  window_from: string
  window_to: string
  compression_stats: CompressionStatsItem[]
  total_calls: number
  eligible_calls: number
  compressed_calls: number
  eligibility_pct: number
  compression_coverage_pct: number
  avg_compression_ratio_overall: number
  total_tokens_saved: number
  cache_hit_rate_overall: number
  truncated: boolean
  note?: string
}

export interface OptimizationImpactPoint {
  date: string
  routing_savings_usd: number
  compression_savings_usd: number
}

export interface OptimizationImpactResponse {
  project: string
  window_from: string
  window_to: string
  series: OptimizationImpactPoint[]
  ytd_savings_usd: number
  routing_queries_pct: number
  compression_ratio_avg: number
}

// Control Plane (port 8003)
export interface BudgetVersion {
  id: string
  project_id?: string
  scope_type: string
  scope_value: string
  limit_usd?: number
  period: string
  action: string
}

export interface BudgetCreateRequest {
  scope_type: string
  scope_value: string
  limit_usd: number
  period: string
  action?: string
}

export interface BudgetResponse {
  id: string
  project_id?: string
  scope_type: string
  scope_value: string
  limit_usd: number
  period: string
  action: string
  status: string
}

export interface RoutingTableVersion {
  id: string
  version: number
  active: boolean
  applied_at?: string
  payload: Record<string, unknown>
}

export interface RoutingTableResponse {
  id: string
  project_id?: string
  version: number
  payload: Record<string, unknown>
  active: boolean
  applied_at?: string
  status: string
}

export interface RevertRoutingTableResponse {
  id: string
  version: number
  status: string
}

export interface CacheToggleRequest {
  /** Required: the cache is enrolled per (project, feature), never globally. */
  project_id: string
  feature: string
  enabled: boolean
  similarity_threshold?: number
  ttl?: number
}

export interface CacheToggleResponse {
  status: string
  enabled: boolean
  feature: string
}

/** GET /api/control-plane/projects/{id}/feature-settings */
export interface FeatureSettings {
  project_id: string
  cache: { feature: string; enabled: boolean; similarity_threshold: number | null; ttl: number | null }[]
  compression: { feature: string; enabled: boolean; prompt_hash: string | null }[]
  model_overrides: { feature: string; override_model: string; enabled: boolean }[]
}

export interface CompressionToggleRequest {
  project_id: string
  feature: string
  enabled: boolean
}

export interface CompressionToggleResponse {
  status: string
  enabled: boolean
  feature: string
}

export interface VirtualKeyCreateRequest {
  max_budget: number
  budget_duration: string
  tags?: string[]
}

export interface VirtualKeyCreateResponse {
  virtual_key: string
  max_budget: number
  budget_duration: string
}

// Attribution / Tag Compliance
export interface TeamSpendItem {
  team: string
  cost_usd: number
  task_count: number
  pct_of_total: number
  tagged_pct: number
}

export interface AgentComplianceItem {
  agent_name: string
  task_count: number
  cost_usd: number
  tagged_pct: number
}

export interface EnvSpendItem {
  environment: string
  cost_usd: number
  task_count: number
  pct_of_total: number
}

export interface TagComplianceResponse {
  project: string
  window_from: string
  window_to: string
  total_task_count: number
  tagged_task_count: number
  untagged_task_count: number
  tagged_pct: number
  untagged_pct: number
  total_cost_usd: number
  tagged_cost_usd: number
  dark_spend_usd: number
  dark_spend_pct: number
  by_team: TeamSpendItem[]
  by_agent: AgentComplianceItem[]
  by_environment: EnvSpendItem[]
  truncated: boolean
  note?: string
}

// Tail Risk: Runaway Sessions
export interface RunawaySession {
  trace_id: string
  name: string
  cost_usd: number
  timestamp: string
  feature: string | null
  agent_name: string | null
  guardrail_breached: boolean
  iterations?: number | null
  // ae.retries: failure-driven re-attempts (agent retry loop count); null on legacy traces
  retries?: number | null
  // ae.tool_repeats: consecutive same-tool calls (repeated tool-calling loop signal)
  tool_repeats?: number | null
}

export interface RunawaySessionsResponse {
  project: string
  window_from: string
  window_to: string
  sessions: RunawaySession[]
  p95_threshold_usd: number | null
  total_above_threshold: number
  max_cost_usd?: number | null
  estimated_waste_usd?: number | null
  truncated: boolean
}

export interface RetrySessionsResponse {
  project: string
  window_from: string
  window_to: string
  sessions: RunawaySession[]
  total_retry_sessions: number
  truncated: boolean
}

// Tail Risk: Cost Histogram
export interface HistogramBucket {
  bucket_min_usd: number
  bucket_max_usd: number
  count: number
  pct_of_total: number
}

export interface CostHistogramResponse {
  project: string
  window_from: string
  window_to: string
  buckets: HistogramBucket[]
  task_count: number
  min_cost_usd: number | null
  max_cost_usd: number | null
  mean_cost_usd: number | null
}

// Tail Risk: Agent Guardrail Coverage
export interface AgentCoverageItem {
  agent_name: string
  task_count: number
  cost_usd: number
  guardrail_breach_count: number
  breach_rate_pct: number
  risk_level: 'HIGH' | 'MEDIUM' | 'LOW'
}

export interface AgentGuardrailCoverageResponse {
  project: string
  window_from: string
  window_to: string
  agents: AgentCoverageItem[]
  total_agents: number
  agents_with_breaches: number
  coverage_pct: number
  truncated: boolean
}

// Agent registry (Control Plane)
export interface AgentItem {
  id: string
  project_id: string | null
  key: string
  name: string
  system_prompt: string | null
  model: string | null
  created_at: string | null
  updated_at: string | null
}

// --- Attribution redesign (Tag Breakdown / Chargeback / Compliance) ---

export type BreakdownDimension =
  | 'team' | 'feature' | 'environment' | 'user_segment' | 'agent_name' | 'usecase'

export interface BreakdownRow {
  tag_value: string
  spend_usd: number
  pct_of_total: number
  task_count: number
  cost_per_task: number
  avg_tokens_per_task: number
  mom_pct: number | null
  badge: 'HIGH_COST_TASK' | 'HIGH_VOLUME' | null
}

export interface HeatmapData {
  rows: string[]
  cols: string[]
  spend: number[][]
  cost_per_task: (number | null)[][]
}

export interface AttributionBreakdownResponse {
  project: string
  window_from: string
  window_to: string
  total_cost_usd: number
  total_task_count: number
  dimensions: Record<BreakdownDimension, BreakdownRow[]>
  heatmap: HeatmapData
  truncated: boolean
}

// Shape of the economics "All Projects" fan-out batch endpoints. Partial success:
// `results` holds one single-project payload per project that succeeded, `errors`
// holds a message per project that failed (non-fatal — just treated as empty).
export interface BatchResponse<T> {
  window: string
  results: Record<string, T>
  errors: Record<string, string>
}

export interface ChargebackAgentRow {
  agent_name: string
  cost_usd: number
  task_count: number
  cost_per_task: number
  attribution_pct: number
}

export interface ChargebackFeatureRow {
  feature: string
  cost_usd: number
  task_count: number
  cost_per_task: number
  attribution_pct: number
  agents: ChargebackAgentRow[]
}

export interface ChargebackTeamRow {
  team: string
  cost_usd: number
  task_count: number
  cost_per_task: number
  attribution_pct: number
  status: 'ready' | 'partial' | 'blocked'
  features: ChargebackFeatureRow[]
}

export interface EnvSplitItem {
  environment: string
  cost_usd: number
  pct_of_total: number
}

export interface UnattributableRow {
  tags_present: string[]
  tags_missing: string[]
  call_count: number
  est_cost_usd: number
}

export interface ChargebackResponse {
  project: string
  window_from: string
  window_to: string
  total_spend_usd: number
  attributed_spend_usd: number
  unattributed_spend_usd: number
  attributed_pct: number
  teams_total: number
  teams_chargeback_ready: number
  ledger: ChargebackTeamRow[]
  environment_split: EnvSplitItem[]
  unattributable: UnattributableRow[]
  truncated: boolean
}

export interface AttributionTrendPoint {
  month: string
  label: string
  attributed_usd: number
  unattributed_usd: number
  attributed_pct: number
}

export interface AttributionTrendResponse {
  project: string
  months: AttributionTrendPoint[]
  truncated: boolean
}

export interface ComplianceDimensionItem {
  dimension: BreakdownDimension
  coverage_pct: number
  miss_pct: number
  delta_pp: number | null
  dollar_impact_usd: number
}

export interface ComplianceTrendPoint {
  date: string
  coverage: Record<string, number>
}

export interface ComplianceResponse {
  project: string
  window_from: string
  window_to: string
  total_task_count?: number
  dimensions: ComplianceDimensionItem[]
  trend: ComplianceTrendPoint[]
  truncated: boolean
}

export interface AgentGateItem {
  agent_name: string
  project_key?: string | null
  team: string | null
  task_count: number
  cost_usd: number
  compliant: boolean
  missing_tags: string[]
}

export interface AgentGateResponse {
  project: string
  window_from: string
  window_to: string
  agents: AgentGateItem[]
  total: number
  non_compliant: number
  truncated: boolean
}

// Compressor Service (port 8004)
export interface CompressRequest {
  text: string
  target_ratio?: number
}

export interface CompressResponse {
  compressed_text: string
  original_tokens: number
  compressed_tokens: number
  ratio_achieved: number
  fallback_used?: boolean
}

export interface CompressorHealthResponse {
  status: string
  llmlingua2_loaded: boolean
  llm_fallback_ready: boolean
  active_engine: 'llmlingua2' | 'litellm' | 'none'
}

// Token Summary
export interface TokenSummaryResponse {
  project: string
  window_from: string
  window_to: string
  total_tokens: number | null
  input_tokens: number | null
  output_tokens: number | null
  in_out_ratio: number | null
  truncated: boolean
  note?: string
}
