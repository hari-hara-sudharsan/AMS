'use client'
import { Card, Metric, Text } from '@tremor/react'
import type { ActionItemRow } from '@/lib/types'
import { effectiveSavingsYr } from '@/lib/savings'

interface Props {
  items: ActionItemRow[]
}

function fmtSavings(v: number): string {
  if (v >= 1000) return `$${(v / 1000).toFixed(1)}K/yr`
  return `$${v.toLocaleString(undefined, { maximumFractionDigits: 0 })}/yr`
}

export function SavingsKpiCard({ items }: Props) {
  const openItems = items.filter(i => i.status === 'open')
  const totalSavings = openItems.reduce((sum, i) => sum + effectiveSavingsYr(i), 0)

  return (
    <Card>
      <Text>Estimated Annual Savings Available</Text>
      <Metric className="text-emerald-600">{fmtSavings(totalSavings)}</Metric>
      <Text className="mt-1 text-xs text-gray-500">
        across {openItems.length} open action item{openItems.length !== 1 ? 's' : ''}
      </Text>
    </Card>
  )
}
