"""Pydantic v2 response models for the four AEP economics metrics.

All endpoints share the same base query parameters:
  project, feature, window_from (ISO), window_to (ISO)

Field naming follows snake_case throughout. Optional[float] = null when
data is absent — never 0.0 as a substitute for "no data".
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel


class AgentROIItem(BaseModel):
    agent_name: str
    feature: str = "untagged"
    project: str
    window_from: str
    window_to: str
    window_days: float
    monthly_run_rate_spend_usd: float
    total_tasks: int
    successful_tasks: int
    judged_tasks: int
    unjudged_tasks: int
    observed_llm_spend_usd: float
    pct_of_total_spend: float = 0.0
    cost_per_task_usd: Optional[float] = None
    cost_per_outcome_usd: Optional[float] = None
    outcome_unit: Optional[str] = None
    outcome_count_label: Optional[str] = None
    spend_per_successful_task_usd: Optional[float] = None
    human_minutes_per_task: Optional[float] = None
    human_hours_saved: Optional[float] = None
    speed_improvement_pct: Optional[float] = None
    market_hourly_rate: Optional[float] = None
    market_currency: Optional[str] = None
    human_role: Optional[str] = None
    geography: Optional[str] = None
    human_value_avoided_usd: Optional[float] = None
    net_value_usd: Optional[float] = None
    roi_pct: Optional[float] = None
    duration_p50_ms: Optional[float] = None
    duration_p95_ms: Optional[float] = None
    optimization_savings_usd: float = 0.0
    optimization_pct: float = 0.0
    confidence: Optional[float] = None
    status: str
    evidence_summary: Optional[str] = None
    calculation_timestamp: Optional[str] = None


class AgentROIResponse(BaseModel):
    project: str
    window_from: str
    window_to: str
    monthly_normalization_days: float = 30.0
    calculated_at: Optional[str] = None
    status: str = "ready"
    agents: list[AgentROIItem]


class CostPerTaskResponse(BaseModel):
    """AN-01: cost_per_task = sum(trace.total_cost) / count(distinct traces)."""

    project: str
    feature: str
    window_from: str  # ISO 8601 string
    window_to: str
    cost_per_task_usd: Optional[float]  # null when no traces in window
    total_cost_usd: float
    task_count: int
    truncated: bool  # True if 1000-trace cap was hit
    note: Optional[str] = None


class CostPerSessionResponse(BaseModel):
    """Cost per SESSION — a session groups all tasks of one multi-agent network run.

    The SDK emits a shared session_id across sub-agent tasks (ae.task(session_id=...);
    ADK auto-defaults to the invocation_id). Legacy rows carry session_id == task_id,
    so single-agent traffic degrades to one-task sessions. Postgres read-model only —
    null + note when the read model is unavailable.
    """

    project: str
    feature: str
    window_from: str  # ISO 8601 string
    window_to: str
    cost_per_session_usd: Optional[float]  # null when no sessions in window
    total_cost_usd: float
    session_count: int
    task_count: int  # distinct tasks across all sessions in the window
    avg_tasks_per_session: Optional[float]  # null when session_count is 0
    truncated: bool = False  # read model has no row cap
    note: Optional[str] = None


class CostPerOutcomeResponse(BaseModel):
    """AN-02: cost_per_outcome for traces with outcome score >= threshold.

    cost_per_outcome: null when no outcome scores exist in the window (D-09).
    """

    project: str
    feature: str
    window_from: str
    window_to: str
    cost_per_outcome_usd: Optional[float]  # null = no outcome scores (D-09)
    outcome_threshold: float  # e.g. 0.7 (D-08 default)
    successful_task_count: int  # traces with score >= threshold
    total_cost_usd_successful: float  # sum of cost for successful tasks
    truncated: bool
    note: Optional[str] = None  # explains null when absent


class TailRiskResponse(BaseModel):
    """AN-03: P50/P95/P99/max per-task cost and iteration percentiles.

    tail_alert: True when tail_ratio > tail_ratio_threshold OR guardrail_alert.
    guardrail_alert: True when any trace in window has a guardrail_breach score.
    p99_iterations: 99th percentile iteration count per trace.
    """

    project: str
    feature: str
    window_from: str
    window_to: str
    p50_cost_usd: Optional[float]
    p95_cost_usd: Optional[float]
    p99_cost_usd: Optional[float]
    max_cost_usd: Optional[float]
    tail_ratio: Optional[float]  # p99 / p50; null when p50 is 0 or null
    p99_iterations: Optional[int]  # 99th pct iteration count (from trace latency proxy)
    p99_retries: Optional[int] = None  # 99th pct ae.retries (failure-driven re-attempts)
    tail_alert: bool  # True if tail_ratio > threshold OR guardrail_alert
    guardrail_alert: bool  # True if any guardrail_breach score in window
    tail_ratio_threshold: float  # threshold used (D-10 default 10.0)
    task_count: int
    guardrail_breach_count: int = 0  # traces in project with guardrail_breach score
    truncated: bool
    note: Optional[str] = None


class TrendResponse(BaseModel):
    """AN-04: unit-economics trend — HEALTHY or DECAY.

    HEALTHY: cost-per-outcome falling (or stable) while usage grows.
    DECAY: cost growth outpacing usage growth.
    Compares current window vs previous equal-length comparison window.
    """

    project: str
    feature: str
    window_from: str
    window_to: str
    classification: Literal["HEALTHY", "DECAY", "INSUFFICIENT_DATA"]
    cost_per_task_current: Optional[float]
    cost_per_task_previous: Optional[float]
    cost_growth_pct: Optional[float]  # (current - previous) / previous * 100
    token_usage_current: Optional[int]  # total tokens in current window
    token_usage_previous: Optional[int]
    usage_growth_pct: Optional[float]
    truncated: bool
    note: Optional[str] = None


class MetricsOverviewResponse(BaseModel):
    """Single response for the high-traffic dashboard KPI panel."""

    cost_per_task: CostPerTaskResponse
    cost_per_outcome: CostPerOutcomeResponse
    tail_risk: TailRiskResponse
    unit_trend: TrendResponse


# --- Phase 07 additions ---


class TrendSeriesPoint(BaseModel):
    """Single daily bucket for cost trend series."""

    date: str  # YYYY-MM-DD
    cost_usd: float
    task_count: int
    token_count: int


class CostTrendSeriesResponse(BaseModel):
    """GET /metrics/cost-trend-series — daily cost + task count buckets."""

    project: str
    window_from: str
    window_to: str
    series: list[TrendSeriesPoint]


class ModelDistributionItem(BaseModel):
    """Single model row in model distribution."""

    model: str
    call_count: int
    cost_usd: float
    pct_calls: float


class ModelDistributionResponse(BaseModel):
    """GET /metrics/model-distribution — per-model call and cost breakdown."""

    project: str
    window_from: str
    window_to: str
    models: list[ModelDistributionItem]


class FeatureBreakdownItem(BaseModel):
    """Single feature row in cost-by-feature breakdown."""

    feature: str
    cost_usd: float
    task_count: int
    pct_of_total: float


class CostByFeatureResponse(BaseModel):
    """GET /metrics/cost-by-feature — per-feature cost breakdown."""

    project: str
    window_from: str
    window_to: str
    features: list[FeatureBreakdownItem]


# --- Phase 08: Routing Metrics (Wave 1) ---


class RoutingDistributionItem(BaseModel):
    """Single routing decision row in routing distribution."""

    routed_to: str  # tier name (frontier, mid, oss)
    call_count: int
    cost_saved_usd: float  # estimated: (cost_frontier - cost_routed) per call
    confidence_avg: float  # average router confidence (0.0-1.0)
    pct_calls: float  # percentage of total calls routed to this tier


class RoutingDistributionResponse(BaseModel):
    """GET /metrics/routing-distribution — routing decisions and estimated cost savings.

    Wave 1: Routing metrics endpoint for dashboard Impact tab.
    Shows actual routing decisions made by RouteLLM router and projected cost savings.
    """

    project: str
    feature: Optional[str]  # None if aggregated across all features
    window_from: str  # ISO 8601 string
    window_to: str
    routing_distribution: list[RoutingDistributionItem]
    total_calls: int
    total_cost_actual_usd: float  # actual cost (after routing)
    # B8: None when there is no real token basis to compute a counterfactual —
    # we return null rather than a fabricated $0 that looks like "no opportunity".
    total_cost_if_frontier_usd: Optional[float]  # counterfactual: if all calls to tier-frontier
    cost_savings_usd: Optional[float]  # counterfactual savings (frontier_cost - actual_cost)
    cost_savings_pct: Optional[float]  # (cost_savings / frontier_cost) * 100
    router_coverage_pct: float  # pct of calls with a real ae.routed_model decision
    truncated: bool  # True if 1000-trace cap was hit
    note: Optional[str] = None


class TierAutoTierItem(BaseModel):
    """Per-tier row in tier-auto distribution."""

    tier: str  # tier-high | tier-mid | tier-low | fallback
    call_count: int
    pct_calls: float  # percentage of total tier-auto calls
    avg_router_score: float  # 0.0 for fallback (no classifier decision)


class TierAutoDistributionResponse(BaseModel):
    """GET /metrics/tier-auto-distribution — where tier-auto traffic landed.

    Counts ONLY requests that arrived at the gateway with model="tier-auto"
    (identified by the ae_route_origin="tier-auto" metadata stamp written by
    gateway hook 5 before classification). Quality-routed calls carry
    ae_routed_model (tier-high/mid/low); calls without it (classifier
    fail-open or explicit route_mode=load|pinned opt-out) are bucketed by the
    ae.model trace tag when it names a concrete tier, else "fallback".
    """

    project: str
    feature: Optional[str]  # None if aggregated across all features
    window_from: str  # ISO 8601 string
    window_to: str
    total_tier_auto_calls: int
    quality_routed_calls: int  # calls with a real ae_routed_model decision
    fallback_calls: int  # fail-open / opt-out (load-balanced by LiteLLM)
    tiers: list[TierAutoTierItem]
    avg_router_score: Optional[float]  # across quality-routed calls; None if none
    truncated: bool  # True if 1000-trace cap was hit
    note: Optional[str] = None





class CompressionStatsItem(BaseModel):
    """Single compression statistics row."""

    feature: str
    call_count: int  # calls with user-prompt compression applied
    avg_compression_ratio: float  # user-prompt: compressed / original (0.0-1.0)
    tokens_saved_total: int  # user-prompt: sum of (original - compressed) tokens
    avg_latency_ms: float  # compression latency percentile
    cache_hit_rate: float  # user-prompt cache hits / total * 100
    avg_sys_compression_ratio: float = 0.0  # system-prompt: compressed / original
    sys_tokens_saved_total: int = 0  # system-prompt: tokens saved (first compression only)
    sys_cache_hit_rate: float = 0.0  # system-prompt cache hit rate (expected ~100% after first call)


class CompressionStatsResponse(BaseModel):
    """GET /metrics/compression-stats — compression coverage and effectiveness.

    Wave 2: Compression metrics endpoint for dashboard Impact tab.
    Shows compression eligibility, actual compression applied, and cache hit rates.

    System prompt compression: compressed once per unique content, cached permanently.
    User prompt compression: per-call when tokens > threshold (2000 by default).
    """

    project: str
    window_from: str  # ISO 8601 string
    window_to: str
    compression_stats: list[CompressionStatsItem]
    total_calls: int  # total calls in window
    eligible_calls: int  # calls eligible for user-prompt compression
    compressed_calls: int  # calls where user-prompt compression was applied
    eligibility_pct: float  # eligible_calls / total_calls * 100
    compression_coverage_pct: float  # compressed_calls / eligible_calls * 100
    avg_compression_ratio_overall: float  # user-prompt weighted average across features
    total_tokens_saved: int  # user-prompt total token savings
    cache_hit_rate_overall: float  # user-prompt cache hit rate * 100
    avg_sys_compression_ratio: float = 0.0  # system-prompt weighted average
    sys_tokens_saved_total: int = 0  # system-prompt token savings (counted once on initial compress)
    sys_cache_hit_rate_overall: float = 0.0  # system-prompt cache hit rate (expected ~100%)
    truncated: bool  # True if 1000-trace cap was hit
    note: Optional[str] = None


# --- Attribution / Tag Compliance ---


class TeamSpendItem(BaseModel):
    """Cost and compliance breakdown for a single ae.team value."""

    team: str
    cost_usd: float
    task_count: int
    pct_of_total: float
    tagged_pct: float  # % of this team's traces that have ae.feature tag


class AgentComplianceItem(BaseModel):
    """Tag compliance stats per ae.agent_name value."""

    agent_name: str
    task_count: int
    cost_usd: float
    tagged_pct: float  # % of this agent's traces with ae.feature tag


class EnvSpendItem(BaseModel):
    """Cost breakdown per ae.environment value."""

    environment: str
    cost_usd: float
    task_count: int
    pct_of_total: float


class TagComplianceResponse(BaseModel):
    """GET /metrics/tag-compliance — tag audit, dark spend, and attribution breakdowns.

    Computes compliance from ae.feature presence on traces.
    tagged = trace has ae.feature tag (any value).
    dark_spend = cost from traces missing ae.feature tag.
    """

    project: str
    window_from: str
    window_to: str
    total_task_count: int
    tagged_task_count: int
    untagged_task_count: int
    tagged_pct: float   # tagged_task_count / total * 100
    untagged_pct: float
    total_cost_usd: float
    tagged_cost_usd: float
    dark_spend_usd: float   # cost from untagged traces
    dark_spend_pct: float   # dark_spend / total_cost * 100
    by_team: list[TeamSpendItem]
    by_agent: list[AgentComplianceItem]
    by_environment: list[EnvSpendItem]
    truncated: bool
    note: Optional[str] = None


# --- Tail Risk: Runaway Sessions ---


class RunawaySession(BaseModel):
    """Single runaway session (trace cost > P95 threshold)."""

    trace_id: str
    name: str
    cost_usd: float
    timestamp: str  # ISO 8601
    feature: Optional[str]
    agent_name: Optional[str]
    guardrail_breached: bool
    iterations: Optional[int] = None
    # ae.retries: failure→re-attempt transitions (agent retry loop count).
    # None for traces from SDKs that predate the ae.retries tag.
    retries: Optional[int] = None
    # ae.tool_repeats: consecutive same-tool invocations (repeated tool-calling
    # loop signal). None when absent (no repeats or pre-tag SDK).
    tool_repeats: Optional[int] = None


class RunawaySessionsResponse(BaseModel):
    """GET /metrics/runaway-sessions — traces above P95 cost threshold."""

    project: str
    window_from: str
    window_to: str
    sessions: list[RunawaySession]
    p95_threshold_usd: Optional[float]
    total_above_threshold: int
    max_cost_usd: Optional[float] = None
    estimated_waste_usd: Optional[float] = None
    truncated: bool


class RetrySessionsResponse(BaseModel):
    """GET /metrics/retry-sessions — traces in an agent retry loop
    (ae.retries > 0; legacy fallback ae.iterations > 1)."""

    project: str
    window_from: str
    window_to: str
    sessions: list[RunawaySession]
    total_retry_sessions: int
    truncated: bool


# --- Tail Risk: Cost Histogram ---


class HistogramBucket(BaseModel):
    """Single bucket in cost distribution histogram."""

    bucket_min_usd: float
    bucket_max_usd: float
    count: int
    pct_of_total: float


class CostHistogramResponse(BaseModel):
    """GET /metrics/cost-histogram — session cost distribution buckets."""

    project: str
    window_from: str
    window_to: str
    buckets: list[HistogramBucket]
    task_count: int
    min_cost_usd: Optional[float]
    max_cost_usd: Optional[float]
    mean_cost_usd: Optional[float]


# --- Tail Risk: Agent Guardrail Coverage ---


class AgentCoverageItem(BaseModel):
    """Per-agent guardrail coverage and breach stats."""

    agent_name: str
    task_count: int
    cost_usd: float
    guardrail_breach_count: int
    breach_rate_pct: float
    risk_level: str  # HIGH / MEDIUM / LOW


class AgentGuardrailCoverageResponse(BaseModel):
    """GET /metrics/agent-guardrail-coverage — per-agent breach rates."""

    project: str
    window_from: str
    window_to: str
    agents: list[AgentCoverageItem]
    total_agents: int
    agents_with_breaches: int
    coverage_pct: float  # pct of agents with 0 breaches
    truncated: bool


# --- Dashboard Redesign: Task 1 ---


class TokenSummaryResponse(BaseModel):
    """GET /metrics/token-summary — total input/output tokens and in/out ratio."""

    project: str
    window_from: str
    window_to: str
    total_tokens: Optional[int]   # None when no observations
    input_tokens: Optional[int]
    output_tokens: Optional[int]
    in_out_ratio: Optional[float]  # output / input; None when input is 0
    truncated: bool
    note: Optional[str] = None


# ---------------------------------------------------------------------------
# Attribution redesign: Tag Breakdown / Chargeback / Compliance
# ---------------------------------------------------------------------------


class BreakdownRow(BaseModel):
    """One tag value within a break-down dimension (Tag Breakdown tab)."""

    tag_value: str
    spend_usd: float
    pct_of_total: float
    task_count: int
    cost_per_task: float
    avg_tokens_per_task: float
    mom_pct: Optional[float] = None     # month-over-month spend change; null if no prior data
    badge: Optional[str] = None         # "HIGH_COST_TASK" | "HIGH_VOLUME" | None


class HeatmapData(BaseModel):
    """Cross-dimension heatmap (default Team × Usecase)."""

    rows: list[str]
    cols: list[str]
    spend: list[list[float]]                   # rows × cols
    cost_per_task: list[list[Optional[float]]]  # rows × cols (null when no tasks)


class AttributionBreakdownResponse(BaseModel):
    """GET /metrics/attribution-breakdown — Tag Breakdown tab.

    Computes every break-down dimension (team/feature/environment/usecase/
    agent_name/user_segment) plus a Team×Usecase heatmap from a single trace
    fetch. mom_pct derived from an equal-length previous window.
    """

    project: str
    window_from: str
    window_to: str
    total_cost_usd: float
    total_task_count: int
    dimensions: dict[str, list[BreakdownRow]]
    heatmap: HeatmapData
    truncated: bool


class ChargebackAgentRow(BaseModel):
    agent_name: str
    cost_usd: float
    task_count: int
    cost_per_task: float
    attribution_pct: float


class ChargebackFeatureRow(BaseModel):
    feature: str
    cost_usd: float
    task_count: int
    cost_per_task: float
    attribution_pct: float
    agents: list[ChargebackAgentRow]


class ChargebackTeamRow(BaseModel):
    team: str
    cost_usd: float
    task_count: int
    cost_per_task: float
    attribution_pct: float          # % of this team's traces with the full attribution tag set
    status: str                     # "ready" | "partial" | "blocked"
    features: list[ChargebackFeatureRow]
    # revenue_usd / margin intentionally omitted in v1 (no revenue source). Future work.


class EnvSplitItem(BaseModel):
    environment: str
    cost_usd: float
    pct_of_total: float


class UnattributableRow(BaseModel):
    tags_present: list[str]
    tags_missing: list[str]
    call_count: int
    est_cost_usd: float


class ChargebackResponse(BaseModel):
    """GET /metrics/chargeback — Chargeback Dashboard tab (spend side).

    Budget / Used% / Variance are merged from the control plane in the Next.js
    route layer (Langfuse owns spend only). No Margin column in v1.
    """

    project: str
    window_from: str
    window_to: str
    total_spend_usd: float
    attributed_spend_usd: float
    unattributed_spend_usd: float
    attributed_pct: float
    teams_total: int
    teams_chargeback_ready: int
    ledger: list[ChargebackTeamRow]
    environment_split: list[EnvSplitItem]
    unattributable: list[UnattributableRow]
    truncated: bool


class AttributionTrendPoint(BaseModel):
    month: str            # e.g. "2026-01"
    label: str            # e.g. "Jan"
    attributed_usd: float
    unattributed_usd: float
    attributed_pct: float


class AttributionTrendResponse(BaseModel):
    """GET /metrics/attribution-trend — attributed vs unattributed by month."""

    project: str
    months: list[AttributionTrendPoint]
    truncated: bool


class ComplianceDimensionItem(BaseModel):
    dimension: str          # team / feature / environment / user_segment / agent_name / usecase
    coverage_pct: float
    miss_pct: float
    delta_pp: Optional[float] = None    # change vs previous equal window, percentage points
    dollar_impact_usd: float            # cost of traces missing this tag


class ComplianceTrendPoint(BaseModel):
    date: str                       # YYYY-MM-DD (bucket end)
    coverage: dict[str, float]      # dimension -> coverage pct


class ComplianceResponse(BaseModel):
    """GET /metrics/compliance — Tag Compliance tab."""

    project: str
    window_from: str
    window_to: str
    total_task_count: int = 0   # enables task-weighted merge across projects
    dimensions: list[ComplianceDimensionItem]
    trend: list[ComplianceTrendPoint]
    truncated: bool


class AgentGateItem(BaseModel):
    agent_name: str
    project_key: Optional[str] = None
    team: Optional[str] = None
    task_count: int
    cost_usd: float
    compliant: bool
    missing_tags: list[str]


class AgentGateResponse(BaseModel):
    """GET /metrics/agent-gate — newly-seen agents and their tag compliance."""

    project: str
    window_from: str
    window_to: str
    agents: list[AgentGateItem]
    total: int
    non_compliant: int
    truncated: bool
