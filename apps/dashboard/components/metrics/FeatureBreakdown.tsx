'use client'
import { BarChart, Card, Text, Table, TableHead, TableHeaderCell, TableBody, TableRow, TableCell } from '@tremor/react'
import type { FeatureBreakdownItem } from '@/lib/types'

interface Props {
  data: FeatureBreakdownItem[]
}

function fmtUsd(v: number) {
  if (v >= 1) return `$${v.toFixed(2)}`
  return `$${v.toFixed(4)}`
}

export function FeatureBreakdown({ data }: Props) {
  if (!data.length) {
    return (
      <Card>
        <div className="flex h-40 flex-col items-center justify-center gap-2 text-gray-400">
          <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={1.5} stroke="currentColor" className="h-7 w-7">
            <path strokeLinecap="round" strokeLinejoin="round" d="M9 19v-6a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h2a2 2 0 0 0 2-2Zm0 0V9a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v10m-6 0a2 2 0 0 0 2 2h2a2 2 0 0 0 2-2m0 0V5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-2a2 2 0 0 1-2-2Z" />
          </svg>
          <p className="text-sm font-medium">No feature data for this window</p>
        </div>
      </Card>
    )
  }

  return (
    <Card>
      <Text className="mb-4 font-semibold">Cost by Feature</Text>
      <BarChart
        data={data}
        index="feature"
        categories={['cost_usd']}
        colors={['blue']}
        valueFormatter={(v) => fmtUsd(v)}
        showAnimation={false}
        className="h-48"
      />
      <Table className="mt-4">
        <TableHead>
          <TableRow>
            <TableHeaderCell>Feature</TableHeaderCell>
            <TableHeaderCell className="text-right">Tasks</TableHeaderCell>
            <TableHeaderCell className="text-right">Cost</TableHeaderCell>
            <TableHeaderCell className="text-right">% of Total</TableHeaderCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {data.map((row) => (
            <TableRow key={row.feature}>
              <TableCell className="font-mono text-sm">{row.feature}</TableCell>
              <TableCell className="text-right">{row.task_count.toLocaleString()}</TableCell>
              <TableCell className="text-right">{fmtUsd(row.cost_usd)}</TableCell>
              <TableCell className="text-right">{row.pct_of_total.toFixed(1)}%</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </Card>
  )
}
