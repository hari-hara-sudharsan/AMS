'use client'

import { getPreviewState, rejectPreviewAction } from '@/lib/demo/store'
import { usePreviewRevision } from '@/lib/demo/PreviewPortfolioProvider'
import { Surface } from '@/components/ui/Surface'
import { StatusBadge } from '@/components/ui/StatusBadge'
import { useState } from 'react'
import type { PreviewPolicyEvaluation } from '@/lib/demo/store'
import { approveAndExecuteAction } from '@/lib/demo/store'
import { GovernanceEvalDrawer } from './GovernanceEvalDrawer'

export function PreviewGovernancePanel() {
  const revision = usePreviewRevision()
  const { policies, policyEvaluations, actionItems } = getPreviewState()
  void revision
  const [evalOpen, setEvalOpen] = useState<PreviewPolicyEvaluation | null>(null)
  const open = actionItems.filter((i) => i.status === 'open')

  return (
    <div className="space-y-6">
      <Surface className="p-5 space-y-4">
        <p className="text-title-sm text-graphite-900">Policy controls</p>
        <ul className="divide-y divide-graphite-100">
          {policies.map((p) => (
            <li key={p.id} className="flex items-center justify-between py-3 text-sm">
              <span className="text-graphite-700">{p.label}</span>
              <span className="font-medium text-graphite-900">{p.value}</span>
            </li>
          ))}
        </ul>
      </Surface>

      <Surface className="p-5 space-y-4">
        <p className="text-title-sm text-graphite-900">Policy evaluation</p>
        <div className="space-y-3">
          {policyEvaluations.map((e) => (
            <div
              key={e.id}
              className="rounded-xl border border-graphite-200/80 p-4 cursor-pointer hover:bg-canvas-50"
              onClick={() => setEvalOpen(e)}
              onKeyDown={(ev) => ev.key === 'Enter' && setEvalOpen(e)}
              role="button"
              tabIndex={0}
            >
              <p className="text-caption text-graphite-500 uppercase tracking-wide">Request</p>
              <p className="text-sm font-medium text-graphite-900">{e.requestLabel}</p>
              <p className="mt-2 text-caption text-graphite-500">Policy · {e.policy}</p>
              <div className="mt-2">
                <StatusBadge tone={e.result === 'PASS' ? 'success' : e.result === 'FAIL' ? 'danger' : 'warning'}>
                  {e.result}
                </StatusBadge>
              </div>
            </div>
          ))}
        </div>
      </Surface>

      <Surface className="p-5 space-y-4">
        <p className="text-title-sm text-graphite-900">Approval queue</p>
        <ul className="space-y-3">
          {open.map((item) => {
            const monthly = item.payload.monthly_savings_usd ?? 0
            const title = item.payload.recommendation_title ?? item.kind
            const priority = item.payload.preview_priority ?? 'MEDIUM'
            const stage = item.payload.preview_stage ?? 'pending'
            return (
              <li key={item.id} className="rounded-xl border border-graphite-200/80 p-4">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <StatusBadge tone={priority === 'HIGH' ? 'danger' : priority === 'LOW' ? 'neutral' : 'warning'}>
                      {priority}
                    </StatusBadge>
                    <p className="mt-2 text-sm font-semibold text-graphite-900">{title}</p>
                    <p className="text-caption text-graphite-500">{(item.scope as { agent_name?: string }).agent_name}</p>
                    {monthly > 0 && (
                      <p className="mt-1 text-sm text-emerald-700">Projected savings · ${monthly.toLocaleString()}/month</p>
                    )}
                    <p className="mt-1 text-caption text-graphite-400 capitalize">Status · {stage}</p>
                  </div>
                  {stage === 'pending' && (
                    <div className="flex gap-2">
                      <button
                        type="button"
                        className="rounded-lg bg-graphite-950 px-3 py-1.5 text-xs font-medium text-white"
                        onClick={() => approveAndExecuteAction(item.id)}
                      >
                        Approve
                      </button>
                      <button
                        type="button"
                        className="rounded-lg border border-graphite-200 px-3 py-1.5 text-xs font-medium text-graphite-600"
                        onClick={() => rejectPreviewAction(item.id)}
                      >
                        Reject
                      </button>
                    </div>
                  )}
                </div>
              </li>
            )
          })}
        </ul>
      </Surface>
      <GovernanceEvalDrawer evaluation={evalOpen} open={!!evalOpen} onClose={() => setEvalOpen(null)} />
    </div>
  )
}
