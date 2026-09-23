import { type ReactNode } from 'react'

export function MetricLabel({ children }: { children: ReactNode }) {
  return (
    <p className="text-[11px] font-medium uppercase tracking-[0.12em] text-graphite-500">
      {children}
    </p>
  )
}

export function MetricValue({
  children,
  className = '',
}: {
  children: ReactNode
  className?: string
}) {
  return (
    <p
      className={`text-metric text-graphite-950 tabular-nums tracking-tight ${className}`}
    >
      {children}
    </p>
  )
}

export function MetricCaption({ children }: { children: ReactNode }) {
  return <p className="text-body-sm text-graphite-500 mt-1">{children}</p>
}
