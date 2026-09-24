'use client'

import { Dialog, DialogBackdrop, DialogPanel } from '@headlessui/react'
import type { PreviewPolicyEvaluation } from '@/lib/demo/store'
import { approveAndExecuteAction, getPreviewState } from '@/lib/demo/store'
import { StatusBadge } from '@/components/ui/StatusBadge'

export function GovernanceEvalDrawer({
  evaluation,
  open,
  onClose,
}: {
  evaluation: PreviewPolicyEvaluation | null
  open: boolean
  onClose: () => void
}) {
  if (!evaluation) return null
  const linked = getPreviewState().actionItems.find((i) => i.payload.recommendation_title?.includes('routing'))

  return (
    <Dialog open={open} onClose={onClose} className="relative z-50">
      <DialogBackdrop className="fixed inset-0 bg-graphite-950/30 backdrop-blur-sm" />
      <div className="fixed inset-0 flex items-center justify-center p-4">
        <DialogPanel className="w-full max-w-md rounded-2xl bg-white shadow-ams-lg p-6 space-y-4 text-sm">
          <div>
            <p className="text-caption text-graphite-500">Policy evaluation</p>
            <h2 className="text-title-sm text-graphite-950 mt-1">{evaluation.policy}</h2>
          </div>
          <div>
            <p className="text-caption text-graphite-500">Request</p>
            <p className="font-medium">{evaluation.requestLabel}</p>
          </div>
          <div>
            <p className="text-caption text-graphite-500">Decision</p>
            <StatusBadge tone={evaluation.result === 'PASS' ? 'success' : evaluation.result === 'FAIL' ? 'danger' : 'warning'}>
              {evaluation.result}
            </StatusBadge>
          </div>
          <div>
            <p className="text-caption text-graphite-500">Reason</p>
            <p className="text-graphite-700">
              {evaluation.result === 'PASS'
                ? 'Workload remains within budget and model allowlist constraints.'
                : 'Cost optimization policy requires human review before routing change is applied.'}
            </p>
          </div>
          {evaluation.result === 'REVIEW REQUIRED' && linked && (
            <button
              type="button"
              className="w-full rounded-xl bg-graphite-950 text-white py-2.5 text-sm font-medium"
              onClick={() => {
                approveAndExecuteAction(linked.id)
                onClose()
              }}
            >
              Approve linked recommendation
            </button>
          )}
          <button type="button" onClick={onClose} className="w-full rounded-xl border border-graphite-200 py-2.5 text-sm">
            Close
          </button>
        </DialogPanel>
      </div>
    </Dialog>
  )
}
