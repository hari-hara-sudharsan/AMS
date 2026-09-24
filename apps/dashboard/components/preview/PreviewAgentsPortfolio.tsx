'use client'

import { useState } from 'react'
import { getPreviewState, type PreviewAgentRuntime } from '@/lib/demo/store'
import { usePreviewRevision } from '@/lib/demo/PreviewPortfolioProvider'
import { Surface } from '@/components/ui/Surface'
import { StatusBadge } from '@/components/ui/StatusBadge'
import { AgentRunDrawer } from './AgentRunDrawer'
import { WorkspaceActivityFeed } from './WorkspaceActivityFeed'

export function PreviewAgentsPortfolio() {
  const revision = usePreviewRevision()
  void revision
  const { agents } = getPreviewState()
  const [runAgent, setRunAgent] = useState<PreviewAgentRuntime | null>(null)

  return (
    <Surface className="p-5 space-y-4">
      <p className="text-title-sm text-graphite-900">Autonomous agents</p>
      <p className="text-caption text-graphite-500 max-w-2xl">
        Portfolio agents that evaluate spend, risk, routing, and governance — aligned with the same illustrative
        enterprise dataset shown across AMS.
      </p>
      <ul className="grid gap-3 md:grid-cols-2">
        {agents.map((a) => (
          <li
            key={a.id}
            className="rounded-xl border border-graphite-200/80 p-4 cursor-pointer hover:border-graphite-300 transition-colors"
            onClick={() => setRunAgent(a)}
            onKeyDown={(e) => e.key === 'Enter' && setRunAgent(a)}
            role="button"
            tabIndex={0}
          >
            <div className="flex items-center justify-between gap-2">
              <p className="text-sm font-semibold text-graphite-900">{a.name}</p>
              <StatusBadge tone={a.status === 'ACTIVE' ? 'success' : a.status === 'ALERT' ? 'danger' : 'neutral'}>
                {a.status}
              </StatusBadge>
            </div>
            <p className="mt-1 text-caption text-graphite-500">{a.objective}</p>
            <dl className="mt-3 grid grid-cols-2 gap-2 text-caption text-graphite-600">
              <div>
                <dt className="text-graphite-400">Last run</dt>
                <dd className="font-medium text-graphite-800">{a.lastRun}</dd>
              </div>
              <div>
                <dt className="text-graphite-400">Tasks evaluated</dt>
                <dd className="font-medium text-graphite-800">{a.tasksEvaluated.toLocaleString()}</dd>
              </div>
              <div>
                <dt className="text-graphite-400">Actions generated</dt>
                <dd className="font-medium text-graphite-800">{a.actionsGenerated}</dd>
              </div>
              <div>
                <dt className="text-graphite-400">Success rate</dt>
                <dd className="font-medium text-graphite-800">{a.successRatePct}%</dd>
              </div>
            </dl>
            {a.projectedSavingsMo != null && (
              <p className="mt-2 text-sm text-emerald-700">
                Projected savings · ${(a.projectedSavingsMo / 1000).toFixed(1)}K / month
              </p>
            )}
          </li>
        ))}
      </ul>
      <WorkspaceActivityFeed compact />
      <AgentRunDrawer agent={runAgent} open={!!runAgent} onClose={() => setRunAgent(null)} />
    </Surface>
  )
}
