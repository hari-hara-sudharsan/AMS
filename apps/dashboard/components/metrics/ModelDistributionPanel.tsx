'use client'
import { Card, Text, Table, TableHead, TableHeaderCell, TableBody, TableRow, TableCell } from '@tremor/react'
import type { ModelDistributionItem } from '@/lib/types'

interface Props {
  data: ModelDistributionItem[]
}

function fmtUsd(v: number) {
  if (v >= 1) return `$${v.toFixed(2)}`
  return `$${v.toFixed(4)}`
}

export function ModelDistributionPanel({ data }: Props) {
  if (!data.length) {
    return (
      <Card>
        <div className="flex h-48 flex-col items-center justify-center gap-2 text-gray-400">
          <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={1.5} stroke="currentColor" className="h-8 w-8">
            <path strokeLinecap="round" strokeLinejoin="round" d="M3.75 3v11.25A2.25 2.25 0 0 0 6 16.5h2.25M3.75 3h-1.5m1.5 0h16.5m0 0h1.5m-1.5 0v11.25A2.25 2.25 0 0 1 18 16.5h-2.25m-7.5 0h7.5m-7.5 0-1 3m8.5-3 1 3m0 0 .5 1.5m-.5-1.5h-9.5m0 0-.5 1.5M9 11.25v1.5M12 9v3.75m3-6v6" />
          </svg>
          <p className="text-sm font-medium">No model data for this window</p>
          <p className="text-xs text-gray-400">Observations not yet available</p>
        </div>
      </Card>
    )
  }

  const totalCalls = data.reduce((s, r) => s + r.call_count, 0)

  return (
    <Card>
      <Text className="mb-4 font-semibold">Model Distribution</Text>
      <Table>
        <TableHead>
          <TableRow>
            <TableHeaderCell>Model</TableHeaderCell>
            <TableHeaderCell className="text-right">Calls</TableHeaderCell>
            <TableHeaderCell className="text-right">Cost</TableHeaderCell>
            <TableHeaderCell className="text-right">% calls</TableHeaderCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {data.map((row) => (
            <TableRow key={row.model}>
              <TableCell className="font-mono text-sm">{row.model}</TableCell>
              <TableCell className="text-right">{row.call_count.toLocaleString()}</TableCell>
              <TableCell className="text-right">{fmtUsd(row.cost_usd)}</TableCell>
              <TableCell className="text-right">{row.pct_calls.toFixed(1)}%</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <Text className="mt-2 text-xs text-gray-400">{totalCalls.toLocaleString()} total generation calls</Text>
    </Card>
  )
}
