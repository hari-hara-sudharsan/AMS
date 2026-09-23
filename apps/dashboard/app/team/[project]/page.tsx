'use client'
import React, { useState, useCallback, useEffect, use } from 'react'
import { Badge } from '@tremor/react'
import { Sidebar } from '@/components/layout/Sidebar'
import { PageHeader } from '@/components/layout/PageHeader'
import { Filters } from '@/components/shared/Filters'
import { KpiCards } from '@/components/metrics/KpiCards'
import { TailRiskPanel } from '@/components/metrics/TailRiskPanel'
import { TrendBadge } from '@/components/metrics/TrendBadge'
import { SkeletonCard } from '@/components/shared/SkeletonCard'
import { ErrorCallout } from '@/components/shared/ErrorCallout'
import { ActionItemTable } from '@/features/action-items/components/ActionItemTable'
import { api } from '@/lib/api'
import { windowToIso, DEFAULT_TIME_WINDOW, type TimeWindow } from '@/lib/time'
import type {
  CostPerTaskResponse,
  CostPerOutcomeResponse,
  TailRiskResponse,
  TrendResponse,
  ActionItemListResponse,
} from '@/lib/types'

interface PageProps {
  params: Promise<{ project: string }>
}

export default function TeamPage({ params }: PageProps) {
  // React.use() unwraps Promise in client components (Next.js 15)
  const { project: projectSlug } = use(params)

  const [window, setWindow] = useState<TimeWindow>(DEFAULT_TIME_WINDOW)
  const [feature, setFeature] = useState('')
  const [isLoading, setIsLoading] = useState(true)
  const [isRefreshing, setIsRefreshing] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const [costPerTask, setCostPerTask] = useState<CostPerTaskResponse | null>(null)
  const [costPerOutcome, setCostPerOutcome] = useState<CostPerOutcomeResponse | null>(null)
  const [tailRisk, setTailRisk] = useState<TailRiskResponse | null>(null)
  const [trend, setTrend] = useState<TrendResponse | null>(null)
  const [actionItems, setActionItems] = useState<ActionItemListResponse | null>(null)

  const fetchAll = useCallback(async () => {
    setError(null)
    const { from, to } = windowToIso(window)
    const filters = {
      project: projectSlug,
      feature: feature || undefined,
      from,
      to,
    }

    try {
      const [overview, ai] = await Promise.all([
        api.metrics.overview(filters),
        api.actionItems.list(projectSlug),
      ])
      setCostPerTask(overview.cost_per_task)
      setCostPerOutcome(overview.cost_per_outcome)
      setTailRisk(overview.tail_risk)
      setTrend(overview.unit_trend)
      setActionItems(ai)
    } catch {
      setError('Failed to load metrics. Check that the Economics Service is reachable, then refresh.')
    } finally {
      setIsLoading(false)
      setIsRefreshing(false)
    }
  }, [window, feature, projectSlug])

  useEffect(() => {
    setIsLoading(true)
    fetchAll()
  }, [fetchAll])

  const handleRefresh = () => {
    setIsRefreshing(true)
    fetchAll()
  }

  const openItemCount = actionItems?.items.filter((i) => i.status === 'open').length ?? 0
  const isEmpty = costPerTask != null && costPerTask.task_count === 0

  return (
    <div className="flex min-h-screen bg-gray-50">
      <Sidebar />
      <main className="flex-1 px-8 py-8 max-w-7xl">
        <div className="flex items-start justify-between">
          <div className="flex items-center gap-3">
            <h1 className="text-[28px] font-semibold leading-tight text-gray-900">
              {projectSlug} Economics
            </h1>
            {openItemCount > 0 && (
              <Badge color="orange">
                {openItemCount} open {openItemCount === 1 ? 'item' : 'items'}
              </Badge>
            )}
          </div>
          <PageHeader
            title=""
            isRefreshing={isRefreshing}
            onRefresh={handleRefresh}
          />
        </div>

        <div className="mt-6 mb-4">
          {/* Team view: project is fixed — only time window and feature are user-selectable */}
          <Filters
            window={window}
            project={projectSlug}
            feature={feature}
            onWindowChange={(w) => setWindow(w)}
            onProjectChange={() => { /* project is fixed to URL slug in team view */ }}
            onFeatureChange={(f) => setFeature(f)}
          />
        </div>

        {error && (
          <div className="mb-6">
            <ErrorCallout message={error} />
          </div>
        )}

        {isEmpty && !isLoading && (
          <div className="mt-8 text-center">
            <p className="text-lg font-semibold text-gray-600">No data for this window</p>
            <p className="mt-1 text-sm text-gray-500">
              No traces were recorded for the selected project and time window. Adjust the filters or check that agents are instrumented.
            </p>
          </div>
        )}

        {!isEmpty && (
          <>
            <section className="mt-6">
              {isLoading ? (
                <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                  {[0, 1, 2, 3].map(i => <SkeletonCard key={i} height="h-28" />)}
                </div>
              ) : (
                <KpiCards costPerTask={costPerTask} costPerOutcome={costPerOutcome} trend={trend} />
              )}
            </section>

            {trend && !isLoading && (
              <section className="mt-6">
                <TrendBadge
                  classification={trend.classification}
                  costGrowthPct={trend.cost_growth_pct}
                />
              </section>
            )}

            <section className="mt-8">
              {isLoading ? (
                <SkeletonCard height="h-40" />
              ) : (
                <TailRiskPanel data={tailRisk} />
              )}
            </section>

            <div className="mt-10 border-t border-gray-200" />

            {/* Action Items Section */}
            <section className="mt-8">
              <h2 className="text-xl font-semibold text-gray-900 mb-4">Action Items</h2>
              <ActionItemTable
                items={actionItems?.items ?? []}
                onRefresh={handleRefresh}
              />
            </section>
          </>
        )}
      </main>
    </div>
  )
}
