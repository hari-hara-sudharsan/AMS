'use client'
import { RefreshCw } from 'lucide-react'

interface Props {
  title: string
  description?: string
  isRefreshing: boolean
  onRefresh: () => void
}

export function PageHeader({ title, description, isRefreshing, onRefresh }: Props) {
  return (
    <header className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between pb-8 border-b border-graphite-200/70 mb-8">
      <div className="space-y-1.5">
        <h1 className="text-display-sm text-graphite-950 tracking-tight">{title}</h1>
        {description && (
          <p className="text-body-md text-graphite-500 max-w-xl">{description}</p>
        )}
      </div>
      <button
        type="button"
        disabled={isRefreshing}
        onClick={onRefresh}
        aria-label="Refresh data"
        className="inline-flex h-9 items-center gap-2 rounded-xl border border-graphite-200 bg-white px-4 text-sm font-medium text-graphite-700 shadow-ams-sm transition-colors duration-200 hover:bg-canvas-50 disabled:opacity-50 ams-focus-ring"
      >
        <RefreshCw size={15} className={isRefreshing ? 'animate-spin' : ''} aria-hidden />
        {isRefreshing ? 'Refreshing…' : 'Refresh'}
      </button>
    </header>
  )
}
