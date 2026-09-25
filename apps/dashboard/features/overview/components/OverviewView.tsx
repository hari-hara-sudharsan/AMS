'use client'

/**
 * The overview screen.
 *
 * Extracted from app/(demo)/overview/page.tsx (ADR-0010 Phase 4) so the route
 * file stays a thin shell. Takes no props: it reads the selected project from
 * the existing ProjectContext and fetches its own data.
 */
import TierAutoDistributionPanel from '../../../components/metrics/TierAutoDistributionPanel'
import { RegisterAgentsModal } from '../../../components/agents/RegisterAgentsModal'
import { ReviewAgentsModal } from '../../../components/agents/ReviewAgentsModal'
import { type PendingAgent, UntaggedBanner } from '../../../components/agents/UntaggedBanner'
import { ModelUsageChart, type ModelUsageResponse } from '../../../components/metrics/ModelUsageChart'
import { ProjectSelect } from '../../../components/shared/ProjectSelect'
import { SkeletonActionItem, SkeletonChart, SkeletonKpiValue } from '../../../components/shared/SkeletonCard'
import { useProject } from '../../../lib/ProjectContext'
import { api } from '../../../lib/api'
import { fmt, fmtPct, fmtUsd3, KIND_EFFORT } from '../../../lib/format'
import { agentsInGroup, deriveOverviewModel } from '../lib/deriveOverviewModel'
import { type TimeWindow, windowLabel, windowToIso } from '../../../lib/time'
import {
  type ActionItemRow,
  type AgentGuardrailCoverageResponse,
  type BudgetVersion,
  type CompressionStatsResponse,
  type CostPerTaskResponse,
  type CostTrendSeriesResponse,
  type ModelDistributionResponse,
  type RefreshStatusResponse,
  type TagComplianceResponse,
  type TailRiskResponse,
  type TierAutoDistributionResponse,
  type TokenSummaryResponse,
  type TrendResponse,
} from '../../../lib/types'
import { ArrowRight, BellOff, DollarSign, Gauge, Info, Leaf, RefreshCw, Zap } from 'lucide-react'
import { useRouter } from 'next/navigation'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Pie, PieChart } from 'recharts'
import { FRONTIER_WARN_PCT, OVERVIEW_WINDOW, SYNC_POLL_INTERVAL_MS, SYNC_POLL_MAX_MS } from '../lib/constants'
import { pooledMap } from '../lib/pooledMap'
import { Surface } from '../../../components/ui/Surface'
import { SegmentedControl, Toolbar } from '../../../components/ui/Toolbar'
import { KpiCard } from './KpiCard'
import { OpportunityRow } from './OpportunityRow'
import { isAmsPreviewMode } from '../../../lib/demo/mode'
import { usePreviewRevision, useSampleWorkspace } from '../../../lib/demo/PreviewPortfolioProvider'
import { PreviewControlCenter } from '../../../components/preview/PreviewControlCenter'
import { WorkspaceActivityFeed } from '../../../components/preview/WorkspaceActivityFeed'
import { setWorkspacePeriod } from '../../../lib/demo/store'
import type { WorkspacePeriod } from '../../../lib/demo/workspace'

