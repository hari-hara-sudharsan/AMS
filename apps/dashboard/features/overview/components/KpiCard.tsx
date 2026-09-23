'use client'

/**
 * Tinted, deep-linkable KPI card (Figma screen-01).
 */
import { type LucideIcon } from 'lucide-react'
import { type ReactNode } from 'react'


// ────────────────────────────────────────────────────────────
// KpiCard — tinted, deep-linkable KPI card (Figma screen-01)
// ────────────────────────────────────────────────────────────
export function KpiCard({
  icon: Icon,
  label,
  tint,
  onClick,
  children,
}: {
  icon: LucideIcon
  label: string
  tint: string
  onClick: () => void
  children: ReactNode
}) {
  return (
    <button
      onClick={onClick}
      className={`p-5 text-left rounded-xl border shadow-sm transition-colors duration-150 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-300/70 ${tint}`}
    >
      <div className="flex items-center gap-1.5 mb-2 text-xs text-slate-500 uppercase tracking-wide font-medium">
        <Icon size={12} className="flex-shrink-0" />
        <span className="leading-none truncate">{label}</span>
      </div>
      {children}
    </button>
  )
}

// ────────────────────────────────────────────────────────────
// OpportunityRow — collapsed rule row (Figma screen-01)
// ────────────────────────────────────────────────────────────
