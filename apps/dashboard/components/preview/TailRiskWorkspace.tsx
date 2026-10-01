'use client'

import { useMemo, useState } from 'react'
import { PREVIEW_PROJECTS } from '@/lib/demo/portfolio'
import { getPreviewState } from '@/lib/demo/store'
import { mitigationForProject, projectRiskDrivers, projectRiskLevel } from '@/lib/demo/workspace'
import { previewKpis } from '@/lib/demo/responses'
import { usePreviewRevision } from '@/lib/demo/PreviewPortfolioProvider'
import { Surface } from '@/components/ui/Surface'
import { StatusBadge } from '@/components/ui/StatusBadge'
import { ProjectDetailDrawer } from './ProjectDetailDrawer'

export function TailRiskWorkspace({ projectFilter }: { projectFilter?: string }) {
  const revision = usePreviewRevision()
  void revision
  const state = getPreviewState()
  const kpis = previewKpis()
  const [detailKey, setDetailKey] = useState<string | null>(null)
  const [riskFilter, setRiskFilter] = useState<'ALL' | 'LOW' | 'MEDIUM' | 'HIGH'>('ALL')
  const [sort, setSort] = useState<'score' | 'spend'>('score')

  const rows = useMemo(() => {
    let list = PREVIEW_PROJECTS.map((p) => ({
      key: p.key,
      name: p.name,
      score: p.riskScore,
      level: projectRiskLevel(p.riskScore, state),
      spend: p.monthlyCostUsd,
      drivers: projectRiskDrivers(p, state),
      mitigation: mitigationForProject(p),
      trend: p.trendPct,
    }))
    if (projectFilter) list = list.filter((r) => r.key === projectFilter)
    if (riskFilter !== 'ALL') list = list.filter((r) => r.level === riskFilter)
    list.sort((a, b) => (sort === 'score' ? b.score - a.score : b.spend - a.spend))
    return list
  }, [state, projectFilter, riskFilter, sort, revision])

  return (
    <div className="space-y-6 mb-8">
      <Surface className="p-5">
        <p className="text-title-sm text-graphite-900">Portfolio tail risk</p>
        <p className="text-caption text-graphite-500 mt-1">Illustrative risk estimate based on the sample workload profile.</p>
        <div className="mt-4 grid grid-cols-2 md:grid-cols-4 gap-3 text-sm">
          <div><p className="text-graphite-500">Exposure</p><p className="font-semibold text-lg">{kpis.risk}</p></div>
          <div><p className="text-graphite-500">P95 cost (illustrative)</p><p className="font-semibold">${(kpis.costPer1k * 4.2).toFixed(2)}</p></div>
          <div><p className="text-graphite-500">Traffic volatility</p><p className="font-semibold">{state.scenario === 'traffic_spike' ? 'Elevated' : 'Normal'}</p></div>
          <div><p className="text-graphite-500">Budget breach est.</p><p className="font-semibold">{state.budgetBreachProject ? '12%' : '4%'}</p></div>
        </div>
      </Surface>

      <div className="flex flex-wrap gap-2 items-center">
        <span className="text-caption text-graphite-500">Risk</span>
        {(['ALL', 'LOW', 'MEDIUM', 'HIGH'] as const).map((r) => (
          <button
            key={r}
            type="button"
            onClick={() => setRiskFilter(r)}
            className={`px-3 py-1.5 rounded-lg text-xs font-medium border ${riskFilter === r ? 'bg-graphite-950 text-white border-graphite-950' : 'border-graphite-200'}`}
          >
            {r === 'ALL' ? 'All' : r}
          </button>
        ))}
        <button type="button" onClick={() => setSort(sort === 'score' ? 'spend' : 'score')} className="ml-auto text-xs text-accent-600 font-medium">
          Sort by {sort === 'score' ? 'spend' : 'risk score'}
        </button>
      </div>

      <Surface padding="none" className="overflow-hidden">
        <table className="ams-data-table w-full text-sm">
          <thead>
            <tr>
              <th className="text-left">Project</th>
              <th>Risk</th>
              <th className="text-right">Score</th>
              <th className="text-left">Drivers</th>
              <th className="text-left">Mitigation</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.key} className="cursor-pointer hover:bg-canvas-50" onClick={() => setDetailKey(r.key)}>
                <td className="font-medium">{r.name}</td>
                <td>
                  <StatusBadge tone={r.level === 'HIGH' ? 'danger' : r.level === 'LOW' ? 'success' : 'warning'}>{r.level}</StatusBadge>
                </td>
                <td className="text-right tabular-nums">{r.score}</td>
                <td className="text-graphite-600 max-w-[200px] truncate">{r.drivers.join(' · ')}</td>
                <td className="text-graphite-600">{r.mitigation}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Surface>

      <ProjectDetailDrawer projectKey={detailKey} open={!!detailKey} onClose={() => setDetailKey(null)} />
    </div>
  )
}