export function OverviewView() {
  const router = useRouter()
  const { project, projects, projectMap, hydrated: projectHydrated, setProject } = useProject()
  const previewRevision = usePreviewRevision()
  const { ready: sampleReady, enabled: sampleEnabled } = useSampleWorkspace()

  // ── Core data state ──────────────────────────────────────
  const [cpt, setCpt] = useState<CostPerTaskResponse | null>(null)
  const [, setTrend] = useState<TrendResponse | null>(null)
  const [tagComp, setTagComp] = useState<TagComplianceResponse | null>(null)
  const [guardrail, setGuardrail] = useState<AgentGuardrailCoverageResponse | null>(null)
  const [openActions, setOpenActions] = useState<ActionItemRow[]>([])
  const [modelDist, setModelDist] = useState<ModelDistributionResponse | null>(null)
  const [, setTrendSeries] = useState<CostTrendSeriesResponse['series']>([])
  const [modelUsage, setModelUsage] = useState<ModelUsageResponse | null>(null)
  const [modelUsageLoading, setModelUsageLoading] = useState(true)
  const [tierAutoDistribution, setTierAutoDistribution] = useState<TierAutoDistributionResponse | null>(null)
  const [, setTokenSum] = useState<TokenSummaryResponse | null>(null)
  const [, setTailRiskData] = useState<TailRiskResponse | null>(null)
  const [, setCompStats] = useState<CompressionStatsResponse | null>(null)
  const [budgets, setBudgets] = useState<BudgetVersion[] | null>(null)

  // ── UI / filter state ─────────────────────────────────────
  // Time-period selector (mirrors the Attribution page). Drives the entire
  // overview: all KPI cards, Top Teams, and the read-model bundle refetch.
  const [timeWindow, setTimeWindow] = useState<TimeWindow>(OVERVIEW_WINDOW)
  // Stable window bounds for the tier-auto panel: windowToIso uses `new Date()`,
  // so calling it inline in JSX mints new from/to strings on EVERY parent
  // re-render and refires the panel's load effect (observed: 3x fetch storms).
  // Memo on timeWindow so the strings only change when the user changes window.
  const tierAutoWindow = useMemo(() => windowToIso(timeWindow), [timeWindow])
  const [isLoading, setIsLoading] = useState(true)
  const [isSyncing, setIsSyncing] = useState(false)
  // Cancels the sync polling loop on unmount so it stops issuing refresh-status
  // requests (up to 5 min otherwise) and never sets state on an unmounted tree.
  const syncCancelledRef = useRef(false)
  useEffect(() => () => { syncCancelledRef.current = true }, [])
  const [refreshTick, setRefreshTick] = useState(0)

  // ── Lazy MoM state ────────────────────────────────────────
  const [isMomLoading, setIsMomLoading] = useState(false)

  // ── Agent registration modal ──────────────────────────────
  const [registerModalOpen, setRegisterModalOpen] = useState(false)
  const [registerPrefill, setRegisterPrefill] = useState<PendingAgent[]>([])
  const [reviewModalOpen, setReviewModalOpen] = useState(false)
  const [reviewPrefill, setReviewPrefill] = useState<PendingAgent[]>([])
  const [reviewPendingPrefill, setReviewPendingPrefill] = useState<PendingAgent[]>([])
  const [momTeam, setMomTeam] = useState<Record<string, number>>({})
  const [momAgent, setMomAgent] = useState<Record<string, number>>({})
  const momFetchedRef = useRef(false)

  // ── Load project list once ────────────────────────────────
  // Model Usage chart — cost/usage by model over time, sourced from Langfuse
  // (cached economics endpoint). Refetches on project / time-window change.
  // ── Main data fetch ───────────────────────────────────────
  useEffect(() => {
    // Break the waterfall: fetch the 'all' aggregate immediately on mount, in
    // parallel with the project-picker list (no longer gated on it). Selecting a
    // project re-runs this via the `project` dep; the picker list arriving must
    // NOT re-trigger a fetch.
    const controller = new AbortController()

    async function doFetch() {
      setIsLoading(true)
      setModelUsageLoading(true)
      // Reset MoM on new fetch
      momFetchedRef.current = false
      setMomTeam({})
      setMomAgent({})

      const { from, to } = windowToIso(timeWindow)

      try {
        try {
          // overview-v2 is the fast Postgres read-model bundle. It does NOT
          // include action items (those live in a separate service), so fetch
          // them in parallel to drive "Est. Annual Waste" and the opportunities list.
          const overview = await api.metrics.overviewV2({
            project: project || undefined,
            from,
            to,
            window: timeWindow,
          }, { signal: controller.signal })
          if (controller.signal.aborted) return
          setCpt(overview.cost_per_task)
          setTrend(overview.unit_trend)
          setTagComp(overview.tag_compliance)
          setGuardrail(overview.guardrail_coverage)
          const snapshotActions = overview.action_items?.items ?? []
          setOpenActions(snapshotActions)
          // Older snapshots and a temporarily unavailable cross-service
          // projection must never make real opportunities disappear. Keep this
          // out of the overview await path so the slow full payload cannot
          // delay the KPIs; it only replaces an empty snapshot result.
          if (snapshotActions.length === 0) {
            api.actionItems.list(project || undefined, 'open')
              .then(result => {
                if (!controller.signal.aborted && result.items.length > 0) {
                  setOpenActions(result.items)
                }
              })
              .catch(() => {})
          }
          setModelDist(overview.model_distribution)
          setModelUsage(overview.model_usage_series ?? null)
          setModelUsageLoading(false)
          setTierAutoDistribution(overview.tier_auto_distribution ?? null)
          setTrendSeries(overview.trend_series?.series ?? [])
          setTokenSum(overview.token_summary)
          setTailRiskData(overview.tail_risk)
          setCompStats(overview.compression_stats)
          setBudgets(overview.budgets ?? null)
          return
        } catch (error) {
          if (controller.signal.aborted || (error instanceof DOMException && error.name === 'AbortError')) return
          // Overview-v2 is the single canonical source for this page. Do not
          // fan out to per-project metric endpoints after a timeout; that turns
          // one slow request into dozens of slower requests.
          setCpt(null)
          setModelDist(null)
          setTagComp(null)
          setGuardrail(null)
          setTrendSeries([])
          setTokenSum(null)
          setTailRiskData(null)
          setCompStats(null)
          setBudgets(null)
          setModelUsage(null)
          setModelUsageLoading(false)
          setTierAutoDistribution(null)
          return
        }

        // A newer doFetch (project/window/refreshTick change) may have started
        // and already rendered fresh data while this call was in the
        // overview-v2 catch above. Bail before the fan-out fallback so a slow
        // stale response can never overwrite a faster newer one.
        if (controller.signal.aborted) return

        if (project) {
          // Single project — 11 parallel calls
          const resolvedProjectId = projectMap[project] ?? project
          const filters = { project, from, to }

          const results = await Promise.allSettled([
            api.metrics.costPerTask(filters),           // 0
            api.metrics.unitTrend(filters),              // 1
            api.metrics.tagCompliance(filters),          // 2
            api.metrics.agentGuardrailCoverage(filters), // 3
            api.actionItems.list(project, 'open'),       // 4
            api.metrics.modelDistribution(filters),      // 5
            api.metrics.costTrendSeries(filters),        // 6
            api.metrics.tokenSummary(filters),           // 7
            api.metrics.tailRisk(filters),               // 8
            api.metrics.compressionStats(filters),       // 9
            api.controlPlane.listBudgets(resolvedProjectId), // 10
          ])

          if (controller.signal.aborted) return

          const get = <T,>(i: number): T | null =>
            results[i].status === 'fulfilled' ? (results[i] as PromiseFulfilledResult<T>).value : null

          setCpt(get<CostPerTaskResponse>(0))
          setTrend(get<TrendResponse>(1))
          setTagComp(get<TagComplianceResponse>(2))
          setGuardrail(get<AgentGuardrailCoverageResponse>(3))
          setOpenActions((get<{ items: ActionItemRow[] }>(4))?.items ?? [])
          setModelDist(get<ModelDistributionResponse>(5))
          setTrendSeries((get<CostTrendSeriesResponse>(6))?.series ?? [])
          setTokenSum(get<TokenSummaryResponse>(7))
          setTailRiskData(get<TailRiskResponse>(8))
          setCompStats(get<CompressionStatsResponse>(9))
          setBudgets(get<BudgetVersion[]>(10))
        } else {
          // Wait for the project inventory before constructing the fallback
          // fan-out. An empty list would otherwise call cached-batch with a
          // missing `projects` query value and leave the page with zero data.
          if (projects.length === 0) return
          // All Projects — try a single batched cache read first (one round-trip
          // instead of N projects × 9 endpoints). Any project whose endpoints are
          // not all warm in the batch falls back to per-project fetches, which
          // also warm the cache for next time.
          // NOTE: unit-trend is cached server-side under the key "trend".
          const CACHE_EPS = [
            'cost-per-task', 'cost-trend-series', 'model-distribution', 'tag-compliance',
            'agent-guardrail-coverage', 'token-summary', 'tail-risk', 'compression-stats', 'trend',
          ]
          let batchResults: Record<string, unknown> = {}
          try {
            const br = await fetch(
              `/api/metrics/cached-batch?projects=${encodeURIComponent(projects.join(','))}` +
              `&endpoints=${encodeURIComponent(CACHE_EPS.join(','))}` +
              `&from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}`,
            )
            if (br.ok) batchResults = ((await br.json())?.results ?? {}) as Record<string, unknown>
          } catch { /* fall back to per-project fetches below */ }

          const perProject = await pooledMap(
            projects,
            async p => {
              // Reconstruct from the batch when every endpoint for this project is warm.
              const hit = (e: string) => batchResults[`${p}|${e}`]
              if (CACHE_EPS.every(e => hit(e) != null)) {
                return {
                  cptR: hit('cost-per-task') as CostPerTaskResponse,
                  seriesR: hit('cost-trend-series') as CostTrendSeriesResponse,
                  mdistR: hit('model-distribution') as ModelDistributionResponse,
                  tagR: hit('tag-compliance') as TagComplianceResponse,
                  guardrailR: hit('agent-guardrail-coverage') as AgentGuardrailCoverageResponse,
                  tokenR: hit('token-summary') as TokenSummaryResponse,
                  tailR: hit('tail-risk') as TailRiskResponse,
                  compR: hit('compression-stats') as CompressionStatsResponse,
                  trendR: hit('trend') as TrendResponse,
                }
              }
              const f = { project: p, from, to }
              try {
                const [cptR, seriesR, mdistR, tagR, guardrailR, tokenR, tailR, compR, trendR] = await Promise.all([
                  api.metrics.costPerTask(f),
                  api.metrics.costTrendSeries(f),
                  api.metrics.modelDistribution(f),
                  api.metrics.tagCompliance(f),
                  api.metrics.agentGuardrailCoverage(f),
                  api.metrics.tokenSummary(f),
                  api.metrics.tailRisk(f),
                  api.metrics.compressionStats(f),
                  api.metrics.unitTrend(f),
                ])
                return { cptR, seriesR, mdistR, tagR, guardrailR, tokenR, tailR, compR, trendR }
              } catch { return null }
            },
            6,
          )
          if (controller.signal.aborted) return

          const valid = perProject.filter(Boolean) as NonNullable<typeof perProject[0]>[]

          // Aggregate cost totals
          const totalCost = valid.reduce((s, r) => s + (r.cptR.total_cost_usd ?? 0), 0)
          const totalTasks = valid.reduce((s, r) => s + (r.cptR.task_count ?? 0), 0)
          setCpt({
            project: 'all', feature: '', window_from: from, window_to: to,
            total_cost_usd: totalCost, task_count: totalTasks,
            cost_per_task_usd: totalTasks > 0 ? totalCost / totalTasks : null,
            truncated: false,
          })

          // Merge trend series by date
          const dateMap = new Map<string, { cost_usd: number; task_count: number; token_count: number }>()
          valid.forEach(r =>
            (r.seriesR.series ?? []).forEach(d => {
              const e = dateMap.get(d.date) ?? { cost_usd: 0, task_count: 0, token_count: 0 }
              dateMap.set(d.date, {
                cost_usd: e.cost_usd + d.cost_usd,
                task_count: e.task_count + d.task_count,
                token_count: e.token_count + (d.token_count ?? 0),
              })
            })
          )
          setTrendSeries(
            Array.from(dateMap.entries())
              .sort(([a], [b]) => a.localeCompare(b))
              .map(([date, v]) => ({ date, ...v }))
          )

          // Merge model distribution
          const modelMap = new Map<string, { cost_usd: number; call_count: number }>()
          valid.forEach(r =>
            (r.mdistR.models ?? []).forEach(m => {
              const e = modelMap.get(m.model) ?? { cost_usd: 0, call_count: 0 }
              modelMap.set(m.model, { cost_usd: e.cost_usd + m.cost_usd, call_count: e.call_count + m.call_count })
            })
          )
          const totalCalls = Array.from(modelMap.values()).reduce((s, v) => s + v.call_count, 0)
          setModelDist({
            project: 'all', window_from: from, window_to: to,
            models: Array.from(modelMap.entries()).map(([model, v]) => ({
              model, cost_usd: v.cost_usd, call_count: v.call_count,
              pct_calls: totalCalls > 0 ? (v.call_count / totalCalls) * 100 : 0,
            })),
          })

          // Aggregate tagCompliance
          const firstTagOpt: TagComplianceResponse | undefined = valid.find(r => r.tagR)?.tagR
          if (firstTagOpt) {
            const firstTag: TagComplianceResponse = firstTagOpt!
            const teamMap = new Map<string, { cost_usd: number; task_count: number; pct_of_total: number; tagged_pct: number }>()
            const agentMap = new Map<string, { cost_usd: number; task_count: number; tagged_pct: number }>()
            const envMap = new Map<string, { cost_usd: number; task_count: number; pct_of_total: number }>()
            let aggDarkSpendUsd = 0
            let aggTotalCostUsd = 0
            valid.forEach(r => {
              if (!r.tagR) return
              aggDarkSpendUsd += r.tagR.dark_spend_usd
              aggTotalCostUsd += r.tagR.total_cost_usd
              r.tagR.by_team.forEach(t => {
                const e = teamMap.get(t.team) ?? { cost_usd: 0, task_count: 0, pct_of_total: 0, tagged_pct: t.tagged_pct }
                teamMap.set(t.team, { ...e, cost_usd: e.cost_usd + t.cost_usd, task_count: e.task_count + t.task_count })
              })
              r.tagR.by_agent.forEach(a => {
                const e = agentMap.get(a.agent_name) ?? { cost_usd: 0, task_count: 0, tagged_pct: a.tagged_pct }
                agentMap.set(a.agent_name, { ...e, cost_usd: e.cost_usd + a.cost_usd, task_count: e.task_count + a.task_count })
              })
              r.tagR.by_environment?.forEach(e => {
                const ex = envMap.get(e.environment) ?? { cost_usd: 0, task_count: 0, pct_of_total: 0 }
                envMap.set(e.environment, { ...ex, cost_usd: ex.cost_usd + e.cost_usd, task_count: ex.task_count + e.task_count })
              })
            })
            const aggTaggedCostUsd = aggTotalCostUsd - aggDarkSpendUsd
            setTagComp({
              project: 'all',
              window_from: firstTag.window_from ?? from,
              window_to: firstTag.window_to ?? to,
              total_task_count: firstTag.total_task_count ?? 0,
              tagged_task_count: firstTag.tagged_task_count ?? 0,
              untagged_task_count: firstTag.untagged_task_count ?? 0,
              tagged_pct: firstTag.tagged_pct ?? 0,
              untagged_pct: firstTag.untagged_pct ?? 0,
              total_cost_usd: aggTotalCostUsd,
              tagged_cost_usd: aggTaggedCostUsd,
              dark_spend_usd: aggDarkSpendUsd,
              dark_spend_pct: aggTotalCostUsd > 0 ? (aggDarkSpendUsd / aggTotalCostUsd) * 100 : 0,
              by_team: Array.from(teamMap.entries()).map(([team, v]) => ({ team, ...v })),
              by_agent: Array.from(agentMap.entries()).map(([agent_name, v]) => ({ agent_name, ...v })),
              by_environment: Array.from(envMap.entries()).map(([environment, v]) => ({ environment, ...v })),
              truncated: firstTag.truncated ?? false,
            })
          }

          // Aggregate guardrail coverage
          const firstGuardrailOpt: AgentGuardrailCoverageResponse | undefined = valid.find(r => r.guardrailR)?.guardrailR
          if (firstGuardrailOpt) {
            const firstGuardrail: AgentGuardrailCoverageResponse = firstGuardrailOpt!
            const agentMap = new Map<string, typeof firstGuardrail.agents[0]>()
            valid.forEach(r => {
              r.guardrailR?.agents.forEach(a => {
                const existing = agentMap.get(a.agent_name)
                if (!existing || a.cost_usd > existing.cost_usd) agentMap.set(a.agent_name, a)
              })
            })
            const agents = Array.from(agentMap.values())
            setGuardrail({
              project: 'all',
              window_from: firstGuardrail.window_from ?? from,
              window_to: firstGuardrail.window_to ?? to,
              agents,
              total_agents: firstGuardrail.total_agents ?? agents.length,
              agents_with_breaches: firstGuardrail.agents_with_breaches ?? 0,
              coverage_pct: firstGuardrail.coverage_pct ?? 0,
              truncated: firstGuardrail.truncated ?? false,
            })
          }

          // Aggregate token summary
          const totalTokens = valid.reduce((s, r) => s + (r.tokenR?.total_tokens ?? 0), 0)
          const totalInput = valid.reduce((s, r) => s + (r.tokenR?.input_tokens ?? 0), 0)
          const totalOutput = valid.reduce((s, r) => s + (r.tokenR?.output_tokens ?? 0), 0)
          setTokenSum({
            project: 'all', window_from: from, window_to: to,
            total_tokens: totalTokens,
            input_tokens: totalInput,
            output_tokens: totalOutput,
            in_out_ratio: totalOutput > 0 ? totalInput / totalOutput : null,
            truncated: false,
          })

          // Tail risk — use worst-case
          const worstTail = valid.reduce<TailRiskResponse | null>((worst, r) => {
            if (!r.tailR) return worst
            if (!worst || (r.tailR.tail_ratio ?? 0) > (worst.tail_ratio ?? 0)) return r.tailR
            return worst
          }, null)
          setTailRiskData(worstTail)

          // Compression stats — aggregate
          const firstCompOpt: CompressionStatsResponse | undefined = valid.find(r => r.compR)?.compR
          if (firstCompOpt) {
            const firstComp: CompressionStatsResponse = firstCompOpt!
            const totalCompCalls = valid.reduce((s, r) => s + (r.compR?.total_calls ?? 0), 0)
            const totalHitCalls = valid.reduce((s, r) => s + (r.compR?.compressed_calls ?? 0), 0)
            setCompStats({
              project: 'all',
              window_from: firstComp.window_from ?? from,
              window_to: firstComp.window_to ?? to,
              compression_stats: firstComp.compression_stats ?? [],
              total_calls: firstComp.total_calls ?? 0,
              eligible_calls: firstComp.eligible_calls ?? 0,
              compressed_calls: firstComp.compressed_calls ?? 0,
              eligibility_pct: firstComp.eligibility_pct ?? 0,
              compression_coverage_pct: firstComp.compression_coverage_pct ?? 0,
              avg_compression_ratio_overall: firstComp.avg_compression_ratio_overall ?? 0,
              total_tokens_saved: firstComp.total_tokens_saved ?? 0,
              cache_hit_rate_overall: totalCompCalls > 0 ? (totalHitCalls / totalCompCalls) * 100 : 0,
              truncated: firstComp.truncated ?? false,
            })
          }

          // trend — aggregate
          const firstTrend = valid.find(r => r.trendR)?.trendR ?? null
          setTrend(firstTrend)

          // Action items — fetch without project filter. Guarded: a transient
          // AIE failure (e.g. DB slot exhaustion) must NOT zero the waste KPI —
          // keep the last known list instead (matches the single-project path).
          const actions = await api.actionItems.list(undefined, 'open').catch(() => null)
          if (actions) setOpenActions(actions!.items ?? [])

          setBudgets(null)
        }
      } catch { /* ignore */ } finally {
        if (controller.signal.aborted) return
        setIsLoading(false)
      }
    }

    // `hydrated` was added after the shared project context existed. Treat an
    // absent value as hydrated so older providers (and embedded consumers) do
    // not suppress the initial overview request forever.
    if (projectHydrated === false) return
    if (!sampleReady) return
    doFetch()
    return () => controller.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project, timeWindow, refreshTick, projectHydrated, previewRevision, sampleReady])

  useEffect(() => {
    if (!isAmsPreviewMode()) return
    setWorkspacePeriod(timeWindow as WorkspacePeriod)
  }, [timeWindow])

  // ── Lazy MoM fetch (fires once main load is done) ─────────
  useEffect(() => {
    if (isLoading || !tagComp || momFetchedRef.current) return
    momFetchedRef.current = true
    setIsMomLoading(false)
  }, [isLoading, tagComp, timeWindow, project])

  // ── Manual Sync: pull new spend logs into Postgres, rebuild snapshots, refetch ──
  // Economics now answers POST /metrics/sync with 202 {status:'started'} and runs
  // the refresh cycle in the background (409 {status:'already_running'} if one is
  // already in flight). We poll GET /metrics/refresh-status until the cycle lands,
  // then refetch. The old synchronous 200 summary is still handled (deploy skew).
  async function pollUntilSynced(baselineRunAt: string | null): Promise<void> {
    const deadline = Date.now() + SYNC_POLL_MAX_MS
    while (Date.now() < deadline) {
      if (syncCancelledRef.current) return
      await new Promise(res => setTimeout(res, SYNC_POLL_INTERVAL_MS))
      if (syncCancelledRef.current) return
      let status: RefreshStatusResponse
      try {
        status = await api.metrics.refreshStatus()
      } catch {
        continue // transient status error — keep polling until the deadline
      }
      // Prefer the explicit running flag when the backend reports it; otherwise
      // treat a newly-advanced last_run_at as "this cycle finished".
      if (status.is_running === false && status.last_run_at != null) return
      if (status.last_run_at != null && status.last_run_at !== baselineRunAt) return
      if (status.is_running === true) continue
    }
  }

  async function handleSync() {
    if (isSyncing) return
    setIsSyncing(true)

    if (sampleEnabled || isAmsPreviewMode()) {
      try {
        await api.metrics.sync()
        await pollUntilSynced(null)
      } finally {
        if (!syncCancelledRef.current) {
          setRefreshTick((t) => t + 1)
          setIsSyncing(false)
        }
      }
      return
    }

    // Baseline the last completed run so we can detect when a fresh cycle lands.
    let baselineRunAt: string | null = null
    try {
      baselineRunAt = (await api.metrics.refreshStatus()).last_run_at
    } catch {
      /* status endpoint unavailable — fall back to last_run_at presence */
    }

    try {
      const result = await api.metrics.sync()
      if (result?.status === 'started') {
        // 202: background cycle kicked off — poll to completion.
        await pollUntilSynced(baselineRunAt)
      }
      // Legacy synchronous 200 (no status field): the cycle already ran inline.
    } catch (err) {
      // 409 already_running: a cycle is in flight — poll it to completion too.
      if ((err as { status?: number })?.status === 409) {
        await pollUntilSynced(baselineRunAt)
      }
      /* other failures surface via unchanged data + the Sync button re-enabling */
    } finally {
      if (!syncCancelledRef.current) {
        setRefreshTick(t => t + 1) // re-run the overview fetch with fresh snapshots
        setIsSyncing(false)
      }
    }
  }

  // ── Derived values ────────────────────────────────────────
  // All of it lives in a pure function so it can be unit-tested without
  // rendering this screen (ADR-0010 Phase 4). Keep it that way: put new derived
  // values in deriveOverviewModel, not here.
  const {
    totalSpend, taskCount, costPerTask, annualWaste, observedWaste,
    flaggedAgents, maxRunawayCost, teamRows, topAgents,
    criticalCount, opportunityGroups, tierBreakdown, frontierPct,
    frontierState, showRunawayBanner,
  } = deriveOverviewModel({
    cpt, openActions, guardrail, budgets, tagComp, momTeam, modelDist, isLoading,
  })

  // ── Render ────────────────────────────────────────────────
  return (
    <div className="space-y-8">
      <p className="text-body-md text-graphite-500 max-w-2xl leading-relaxed -mt-2">
        {isAmsPreviewMode()
          ? 'A calm view of spend, agent activity, and where optimization can help — using one consistent illustrative enterprise portfolio.'
          : 'A calm view of spend, agent activity, and where optimization can help — grounded in your live economics data.'}
      </p>

      {isAmsPreviewMode() && <PreviewControlCenter />}
      {isAmsPreviewMode() && <WorkspaceActivityFeed compact />}

      <Toolbar>
        <ProjectSelect value={project} onChange={setProject} projects={projects} className="flex-shrink-0" />
        <SegmentedControl
          value={timeWindow}
          options={['24h', '7d', '30d', '90d'] as const}
          onChange={setTimeWindow}
        />
        <button
          type="button"
          onClick={handleSync}
          disabled={isSyncing || isLoading}
          title="Pull new data from the gateway into Postgres and rebuild the dashboard"
          className="ml-auto flex items-center h-9 gap-1.5 px-3.5 rounded-xl text-xs font-medium border border-graphite-200 text-graphite-700 hover:bg-canvas-50 disabled:opacity-50 disabled:cursor-not-allowed transition-colors duration-200 bg-white flex-shrink-0 ams-focus-ring"
        >
          <RefreshCw size={14} className={isSyncing ? 'animate-spin' : ''} aria-hidden />
          {isSyncing ? 'Syncing' : 'Sync'}
        </button>
      </Toolbar>

      {/* ── B. Alert Banners ───────────────────────────────── */}
      <div className="grid grid-cols-1 gap-3">
          {showRunawayBanner && (
            <button
              onClick={() => router.push('/optimize')}
              className="flex items-center gap-2 px-4 py-3 rounded-xl bg-red-50 border border-red-200 text-red-800 text-xs font-medium text-left hover:bg-red-100 transition-colors duration-150 focus:outline-none focus-visible:ring-2 focus-visible:ring-red-300/70"
            >
              <BellOff size={13} className="text-red-500 flex-shrink-0" />
              <span>
                <strong>{flaggedAgents} agents without hard cost caps</strong> — runaway risk · max session{' '}
                {fmt(maxRunawayCost)} today
              </span>
              <ArrowRight size={12} className="ml-auto flex-shrink-0 text-red-400" />
            </button>
          )}
          <UntaggedBanner
            onRegister={pending => {
              const reviewItems = pending.filter(item => item.status === 'active')
              const unresolvedItems = pending.filter(item => item.status !== 'active')
              if (reviewItems.length > 0) {
                setReviewPrefill(reviewItems)
                setReviewPendingPrefill(unresolvedItems)
                setReviewModalOpen(true)
              } else {
                setRegisterPrefill(unresolvedItems)
                setRegisterModalOpen(true)
              }
            }}
          />
      </div>

      <ReviewAgentsModal
        open={reviewModalOpen}
        onClose={() => setReviewModalOpen(false)}
        items={reviewPrefill}
        pendingRegistrationItems={reviewPendingPrefill}
        onRegisterPending={pending => {
          setReviewModalOpen(false)
          setRegisterPrefill(pending)
          setRegisterModalOpen(true)
        }}
      />

      <RegisterAgentsModal
        open={registerModalOpen}
        onClose={() => setRegisterModalOpen(false)}
        prefill={registerPrefill}
      />

      {/* ── C. KPI Row (4 tinted, deep-linkable cards) ─────── */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">

        {/* Card 1: Total Spend */}
        <KpiCard
          icon={DollarSign}
          label={`Total spend · ${windowLabel(timeWindow)}`}
          onClick={() => router.push('/attribution')}
        >
          {isLoading ? (
            <SkeletonKpiValue wide />
          ) : (
            <>
              <div className="text-metric text-graphite-950 tabular-nums tracking-tight">{fmtUsd3(totalSpend)}</div>
              <p className="text-caption text-graphite-500 mt-1.5 tabular-nums">{taskCount > 0 ? taskCount.toLocaleString() : '—'} tasks</p>
            </>
          )}
        </KpiCard>

        {/* Card 2: Cost / Task */}
        <KpiCard
          icon={Zap}
          label="Cost per task"
          onClick={() => router.push('/tail-risk')}
        >
          {isLoading ? (
            <SkeletonKpiValue />
          ) : (
            <>
              <div className="text-metric text-graphite-950 tabular-nums tracking-tight">
                {costPerTask != null ? fmt(costPerTask) : '—'}
              </div>
              <p className="text-caption text-graphite-500 mt-1.5 tabular-nums">
                {taskCount > 0 ? taskCount.toLocaleString() : '—'} tasks
              </p>
            </>
          )}
        </KpiCard>

        {/* Card 3: Annual Savings Potential — framed positively (opportunity, not waste) */}
        <KpiCard
          icon={Leaf}
          label="Annual savings potential"
          onClick={() => router.push('/optimize')}
        >
          {isLoading ? (
            <SkeletonKpiValue />
          ) : (
            <>
              <div className="text-metric text-success-700 tabular-nums tracking-tight">
                {fmtUsd3(annualWaste)}
                <span className="text-sm text-success-600/90 font-normal">/yr</span>
              </div>
              <p className="text-caption text-graphite-500 mt-1.5">
                {fmtUsd3(observedWaste)} actually observed to date · rest projected
              </p>
            </>
          )}
        </KpiCard>

        {/* Card 4: Frontier Share — blue card like Figma; threshold state lives in the value color */}
        <KpiCard
          icon={Gauge}
          label="Frontier share"
          onClick={() => router.push('/optimize?lever=model_downgrade')}
        >
          {isLoading ? (
            <SkeletonKpiValue />
          ) : (
            <>
              <div
                className={`text-metric flex items-baseline gap-1 tabular-nums tracking-tight ${
                  frontierState === 'over'
                    ? 'text-danger-600'
                    : frontierState === 'approaching'
                      ? 'text-warning-600'
                      : 'text-success-700'
                }`}
              >
                {frontierPct.toFixed(1)}%
                <span className="text-sm font-semibold">
                  {frontierState === 'healthy' ? '▼' : '▲'}
                </span>
              </div>
              {frontierState !== 'healthy' && (
                <p
                  className={`text-xs mt-1 font-medium ${
                    frontierState === 'over' ? 'text-red-500' : 'text-amber-600'
                  }`}
                >
                  {frontierState === 'over' ? '⚠ above' : 'approaching'} {FRONTIER_WARN_PCT}% threshold
                </p>
              )}
              <p className="text-caption text-graphite-500 mt-1.5">
                of model spend · {FRONTIER_WARN_PCT}% threshold
              </p>
            </>
          )}
        </KpiCard>
      </div>

      {/* ── E. Team Leaderboard — bare strip on the page bg (Figma: no card) ── */}
      <div className="flex items-center gap-2.5 px-1 overflow-x-auto [scrollbar-width:none] [-ms-overflow-style:none] [&::-webkit-scrollbar]:hidden">
        <span className="text-caption font-medium text-graphite-500 flex-shrink-0">
          Top teams
        </span>
        {teamRows.slice(0, 8).map(t => {
          return (
            <div
              key={t.team}
              title={`${t.team} — ${fmtUsd3(t.cost_usd)}`}
              className="flex items-center gap-2 px-3 py-1.5 rounded-xl bg-canvas-100/90 text-caption whitespace-nowrap flex-shrink-0 hover:bg-canvas-200/80 transition-colors duration-200"
            >
              <span className="font-semibold text-graphite-800 max-w-[160px] truncate">{t.team}</span>
              <span className="text-graphite-500 tabular-nums">{fmtUsd3(t.cost_usd)}</span>
            </div>
          )
        })}
        {teamRows.length === 0 && !isLoading && (
          <span className="text-caption text-graphite-500">
            No team data — add ae.team tags to traces
          </span>
        )}
        {isLoading && (
          <span className="text-caption text-graphite-400 animate-pulse">Loading teams…</span>
        )}
      </div>
      {/* Spend context */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 items-stretch">
        <div className="min-w-0 flex flex-col">
          {/* Model Usage (cost/usage by model over time, Langfuse-sourced) */}
          <ModelUsageChart data={modelUsage} isLoading={modelUsageLoading} />
        </div>
        <Surface padding="sm" className="min-w-0 h-full">
            <h2 className="text-title-sm text-graphite-950 mb-0.5">Top agents by spend</h2>
            <p className="text-caption text-graphite-500 mb-4">Which applications drive cost</p>
            {isLoading ? (
              <SkeletonChart />
            ) : topAgents.length === 0 ? (
              <p className="text-caption text-graphite-500 text-center py-6">
                No agent data — add ae.agent_name tags
              </p>
            ) : (
              <div className="space-y-3">
                {topAgents.map(a => {
                  const barWidth =
                    (topAgents[0]?.cost_usd ?? 0) > 0
                      ? (a.cost_usd / topAgents[0].cost_usd) * 100
                      : 0
                  const mom = momAgent[a.agent_name]
                  return (
                    <div key={a.agent_name}>
                      <div className="flex items-center justify-between mb-1">
                        <span className="text-body-sm font-semibold text-graphite-800 truncate flex-1 min-w-0 pr-2" title={a.agent_name}>
                          {a.agent_name}
                        </span>
                        <span className="text-body-sm font-semibold text-graphite-900 tabular-nums flex-shrink-0 text-right">
                          {fmt(a.cost_usd)}
                        </span>
                      </div>
                      <div className="h-1.5 bg-canvas-200 rounded-full overflow-hidden">
                        <div
                          className="h-full bg-accent-500 rounded-full transition-[width] duration-300"
                          style={{ width: `${barWidth}%` }}
                        />
                      </div>
                      {(isMomLoading || mom != null) && (
                        <div className="flex items-center gap-2 text-[10px] text-graphite-500 mt-0.5">
                          {isMomLoading ? (
                            <span>…</span>
                          ) : mom != null ? (
                            <span
                              className={`tabular-nums ${
                                mom >= 0
                                  ? 'text-red-500 font-semibold'
                                  : 'text-emerald-500 font-semibold'
                              }`}
                            >
                              {fmtPct(mom)} MoM
                            </span>
                          ) : null}
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>
            )}
        </Surface>
      </div>

      {/* Routing context */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 items-stretch">
        <Surface padding="sm" className="min-w-0">
            <h2 className="text-title-sm text-graphite-950 mb-0.5">Model tier mix</h2>
            <p className="text-caption text-graphite-500 mb-4">Frontier &gt;{FRONTIER_WARN_PCT}% = highest-leverage lever</p>
            {isLoading ? (
              <SkeletonChart />
            ) : (
              <>
                <div className="flex items-center gap-5">
                  {/* Fixed square wrapper so the ring can never clip or overlap the legend */}
                  <div className="w-[120px] h-[120px] flex-shrink-0">
                    <PieChart width={120} height={120} margin={{ top: 0, right: 0, bottom: 0, left: 0 }}>
                      <Pie
                        data={[
                          { name: 'Frontier', value: tierBreakdown.frontierPct, fill: '#f97316' },
                          { name: 'Mid-Tier', value: tierBreakdown.midPct, fill: '#3b82f6' },
                          { name: 'Open-Source', value: tierBreakdown.ossPct, fill: '#22c55e' },
                        ].filter(d => d.value > 0)}
                        cx="50%"
                        cy="50%"
                        outerRadius={54}
                        innerRadius={36}
                        paddingAngle={1}
                        dataKey="value"
                        stroke="#fff"
                        strokeWidth={1}
                        isAnimationActive={false}
                      />
                    </PieChart>
                  </div>
                  <div className="flex-1 min-w-0 space-y-2">
                    {[
                      {
                        label: 'Frontier',
                        pct: tierBreakdown.frontierPct,
                        color: '#f97316',
                        sub: Object.entries(tierBreakdown.frontierByProvider)
                          .sort((a, b) => b[1] - a[1])
                          .slice(0, 3)
                          .map(([p, v]) => `${p} ${v.toFixed(0)}%`)
                          .join(' · '),
                      },
                      { label: 'Mid-Tier', pct: tierBreakdown.midPct, color: '#3b82f6', sub: '' },
                      { label: 'Open-Source', pct: tierBreakdown.ossPct, color: '#22c55e', sub: '' },
                    ].map(({ label, pct, color, sub }) => (
                      <div key={label}>
                        <div className="flex items-center gap-1.5 text-xs">
                          <span
                            className="w-2 h-2 rounded-sm flex-shrink-0"
                            style={{ background: color }}
                          />
                          <span className="text-graphite-600 flex-1 truncate">{label}</span>
                          <span className="font-semibold text-graphite-950 tabular-nums text-right">{fmtPct(pct)}</span>
                        </div>
                        {sub && <p className="text-[10px] text-graphite-500 ml-3.5 truncate">{sub}</p>}
                        <div className="h-1 bg-canvas-200 rounded-full mt-1 ml-3.5 overflow-hidden">
                          <div
                            className="h-full rounded-full transition-[width] duration-300"
                            style={{ width: `${Math.min(100, Math.max(0, pct))}%`, background: color }}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
                {frontierState !== 'healthy' && (
                  <p
                    className={`flex items-center gap-1.5 text-[10px] font-semibold mt-3 ${
                      frontierState === 'over' ? 'text-red-600' : 'text-amber-600'
                    }`}
                  >
                    <span
                      className={`w-1.5 h-1.5 rounded-full flex-shrink-0 ${
                        frontierState === 'over' ? 'bg-red-500' : 'bg-amber-500'
                      }`}
                    />
                    Frontier {fmtPct(frontierPct)} —{' '}
                    {frontierState === 'over' ? 'above' : 'approaching'} {FRONTIER_WARN_PCT}% threshold
                  </p>
                )}
              </>
            )}
        </Surface>
        <TierAutoDistributionPanel
        project={project}
        projects={projects}
        from={tierAutoWindow.from}
        to={tierAutoWindow.to}
        snapshotData={tierAutoDistribution}
        snapshotLoading={isLoading}
      />
      </div>
      {/* Optimization Opportunities */}
      <Surface className="w-full min-w-0 flex flex-col" padding="md">
          <div className="flex items-center gap-2 mb-1">
            <h2 className="text-title-sm text-graphite-950">Optimization opportunities</h2>
            {criticalCount > 0 && (
              <span className="bg-danger-600 text-white text-[10px] font-semibold px-2 py-0.5 rounded-md">
                {criticalCount} critical
              </span>
            )}
            <span className="ml-auto inline-flex items-center gap-1 text-caption text-graphite-500 flex-shrink-0"><Info size={12} /> Effort scale</span>
          </div>
          <p className="text-caption text-graphite-500 mb-5 truncate">
            {fmtUsd3(annualWaste)}/yr recoverable · sorted by savings per week of effort · click to see agents
          </p>

          {isLoading ? (
            <div className="space-y-2">
              {Array.from({ length: 6 }).map((_, i) => <SkeletonActionItem key={i} />)}
            </div>
          ) : opportunityGroups.length === 0 ? (
            <p className="flex-1 flex items-center justify-center text-body-md text-graphite-500 py-10">
              No open optimization opportunities
            </p>
          ) : (
            <div className="space-y-2">
              {opportunityGroups.map(group => (
                <OpportunityRow
                  key={group.kind}
                  kind={group.kind}
                  effort={KIND_EFFORT[group.kind] ?? 'medium'}
                  annual={group.totalYr}
                  agentCount={agentsInGroup(group.items)}
                  onClick={() => router.push(`/optimize?lever=${group.kind}`)}
                />
              ))}
            </div>
          )}

          <button
            type="button"
            onClick={() => router.push('/optimize')}
            className="mt-auto pt-5 self-start text-body-sm text-accent-600 font-semibold hover:text-accent-700 flex items-center gap-1 transition-colors duration-200 ams-focus-ring rounded-lg"
          >
            Open Optimize Hub <ArrowRight size={11} />
          </button>
        </Surface>

      
    </div>
  )
}
