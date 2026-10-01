'use client'

import { getPreviewState } from '@/lib/demo/store'
import { usePreviewRevision } from '@/lib/demo/PreviewPortfolioProvider'
import { Surface } from '@/components/ui/Surface'

export function WorkspaceActivityFeed({ compact = false }: { compact?: boolean }) {
  const revision = usePreviewRevision()
  void revision
  const { activity } = getPreviewState()

  return (
    <Surface className={compact ? 'p-4' : 'p-5'}>
      <p className="text-title-sm text-graphite-900">Activity</p>
      {!compact && (
        <p className="mt-1 text-caption text-graphite-500">Recent agent and approval events across the portfolio.</p>
      )}
      <ul className="mt-3 space-y-2 max-h-64 overflow-y-auto thin-scrollbar">
        {activity.map((a) => (
          <li key={a.id} className="flex gap-3 text-sm border-b border-graphite-100/80 pb-2 last:border-0">
            <span className="text-caption text-graphite-400 tabular-nums w-12 shrink-0">{a.timeLabel}</span>
            <span className="text-graphite-800">
              <span className="font-medium">{a.actor}</span> {a.message}
            </span>
          </li>
        ))}
      </ul>
    </Surface>
  )
}
