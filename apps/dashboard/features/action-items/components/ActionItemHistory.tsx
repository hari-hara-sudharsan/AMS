'use client'
import { Table, TableHead, TableHeaderCell, TableBody, TableRow, TableCell, Badge } from '@tremor/react'
import { RotateCcw, Undo2 } from 'lucide-react'
import type { ActionItemRow } from '@/lib/types'

interface Props {
  items: ActionItemRow[]
  onRevert?: (item: ActionItemRow) => void
  /** Return a dismissed item to the open list. Only offered for status='dismissed'. */
  onReopen?: (item: ActionItemRow) => void
  inFlight?: Record<string, boolean>
}

const STATUS_COLORS: Record<string, 'emerald' | 'gray' | 'orange' | 'blue'> = {
  open: 'blue',
  applied: 'emerald',
  dismissed: 'gray',
  reverted: 'orange',
}

const KIND_LABELS: Record<string, string> = {
  model_downgrade: 'Model Downgrade',
  prompt_compress: 'Prompt Compression',
  batch_candidate: 'Batch Candidate',
  runaway_risk: 'Runaway Risk',
  governance_gap: 'Governance Gap',
  untagged_spend: 'Untagged Spend',
  enable_cache: 'Enable Cache',
  cache_drift: 'Cache Drift',
}

function fmtSavings(v: number | null): string {
  if (v == null) return '—'
  return `$${v.toLocaleString(undefined, { maximumFractionDigits: 0 })}/yr`
}

function fmtTs(s: string | null): string {
  if (!s) return '—'
  return new Date(s).toLocaleString(undefined, { dateStyle: 'short', timeStyle: 'short' })
}

export function ActionItemHistory({ items, onRevert, onReopen, inFlight = {} }: Props) {
  if (!items.length) {
    return (
      <div className="mt-4 flex flex-col items-center gap-2 py-12 text-gray-400">
        <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={1.5} stroke="currentColor" className="h-8 w-8">
          <path strokeLinecap="round" strokeLinejoin="round" d="M12 6v6h4.5m4.5 0a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z" />
        </svg>
        <p className="text-sm font-medium">No resolved action items yet</p>
        <p className="text-xs">Applied and dismissed items appear here</p>
      </div>
    )
  }

  return (
    <Table>
      <TableHead>
        <TableRow>
          <TableHeaderCell>Kind</TableHeaderCell>
          <TableHeaderCell>Status</TableHeaderCell>
          <TableHeaderCell className="text-right">Savings</TableHeaderCell>
          <TableHeaderCell className="text-right">Created</TableHeaderCell>
          <TableHeaderCell className="text-right">Resolved</TableHeaderCell>
          <TableHeaderCell />
        </TableRow>
      </TableHead>
      <TableBody>
        {items.map((item) => (
          <TableRow key={item.id} className="hover:bg-gray-50">
            <TableCell className="font-mono text-sm">{KIND_LABELS[item.kind] ?? item.kind}</TableCell>
            <TableCell>
              <Badge color={STATUS_COLORS[item.status] ?? 'gray'}>{item.status}</Badge>
            </TableCell>
            <TableCell className="text-right">{fmtSavings(item.est_savings_usd_yr)}</TableCell>
            <TableCell className="text-right text-xs text-gray-500">{fmtTs(item.created_at)}</TableCell>
            <TableCell className="text-right text-xs text-gray-500">{fmtTs(item.resolved_at)}</TableCell>
            <TableCell className="text-right">
              {item.status === 'applied' && onRevert && (
                <button
                  disabled={!!inFlight[item.id]}
                  onClick={() => onRevert(item)}
                  className="inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs font-medium text-red-600 border border-red-200 hover:bg-red-50 active:scale-95 transition-all disabled:opacity-50"
                >
                  <RotateCcw className="h-3 w-3" />
                  Revert
                </button>
              )}
              {item.status === 'dismissed' && onReopen && (
                <button
                  disabled={!!inFlight[item.id]}
                  onClick={() => onReopen(item)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-600 transition-all hover:bg-slate-50 active:scale-95 disabled:opacity-50"
                >
                  <Undo2 className="h-3 w-3" />
                  Reopen
                </button>
              )}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}
