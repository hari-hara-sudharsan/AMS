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
  tint = 'bg-white/95 hover:bg-white',
  onClick,
  children,
}: {
  icon: LucideIcon
  label: string
  tint?: string
  onClick: () => void
  children: ReactNode
}) {
  return (
    <button
      onClick={onClick}
      type="button"
      className={`p-5 md:p-6 text-left rounded-2xl border border-graphite-200/70 shadow-ams-sm transition-all duration-200 hover:shadow-ams-md focus:outline-none focus-visible:ring-2 focus-visible:ring-accent-500/35 ${tint}`}
    >
      <div className="flex items-center gap-1.5 mb-3 text-[11px] text-graphite-500 uppercase tracking-[0.1em] font-medium">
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
