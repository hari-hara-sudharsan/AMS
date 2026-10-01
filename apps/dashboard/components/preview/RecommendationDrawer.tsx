'use client'

import { Dialog, DialogBackdrop, DialogPanel } from '@headlessui/react'
import { approveAndExecuteAction, getPreviewState, rejectPreviewAction } from '@/lib/demo/store'
import { findProjectById } from '@/lib/demo/workspace'
import { usePreviewRevision } from '@/lib/demo/PreviewPortfolioProvider'
import { StatusBadge } from '@/components/ui/StatusBadge'

export function RecommendationDrawer({
  actionId,
  open,
  onClose,
}: {
  actionId: string | null
  open: boolean
  onClose: () => void
}) {
  const revision = usePreviewRevision()
  void revision
  const item = actionId ? getPreviewState().actionItems.find((i) => i.id === actionId) : undefined
  if (!item) return null

  const project = item.project_id ? findProjectById(item.project_id) : undefined
  const monthly = item.payload.monthly_savings_usd ?? 0
  const stage = item.payload.preview_stage ?? 'pending'

  return (
    <Dialog open={open} onClose={onClose} className="relative z-50">
      <DialogBackdrop className="fixed inset-0 bg-graphite-950/30 backdrop-blur-sm" />
      <div className="fixed inset-0 flex justify-end">
        <DialogPanel className="w-full max-w-lg h-full bg-white shadow-ams-lg flex flex-col">
          <div className="px-6 py-5 border-b border-graphite-100">
            <p className="text-caption text-graphite-500">Recommendation</p>
            <h2 className="text-title-md text-graphite-950 mt-1">{item.payload.recommendation_title ?? item.kind}</h2>
            <p className="text-caption text-graphite-500 mt-1">{project?.name}</p>
          </div>
          <div className="flex-1 overflow-y-auto px-6 py-5 space-y-4 text-sm">
            <div className="flex gap-2">
              <StatusBadge tone="neutral">Stage · {stage}</StatusBadge>
              {item.payload.preview_priority && (
                <StatusBadge tone={item.payload.preview_priority === 'HIGH' ? 'danger' : 'warning'}>
                  {item.payload.preview_priority}
                </StatusBadge>
              )}
            </div>
            <p className="text-graphite-700">{(item.scope as { rationale?: string }).rationale}</p>
            <div>
              <p className="text-caption text-graphite-500">Current configuration</p>
              <p className="font-medium">{(item.scope as { model?: string }).model ?? project?.primaryModel ?? '—'}</p>
            </div>
            <div>
              <p className="text-caption text-graphite-500">Recommended configuration</p>
              <p className="font-medium">{(item.scope as { recommended_model?: string }).recommended_model ?? 'Optimized routing / cache policy'}</p>
            </div>
            {monthly > 0 && (
              <p className="text-emerald-700 font-semibold">Expected impact · ${monthly.toLocaleString()} / month</p>
            )}
            <p className="text-caption text-graphite-500">Policy · {item.quality_risk === 'eval_required' ? 'Review required before execution' : 'PASS'}</p>
          </div>
          {stage === 'pending' && item.status === 'open' && (
            <div className="px-6 py-4 border-t border-graphite-100 flex gap-2">
              <button
                type="button"
                className="flex-1 rounded-xl bg-graphite-950 text-white py-2.5 text-sm font-medium"
                onClick={() => {
                  approveAndExecuteAction(item.id)
                  onClose()
                }}
              >
                Approve
              </button>
              <button
                type="button"
                className="flex-1 rounded-xl border border-graphite-200 py-2.5 text-sm"
                onClick={() => {
                  rejectPreviewAction(item.id)
                  onClose()
                }}
              >
                Reject
              </button>
            </div>
          )}
        </DialogPanel>
      </div>
    </Dialog>
  )
}
