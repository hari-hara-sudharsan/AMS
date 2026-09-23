'use client'

/**
 * One optimization-opportunity row in the overview list.
 */
import { EFFORT_CHIP_CLASS, fmtUsd3, KIND_DISPLAY } from '../../../lib/format'
import { ChevronRight } from 'lucide-react'
import { KIND_ICON_FALLBACK, KIND_LUCIDE_ICON } from '../lib/constants'

export function OpportunityRow({
  kind,
  effort,
  annual,
  agentCount,
  onClick,
}: {
  kind: string
  effort: 'low' | 'medium' | 'high'
  annual: number
  agentCount: number
  onClick: () => void
}) {
  const Icon = KIND_LUCIDE_ICON[kind] ?? KIND_ICON_FALLBACK
  return (
    <button
      onClick={onClick}
      className="w-full flex items-center gap-3 rounded-lg border border-slate-200 bg-white px-3 py-3 text-left hover:border-slate-300 hover:bg-slate-50 transition-colors duration-150 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-300/70"
    >
      <span className="flex-shrink-0 flex items-center justify-center w-10 h-10 rounded-lg bg-slate-50 border border-slate-100 text-slate-500">
        <Icon size={16} />
      </span>
      <span className="flex-1 min-w-0">
        <span className="block text-sm font-semibold text-slate-800 truncate">
          {KIND_DISPLAY[kind] ?? kind}
        </span>
        <span className="block text-xs text-slate-400 truncate">
          {effort} effort · {agentCount} agents
        </span>
      </span>
      <span
        className={`text-xs font-medium px-2.5 py-0.5 rounded-full flex-shrink-0 ${
          EFFORT_CHIP_CLASS[effort]
        }`}
      >
        {effort} effort
      </span>
      <span className="text-sm font-bold text-slate-900 tabular-nums flex-shrink-0 w-24 text-right">
        {annual > 0 ? (
          <>
            {fmtUsd3(annual)}
            <span className="text-xs text-slate-400 font-normal">/yr</span>
          </>
        ) : (
          <span className="text-slate-300">—</span>
        )}
      </span>
      <ChevronRight size={16} className="text-slate-300 flex-shrink-0" />
    </button>
  )
}

// ────────────────────────────────────────────────────────────
// Main page
// ────────────────────────────────────────────────────────────
