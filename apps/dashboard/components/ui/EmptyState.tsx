import Link from 'next/link'
import { type LucideIcon } from 'lucide-react'
import { type ReactNode } from 'react'

type EmptyStateProps = {
  icon?: LucideIcon
  title: string
  description: string
  action?: { label: string; href: string }
  children?: ReactNode
}

export function EmptyState({ icon: Icon, title, description, action, children }: EmptyStateProps) {
  return (
    <div
      className="flex flex-col items-center justify-center text-center px-6 py-14 md:py-16 rounded-2xl border border-dashed border-graphite-200/90 bg-canvas-50/50"
      role="status"
    >
      {Icon && (
        <div className="mb-4 flex h-11 w-11 items-center justify-center rounded-xl bg-graphite-100/80 text-graphite-500">
          <Icon size={20} strokeWidth={1.75} aria-hidden />
        </div>
      )}
      <h3 className="text-title-sm text-graphite-900">{title}</h3>
      <p className="mt-2 max-w-md text-body-sm text-graphite-500 leading-relaxed">{description}</p>
      {action && (
        <Link
          href={action.href}
          className="mt-6 inline-flex items-center justify-center rounded-full bg-graphite-950 px-5 py-2.5 text-sm font-medium text-white transition-colors duration-200 hover:bg-graphite-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500/40 focus-visible:ring-offset-2"
        >
          {action.label}
        </Link>
      )}
      {children}
    </div>
  )
}
