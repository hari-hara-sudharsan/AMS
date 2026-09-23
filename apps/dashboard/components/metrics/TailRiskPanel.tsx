'use client'
import { Card, Metric, Text, Flex, Callout } from '@tremor/react'
import type { TailRiskResponse } from '@/lib/types'

interface Props {
  data: TailRiskResponse | null
}

function fmtUsd(v: number | null | undefined): string {
  return v == null ? '—' : `$${v.toFixed(4)}`
}

export function TailRiskPanel({ data }: Props) {
  if (!data) return null

  return (
    <div className="space-y-4">
      {(data.tail_alert || data.guardrail_alert) && (
        <Callout color="red" title="Tail-risk alert">
          {data.guardrail_alert && (
            <span>
              Guardrail breach detected.{' '}
              {data.max_cost_usd != null && `Worst trace: ${fmtUsd(data.max_cost_usd)}. `}
              Review runaway traces and add a hard budget cap.
            </span>
          )}
          {!data.guardrail_alert && data.tail_ratio != null && (
            <span>
              P99/P50 ratio is {data.tail_ratio.toFixed(1)}× — above the {data.tail_ratio_threshold}× threshold.
              Review traces near {fmtUsd(data.p99_cost_usd)} cost.
            </span>
          )}
        </Callout>
      )}
      <Card>
        <Text className="mb-3 font-semibold">Tail-Risk Percentiles (per-task cost)</Text>
        <Flex className="gap-6">
          {[
            { label: 'P50', value: data.p50_cost_usd },
            { label: 'P95', value: data.p95_cost_usd },
            { label: 'P99', value: data.p99_cost_usd },
            { label: 'Max', value: data.max_cost_usd },
          ].map(({ label, value }) => (
            <div key={label} className="flex-1">
              <Text>{label}</Text>
              <Metric className="text-lg">{fmtUsd(value)}</Metric>
            </div>
          ))}
        </Flex>
        {data.tail_ratio != null && (
          <Text className="mt-3 text-xs text-gray-500">
            Tail ratio (P99/P50): {data.tail_ratio.toFixed(2)}× (threshold: {data.tail_ratio_threshold}×)
          </Text>
        )}
      </Card>
    </div>
  )
}
