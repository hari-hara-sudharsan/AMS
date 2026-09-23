'use client'
import { Card, Text, Metric } from '@tremor/react'
import type { CostTrendSeriesResponse, CostPerTaskResponse } from '@/lib/types'

interface Props {
  trendSeries: CostTrendSeriesResponse | null
  costPerTask: CostPerTaskResponse | null
  budgetCapUsd: number | null  // from GET /budgets/versions[0].limit_usd
}

function fmtUsd(v: number) {
  if (v >= 1000) return `$${(v / 1000).toFixed(1)}K`
  return `$${v.toFixed(2)}`
}

function daysBetween(from: string, to: string): number {
  const msPerDay = 86400000
  return Math.max(1, (new Date(to).getTime() - new Date(from).getTime()) / msPerDay)
}

export function BudgetBurnPanel({ trendSeries, costPerTask, budgetCapUsd }: Props) {
  const totalCost = costPerTask?.total_cost_usd ?? null
  const windowFrom = trendSeries?.window_from ?? costPerTask?.window_from ?? null
  const windowTo = trendSeries?.window_to ?? costPerTask?.window_to ?? null

  const windowDays = windowFrom && windowTo ? daysBetween(windowFrom, windowTo) : 7
  const dailyBurn = totalCost != null ? totalCost / windowDays : null
  const projected30d = dailyBurn != null ? dailyBurn * 30 : null

  return (
    <Card>
      <Text className="mb-4 font-semibold">Budget Burn Rate</Text>
      <div className="grid grid-cols-4 gap-4">
        <div>
          <Text className="text-xs text-gray-500">Window Spend</Text>
          <Metric className="text-lg">{totalCost != null ? fmtUsd(totalCost) : '—'}</Metric>
          <Text className="text-xs text-gray-400">{windowDays}d window</Text>
        </div>
        <div>
          <Text className="text-xs text-gray-500">Daily Burn</Text>
          <Metric className="text-lg">{dailyBurn != null ? fmtUsd(dailyBurn) : '—'}</Metric>
          <Text className="text-xs text-gray-400">avg per day</Text>
        </div>
        <div>
          <Text className="text-xs text-gray-500">30-Day Projection</Text>
          <Metric className="text-lg">{projected30d != null ? fmtUsd(projected30d) : '—'}</Metric>
          <Text className="text-xs text-gray-400">at current rate</Text>
        </div>
        <div>
          <Text className="text-xs text-gray-500">Budget Cap</Text>
          <Metric className="text-lg">{budgetCapUsd != null ? fmtUsd(budgetCapUsd) : '—'}</Metric>
          <Text className="text-xs text-gray-400">monthly limit</Text>
        </div>
      </div>
    </Card>
  )
}
