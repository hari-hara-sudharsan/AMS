'use client'

import { useEffect } from 'react'
import { dismissNotification, getPreviewState } from '@/lib/demo/store'
import { usePreviewRevision } from '@/lib/demo/PreviewPortfolioProvider'
import { X } from 'lucide-react'

export function WorkspaceToastHost() {
  const revision = usePreviewRevision()
  const { notifications } = getPreviewState()
  void revision

  useEffect(() => {
    if (notifications.length === 0) return
    const t = setTimeout(() => {
      const latest = getPreviewState().notifications[0]
      if (latest) dismissNotification(latest.id)
    }, 5200)
    return () => clearTimeout(t)
  }, [notifications, revision])

  if (notifications.length === 0) return null

  return (
    <div className="fixed top-16 right-4 z-[60] flex flex-col gap-2 max-w-sm w-full pointer-events-none">
      {notifications.map((n) => (
        <div
          key={n.id}
          role="status"
          className={[
            'pointer-events-auto rounded-xl border px-4 py-3 shadow-ams-md text-sm flex items-start gap-2',
            n.tone === 'success' ? 'border-emerald-200 bg-emerald-50 text-emerald-900' : '',
            n.tone === 'warning' ? 'border-amber-200 bg-amber-50 text-amber-900' : '',
            n.tone === 'info' ? 'border-graphite-200 bg-white text-graphite-800' : '',
          ].join(' ')}
        >
          <span className="flex-1">{n.message}</span>
          <button
            type="button"
            className="text-graphite-400 hover:text-graphite-700"
            onClick={() => dismissNotification(n.id)}
            aria-label="Dismiss"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      ))}
    </div>
  )
}
