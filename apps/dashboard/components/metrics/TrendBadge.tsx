'use client'
import { Badge } from '@tremor/react'
import type { TrendClassification } from '@/lib/types'

interface Props {
  classification: TrendClassification | undefined
  costGrowthPct: number | null | undefined
  optimizationSavingsPct?: number | null
}

export function TrendBadge({ classification, costGrowthPct, optimizationSavingsPct }: Props) {
  if (!classification || classification === 'INSUFFICIENT_DATA') {
    return <Badge color="gray">Insufficient Data</Badge>
  }

  const isHealthy = classification === 'HEALTHY'
  return (
    <div className="flex flex-col gap-1">
      <Badge color={isHealthy ? 'emerald' : 'orange'}>
        {isHealthy ? '↑ Healthy' : '↓ Decay'}
      </Badge>
      <span className="text-xs text-gray-500">
        {isHealthy
          ? 'Healthy — cost-per-outcome is falling as usage grows.'
          : 'Decay — cost growth is outpacing usage growth. Review action items.'}
      </span>
      {costGrowthPct != null && (
        <span className="text-xs text-gray-400">Cost growth: {costGrowthPct.toFixed(1)}%</span>
      )}
      {optimizationSavingsPct != null && optimizationSavingsPct > 0 && (
        <span className="text-xs text-teal-600 font-medium">
          Including {optimizationSavingsPct.toFixed(1)}% savings from routing/compression
        </span>
      )}
    </div>
  )
}
