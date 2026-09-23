'use client'
import { Card, Metric, Text } from '@tremor/react'
import type { RoutingDistributionResponse, CompressionStatsResponse } from '@/lib/types'

interface Props {
  routing: RoutingDistributionResponse | null
  compression: CompressionStatsResponse | null
}

function fmtSavings(v: number): string {
  if (v >= 1000) return `$${(v / 1000).toFixed(1)}K`
  return `$${v.toLocaleString(undefined, { maximumFractionDigits: 0 })}`
}

export function OptimizationMetricsCards({ routing, compression }: Props) {
  const ytdSavings = (routing?.cost_savings_usd ?? 0) +
    (compression?.compression_stats.reduce((sum, item) => {
      return sum + (item.tokens_saved_total * 0.003 / 1000) // rough estimate: $0.003 per 1K tokens
    }, 0) ?? 0)

  const routingQueriesPct = routing?.cost_savings_pct ?? 0
  const compressionRatioAvg = compression?.avg_compression_ratio_overall ?? 1.0

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
      <Card>
        <Text>YTD Savings (Routing + Compression)</Text>
        <Metric className="text-emerald-600">{fmtSavings(ytdSavings)}</Metric>
        <Text className="mt-1 text-xs text-gray-500">
          estimated annual cost reduction
        </Text>
      </Card>

      <Card>
        <Text>Queries Routed to Weaker Model</Text>
        <Metric className="text-teal-600">{routingQueriesPct.toFixed(1)}%</Metric>
        <Text className="mt-1 text-xs text-gray-500">
          of total calls (cost savings opportunity)
        </Text>
      </Card>

      <Card>
        <Text>Compression Ratio (Average)</Text>
        <Metric className="text-purple-600">{(compressionRatioAvg * 100).toFixed(0)}%</Metric>
        <Text className="mt-1 text-xs text-gray-500">
          of original tokens retained ({(100 - compressionRatioAvg * 100).toFixed(0)}% reduction)
        </Text>
      </Card>
    </div>
  )
}
