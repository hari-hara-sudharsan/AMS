'use client'

import { usePreviewRevision } from '@/lib/demo/PreviewPortfolioProvider'
import { previewKpis } from '@/lib/demo/responses'
import { PREVIEW_MONTHLY_SAVINGS, PREVIEW_SAVINGS_PCT } from '@/lib/demo/portfolio'
import { Surface } from '@/components/ui/Surface'
import { PreviewControlCenter } from './PreviewControlCenter'

export function PreviewOptimizeHero() {
  const revision = usePreviewRevision()
  void revision
  const kpis = previewKpis()
  const before = 148_400
  const after = kpis.monthlySpend

  return (
    <div className="space-y-6 mb-8">
      <Surface className="p-6">
        <p className="text-title-sm text-graphite-900">Portfolio optimization</p>
        <div className="mt-4 grid sm:grid-cols-3 gap-4 text-center">
          <div>
            <p className="text-caption text-graphite-500">Before</p>
            <p className="text-2xl font-semibold text-graphite-900">${(before / 1000).toFixed(1)}K</p>
            <p className="text-caption text-graphite-400">/ month</p>
          </div>
          <div>
            <p className="text-caption text-graphite-500">After</p>
            <p className="text-2xl font-semibold text-emerald-700">${(after / 1000).toFixed(1)}K</p>
            <p className="text-caption text-graphite-400">/ month</p>
          </div>
          <div>
            <p className="text-caption text-graphite-500">Savings</p>
            <p className="text-2xl font-semibold text-emerald-700">${(PREVIEW_MONTHLY_SAVINGS / 1000).toFixed(1)}K</p>
            <p className="text-caption text-emerald-600">{PREVIEW_SAVINGS_PCT.toFixed(1)}%</p>
          </div>
        </div>
      </Surface>
      <PreviewControlCenter compact />
    </div>
  )
}
