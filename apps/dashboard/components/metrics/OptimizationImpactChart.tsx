'use client'
import { AreaChart, Card, Text, Flex, Metric } from '@tremor/react'
import type { OptimizationImpactPoint } from '@/lib/types'

interface Props {
  data: OptimizationImpactPoint[]
}

const savingsFmt = (v: number) => `$${v.toFixed(4)}`

export function OptimizationImpactChart({ data }: Props) {
  if (!data.length) {
    return (
      <Card>
        <div className="flex h-56 flex-col items-center justify-center gap-2 text-gray-400">
          <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={1.5} stroke="currentColor" className="h-8 w-8">
            <path strokeLinecap="round" strokeLinejoin="round" d="M3 13.125C3 12.504 3.504 12 4.125 12h2.25c.621 0 1.125.504 1.125 1.125v6.75C7.5 20.496 6.996 21 6.375 21h-2.25A1.125 1.125 0 0 1 3 19.875v-6.75ZM9.75 8.625c0-.621.504-1.125 1.125-1.125h2.25c.621 0 1.125.504 1.125 1.125v11.25c0 .621-.504 1.125-1.125 1.125h-2.25a1.125 1.125 0 0 1-1.125-1.125V8.625ZM16.5 4.125c0-.621.504-1.125 1.125-1.125h2.25C20.496 3 21 3.504 21 4.125v15.75c0 .621-.504 1.125-1.125 1.125h-2.25a1.125 1.125 0 0 1-1.125-1.125V4.125Z" />
          </svg>
          <p className="text-sm font-medium">No optimization data for this window</p>
        </div>
      </Card>
    )
  }

  const totalRoutingSavings = data.reduce((s, p) => s + p.routing_savings_usd, 0)
  const totalCompressionSavings = data.reduce((s, p) => s + p.compression_savings_usd, 0)
  const totalSavings = totalRoutingSavings + totalCompressionSavings

  return (
    <Card>
      <Flex className="mb-4">
        <Text className="font-semibold">Daily Optimization Savings (Routing + Compression)</Text>
        <Flex className="gap-6 w-auto flex-wrap">
          <div className="text-right">
            <Text className="text-xs text-gray-500">Routing</Text>
            <Metric className="text-base text-teal-600">{savingsFmt(totalRoutingSavings)}</Metric>
          </div>
          <div className="text-right">
            <Text className="text-xs text-gray-500">Compression</Text>
            <Metric className="text-base text-purple-600">{savingsFmt(totalCompressionSavings)}</Metric>
          </div>
          <div className="text-right">
            <Text className="text-xs text-gray-500">Total Savings</Text>
            <Metric className="text-base text-emerald-600">{savingsFmt(totalSavings)}</Metric>
          </div>
        </Flex>
      </Flex>
      <AreaChart
        data={data}
        index="date"
        categories={['routing_savings_usd', 'compression_savings_usd']}
        colors={['teal', 'purple']}
        valueFormatter={savingsFmt}
        showAnimation={false}
        className="h-64"
        stack={true}
      />
    </Card>
  )
}
