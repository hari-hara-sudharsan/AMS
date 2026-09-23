'use client'
import { useState, useCallback, useEffect } from 'react'
import { Sidebar } from '@/components/layout/Sidebar'
import { PageHeader } from '@/components/layout/PageHeader'
import { Filters } from '@/components/shared/Filters'
import { KpiCards } from '@/components/metrics/KpiCards'
import { TailRiskPanel } from '@/components/metrics/TailRiskPanel'
import { TrendBadge } from '@/components/metrics/TrendBadge'
import { CostTrendChart } from '@/components/metrics/CostTrendChart'
import { FeatureBreakdown } from '@/components/metrics/FeatureBreakdown'
import { ModelDistributionPanel } from '@/components/metrics/ModelDistributionPanel'
import { BudgetBurnPanel } from '@/components/metrics/BudgetBurnPanel'
import { SavingsKpiCard } from '@/components/metrics/SavingsKpiCard'
import { OptimizationImpactChart } from '@/components/metrics/OptimizationImpactChart'
import { OptimizationMetricsCards } from '@/components/metrics/OptimizationMetricsCards'
import { SkeletonCard } from '@/components/shared/SkeletonCard'
import { ErrorCallout } from '@/components/shared/ErrorCallout'
import { InfoCallout } from '@/components/shared/InfoCallout'
import { ActionItemTable } from '@/features/action-items/components/ActionItemTable'
import { api } from '@/lib/api'
import { windowToIso, DEFAULT_TIME_WINDOW, type TimeWindow } from '@/lib/time'
import type {
  CostPerTaskResponse,
  CostPerOutcomeResponse,
  TailRiskResponse,
  TrendResponse,
  ActionItemListResponse,
  CostTrendSeriesResponse,
  CostByFeatureResponse,
  ModelDistributionResponse,
  RoutingDistributionResponse,
  CompressionStatsResponse,
  OptimizationImpactPoint,
} from '@/lib/types'

type PageTab = 'overview' | 'cost-analysis' | 'impact' | 'optimization' | 'history'

const PAGE_TABS: { id: PageTab; label: string }[] = [
  { id: 'overview', label: 'Overview' },
  { id: 'cost-analysis', label: 'Cost Analysis' },
  { id: 'impact', label: 'Optimization Impact' },
  { id: 'optimization', label: 'Optimization' },
  { id: 'history', label: 'History' },
]

