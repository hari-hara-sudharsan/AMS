'use client'

import { Dialog, DialogBackdrop, DialogPanel } from '@headlessui/react'
import { findProject } from '@/lib/demo/workspace'
import { budgetUtilization, projectRiskDrivers, projectRiskLevel } from '@/lib/demo/workspace'
import { getPreviewState } from '@/lib/demo/store'
import { usePreviewRevision } from '@/lib/demo/PreviewPortfolioProvider'
import { StatusBadge } from '@/components/ui/StatusBadge'

export function ProjectDetailDrawer({
  projectKey,
  open,
  onClose,
}: {
  projectKey: string | null
  open: boolean
  onClose: () => void
}) {
  const revision = usePreviewRevision()
  void revision
  const state = getPreviewState()
  const p = projectKey ? findProject(projectKey) : undefined
  if (!p) return null

  const util = budgetUtilization(p, state)
  const risk = projectRiskLevel(p.riskScore, state)
  const drivers = projectRiskDrivers(p, state)

  return (
    <Dialog open={open} onClose={onClose} className="relative z-50">
      <DialogBackdrop className="fixed inset-0 bg-graphite-950/30 backdrop-blur-sm" />
      <div className="fixed inset-0 flex justify-end">
        <DialogPanel className="w-full max-w-lg h-full bg-white shadow-ams-lg flex flex-col overflow-hidden">
          <div className="px-6 py-5 border-b border-graphite-100">
            <p className="text-caption text-graphite-500">Project</p>
            <h2 className="text-title-md text-graphite-950 mt-1">{p.name}</h2>
            <p className="text-caption text-graphite-500 mt-1">{p.team} · {p.owner}</p>
          </div>
          <div className="flex-1 overflow-y-auto px-6 py-5 space-y-6 text-sm">
            <section>
              <p className="text-caption font-semibold text-graphite-400 uppercase tracking-wide">Overview</p>
              <dl className="mt-2 grid grid-cols-2 gap-3">
                <div><dt className="text-graphite-500">Monthly spend</dt><dd className="font-semibold">${p.monthlyCostUsd.toLocaleString()}</dd></div>
                <div><dt className="text-graphite-500">Requests</dt><dd className="font-semibold">{p.requests.toLocaleString()}</dd></div>
                <div><dt className="text-graphite-500">Budget utilization</dt><dd className="font-semibold">{util}%</dd></div>
                <div><dt className="text-graphite-500">Primary model</dt><dd className="font-semibold">{p.primaryModel}</dd></div>
              </dl>
            </section>
            <section>
              <p className="text-caption font-semibold text-graphite-400 uppercase tracking-wide">Performance</p>
              <dl className="mt-2 grid grid-cols-2 gap-3">
                <div><dt className="text-graphite-500">P95 latency</dt><dd>{p.latencyP95Ms} ms</dd></div>
                <div><dt className="text-graphite-500">Error rate</dt><dd>{p.errorRatePct}%</dd></div>
                <div><dt className="text-graphite-500">Cache hit</dt><dd>{p.cacheHitPct}%</dd></div>
                <div><dt className="text-graphite-500">Efficiency</dt><dd>{p.efficiencyScore}</dd></div>
              </dl>
            </section>
            <section>
              <p className="text-caption font-semibold text-graphite-400 uppercase tracking-wide">Optimization</p>
              <p className="mt-2 text-emerald-700 font-medium">${p.optimizationUsdMo.toLocaleString()} / month opportunity</p>
            </section>
            <section>
              <p className="text-caption font-semibold text-graphite-400 uppercase tracking-wide">Risk</p>
              <div className="mt-2 flex items-center gap-2">
                <StatusBadge tone={risk === 'HIGH' ? 'danger' : risk === 'LOW' ? 'success' : 'warning'}>{risk}</StatusBadge>
                <span className="text-graphite-500">Score {p.riskScore}</span>
              </div>
              <ul className="mt-2 list-disc pl-5 text-graphite-600 space-y-1">
                {drivers.map((d) => <li key={d}>{d}</li>)}
              </ul>
              <p className="mt-2 text-caption text-graphite-400">Illustrative risk estimate based on the sample workload profile.</p>
            </section>
          </div>
          <div className="px-6 py-4 border-t border-graphite-100">
            <button type="button" onClick={onClose} className="w-full rounded-xl border border-graphite-200 py-2.5 text-sm font-medium">
              Close
            </button>
          </div>
        </DialogPanel>
      </div>
    </Dialog>
  )
}
