'use client'
import { Card, Metric, Text } from '@tremor/react'
import type { CostPerTaskResponse, CostPerOutcomeResponse, TrendResponse } from '@/lib/types'

interface Props {
  costPerTask: CostPerTaskResponse | null
  costPerOutcome: CostPerOutcomeResponse | null
  trend?: TrendResponse | null
}

function fmtUsd(v: number | null | undefined): string {
  if (v == null) return '—'
  return `$${v.toFixed(4)}`
}

function fmtTokenEfficiency(costPerTask: CostPerTaskResponse | null): string {
  const totalCost = costPerTask?.total_cost_usd ?? null
  const totalTokens: number | null = null // token_usage_current not in TrendResponse
  if (totalCost == null || totalTokens == null || totalTokens === 0) return '—'
  const rate = totalCost / totalTokens
  return `$${rate.toExponential(2)}/tok`
}

export function KpiCards({ costPerTask, costPerOutcome, trend }: Props) {
  return (
    <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
      <Card>
        <Text>Cost per Task</Text>
        <Metric>{fmtUsd(costPerTask?.cost_per_task_usd)}</Metric>
        <Text className="mt-1 text-xs text-gray-500">
          {costPerTask ? `${costPerTask.task_count.toLocaleString()} tasks` : '—'}
        </Text>
      </Card>
      <Card>
        <Text>Cost per Outcome</Text>
        <Metric>{fmtUsd(costPerOutcome?.cost_per_outcome_usd)}</Metric>
        <Text className="mt-1 text-xs text-gray-500">
          {costPerOutcome ? `${costPerOutcome.successful_task_count.toLocaleString()} successful` : '—'}
        </Text>
      </Card>
      <Card>
        <Text>Total Spend</Text>
        <Metric>{costPerTask ? `$${costPerTask.total_cost_usd.toFixed(2)}` : '—'}</Metric>
      </Card>
      <Card>
        <Text>Token Efficiency</Text>
        <Metric className="text-2xl">{fmtTokenEfficiency(costPerTask)}</Metric>
        <Text className="mt-1 text-xs text-gray-500">
          {trend?.usage_growth_pct != null
            ? `Tokens ${trend.usage_growth_pct > 0 ? '+' : ''}${trend.usage_growth_pct.toFixed(1)}% vs prev`
            : 'cost ÷ tokens in window'}
        </Text>
      </Card>
    </div>
  )
}