export default function AdminPage() {
  const [pageTab, setPageTab] = useState<PageTab>('overview')
  const [window, setWindow] = useState<TimeWindow>(DEFAULT_TIME_WINDOW)
  const [project, setProject] = useState('')
  const [feature, setFeature] = useState('')
  const [projectOptions, setProjectOptions] = useState<string[]>([])
  const [featureOptions, setFeatureOptions] = useState<string[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [isRefreshing, setIsRefreshing] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const [costPerTask, setCostPerTask] = useState<CostPerTaskResponse | null>(null)
  const [costPerOutcome, setCostPerOutcome] = useState<CostPerOutcomeResponse | null>(null)
  const [tailRisk, setTailRisk] = useState<TailRiskResponse | null>(null)
  const [trend, setTrend] = useState<TrendResponse | null>(null)
  const [adminActionItems, setAdminActionItems] = useState<ActionItemListResponse | null>(null)
  const [trendSeries, setTrendSeries] = useState<CostTrendSeriesResponse | null>(null)
  const [featureBreakdown, setFeatureBreakdown] = useState<CostByFeatureResponse | null>(null)
  const [modelDist, setModelDist] = useState<ModelDistributionResponse | null>(null)
  const [routing, setRouting] = useState<RoutingDistributionResponse | null>(null)
  const [compression, setCompression] = useState<CompressionStatsResponse | null>(null)
  const [budgetCap, setBudgetCap] = useState<number | null>(null)

  useEffect(() => {
    fetch('/api/metrics/projects')
      .then(r => r.json())
      .then((data: { projects?: string[]; features?: string[] }) => {
        const projects = data.projects ?? []
        const features = data.features ?? []
        setProjectOptions(projects)
        setFeatureOptions(features)
        if (projects.length > 0) setProject(prev => prev || projects[0])
      })
      .catch(() => {})
  }, [])

  const fetchAll = useCallback(async () => {
    if (!project) return
    setError(null)
    const { from, to } = windowToIso(window)
    const filters = { project, feature: feature || undefined, from, to }

    try {
      const [overview, ai, ts, fb, md, routing_dist, compression_stats] = await Promise.all([
        api.metrics.overview(filters),
        api.actionItems.list(),
        api.metrics.costTrendSeries(filters),
        api.metrics.costByFeature(filters),
        api.metrics.modelDistribution(filters),
        api.metrics.routingDistribution(filters),
        api.metrics.compressionStats(filters),
      ])
      setCostPerTask(overview.cost_per_task)
      setCostPerOutcome(overview.cost_per_outcome)
      setTailRisk(overview.tail_risk)
      setTrend(overview.unit_trend)
      setAdminActionItems(ai)
      setTrendSeries(ts)
      setFeatureBreakdown(fb)
      setModelDist(md)
      setRouting(routing_dist)
      setCompression(compression_stats)

      // Fetch budget cap from GET /budgets/versions[0].limit_usd
      try {
        const budgets = await api.controlPlane.listBudgets(project)
        setBudgetCap(budgets.length > 0 && budgets[0].limit_usd != null ? budgets[0].limit_usd : null)
      } catch {
        setBudgetCap(null)
      }
    } catch {
      setError('Failed to load metrics. Check that the Economics Service is reachable.')
    } finally {
      setIsLoading(false)
      setIsRefreshing(false)
    }
  }, [window, project, feature])

  useEffect(() => {
    if (!project) return
    setIsLoading(true)
    fetchAll()
  }, [fetchAll, project])

  const handleRefresh = () => { setIsRefreshing(true); fetchAll() }

  const isEmpty = costPerTask != null && costPerTask.task_count === 0

  // Build optimization impact series from routing and compression data
  const buildOptimizationSeries = (): OptimizationImpactPoint[] => {
    if (!routing?.cost_savings_usd || !compression) return []
    // For now, use a simplified approach: assume routing and compression savings are distributed evenly across days
    const days = trendSeries?.series ?? []
    if (days.length === 0) return []
    const avgRoutingSavingsPerDay = routing.cost_savings_usd / days.length
    const avgCompressionSavingsPerDay = compression.compression_stats.reduce((sum, item) => {
      return sum + (item.tokens_saved_total * 0.003 / 1000)
    }, 0) / days.length
    return days.map(day => ({
      date: day.date,
      routing_savings_usd: avgRoutingSavingsPerDay,
      compression_savings_usd: avgCompressionSavingsPerDay,
    }))
  }

  const optimizationSeries = buildOptimizationSeries()
  const totalOptimizationSavings = (routing?.cost_savings_usd ?? 0) +
    (compression?.compression_stats.reduce((sum, item) => {
      return sum + (item.tokens_saved_total * 0.003 / 1000)
    }, 0) ?? 0)
  const optimizationSavingsPct = (costPerTask?.total_cost_usd ?? 0) > 0
    ? (totalOptimizationSavings / (costPerTask?.total_cost_usd ?? 1)) * 100
    : 0

  return (
    <div className="flex min-h-screen bg-gray-50">
      <Sidebar />
      <main className="flex-1 px-8 py-8 max-w-7xl">
        <PageHeader title="Platform Economics" isRefreshing={isRefreshing} onRefresh={handleRefresh} />

        <div className="mt-6 mb-4">
          <Filters
            window={window}
            project={project}
            feature={feature}
            projectOptions={projectOptions}
            featureOptions={featureOptions}
            onWindowChange={(w) => setWindow(w)}
            onProjectChange={(p) => setProject(p)}
            onFeatureChange={(f) => setFeature(f)}
          />
        </div>

        {error && <div className="mb-6"><ErrorCallout message={error} /></div>}

        {/* Page-level tab strip */}
        <div className="mb-6 flex gap-1 rounded-lg bg-gray-100 p-1 w-fit">
          {PAGE_TABS.map(t => (
            <button
              key={t.id}
              onClick={() => setPageTab(t.id)}
              className={`rounded-md px-4 py-1.5 text-sm font-medium transition-colors ${
                pageTab === t.id ? 'bg-white text-gray-900 shadow-sm' : 'text-gray-500 hover:text-gray-700'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        {isEmpty && !isLoading && (
          <div className="mt-8 text-center">
            <p className="text-lg font-semibold text-gray-600">No data for this window</p>
            <p className="mt-1 text-sm text-gray-500">No traces recorded for selected project and time window.</p>
          </div>
        )}

        {!isEmpty && (
          <>
            {/* ── OVERVIEW ── */}
            {pageTab === 'overview' && (
              <div className="space-y-6">
                <section>
                  {isLoading ? (
                    <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                      {[0, 1, 2, 3].map(i => <SkeletonCard key={i} height="h-28" />)}
                    </div>
                  ) : (
                    <KpiCards costPerTask={costPerTask} costPerOutcome={costPerOutcome} trend={trend} />
                  )}
                </section>

                {costPerTask?.truncated && !isLoading && (
                  <InfoCallout message="Results capped at 1,000 traces. Narrow the time window or add a feature filter for complete data." />
                )}

                {trend && !isLoading && (
                  <TrendBadge
                    classification={trend.classification}
                    costGrowthPct={trend.cost_growth_pct}
                    optimizationSavingsPct={optimizationSavingsPct}
                  />
                )}

                <section>
                  {isLoading ? <SkeletonCard height="h-56" /> : (
                    <CostTrendChart data={trendSeries?.series ?? []} />
                  )}
                </section>

                <section>
                  {isLoading ? <SkeletonCard height="h-40" /> : (
                    <TailRiskPanel data={tailRisk} />
                  )}
                </section>
              </div>
            )}

            {/* ── COST ANALYSIS ── */}
            {pageTab === 'cost-analysis' && (
              <div className="space-y-6">
                <section>
                  {isLoading ? <SkeletonCard height="h-56" /> : (
                    <FeatureBreakdown data={featureBreakdown?.features ?? []} />
                  )}
                </section>
                <section>
                  {isLoading ? <SkeletonCard height="h-64" /> : (
                    <ModelDistributionPanel data={modelDist?.models ?? []} />
                  )}
                </section>
              </div>
            )}

            {/* ── OPTIMIZATION IMPACT ── */}
            {pageTab === 'impact' && (
              <div className="space-y-6">
                <section>
                  {isLoading ? (
                    <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                      <SkeletonCard height="h-28" />
                      <SkeletonCard height="h-28" />
                      <SkeletonCard height="h-28" />
                    </div>
                  ) : (
                    <OptimizationMetricsCards routing={routing} compression={compression} />
                  )}
                </section>

                <section>
                  {isLoading ? <SkeletonCard height="h-64" /> : (
                    <OptimizationImpactChart data={optimizationSeries} />
                  )}
                </section>

                {routing && compression && !isLoading && (
                  <section className="space-y-4">
                    <div>
                      <h3 className="text-lg font-semibold text-gray-900 mb-2">Routing Details</h3>
                      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                        {routing.routing_distribution.map(item => (
                          <div key={item.routed_to} className="bg-white p-4 rounded-lg border border-gray-200">
                            <p className="text-sm text-gray-600">{item.routed_to}</p>
                            <p className="text-lg font-semibold text-gray-900">{item.pct_calls.toFixed(1)}% of calls</p>
                            <p className="text-xs text-teal-600 mt-1">Saves ${item.cost_saved_usd.toFixed(4)}</p>
                          </div>
                        ))}
                      </div>
                    </div>

                    <div>
                      <h3 className="text-lg font-semibold text-gray-900 mb-2">Compression Details</h3>
                      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                        {compression.compression_stats.map(item => (
                          <div key={item.feature} className="bg-white p-4 rounded-lg border border-gray-200">
                            <p className="text-sm text-gray-600">{item.feature || 'untagged'}</p>
                            <p className="text-lg font-semibold text-gray-900">{item.call_count} calls</p>
                            <p className="text-xs text-purple-600 mt-1">Ratio: {(item.avg_compression_ratio * 100).toFixed(0)}%</p>
                          </div>
                        ))}
                      </div>
                    </div>
                  </section>
                )}
              </div>
            )}

            {/* ── OPTIMIZATION ── */}
            {pageTab === 'optimization' && (
              <div className="space-y-6">
                <section className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  {isLoading ? (
                    <><SkeletonCard height="h-28" /><SkeletonCard height="h-28" /></>
                  ) : (
                    <>
                      <SavingsKpiCard items={adminActionItems?.items ?? []} />
                      <BudgetBurnPanel trendSeries={trendSeries} costPerTask={costPerTask} budgetCapUsd={budgetCap} />
                    </>
                  )}
                </section>
                <section>
                  <h2 className="mb-4 text-xl font-semibold text-gray-900">Action Items</h2>
                  <ActionItemTable items={adminActionItems?.items ?? []} onRefresh={handleRefresh} />
                </section>
              </div>
            )}

            {/* ── HISTORY ── */}
            {pageTab === 'history' && (
              <div className="space-y-4">
                <h2 className="text-xl font-semibold text-gray-900">Action Item Audit Log</h2>
                <ActionItemTable items={adminActionItems?.items ?? []} onRefresh={handleRefresh} />
              </div>
            )}
          </>
        )}
      </main>
    </div>
  )
}
