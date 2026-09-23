import { type ReactNode } from 'react'
import { SectionHeader } from './SectionHeader'
import { Surface } from './Surface'

type DataTablePanelProps = {
  title: string
  description?: string
  action?: ReactNode
  footer?: ReactNode
  children: ReactNode
  padding?: 'none' | 'sm' | 'md'
}

/** Table section: title + scrollable table region. */
export function DataTablePanel({
  title,
  description,
  action,
  footer,
  children,
  padding = 'none',
}: DataTablePanelProps) {
  return (
    <Surface padding={padding} className="overflow-hidden min-w-0">
      <div className="px-4 md:px-5 pt-4 md:pt-5 pb-3">
        <SectionHeader title={title} description={description} action={action} className="mb-0" />
      </div>
      <div className="overflow-x-auto">{children}</div>
      {footer ? <div className="border-t border-graphite-100/90 px-4 md:px-5 py-3 bg-canvas-50/40">{footer}</div> : null}
    </Surface>
  )
}

export function DataTable({ children, className = '' }: { children: ReactNode; className?: string }) {
  return <table className={['ams-data-table', className].join(' ')}>{children}</table>
}
