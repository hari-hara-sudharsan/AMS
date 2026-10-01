import { describe, it, expect, beforeEach } from 'vitest'
import { buildOverviewV2, previewKpis } from '../lib/demo/responses'
import { applyPreviewOptimization, createInitialPreviewState, getPreviewState, resetPreviewState } from '../lib/demo/store'
import { PREVIEW_MONTHLY_SPEND_BASE, PREVIEW_MONTHLY_SPEND_OPTIMIZED, PREVIEW_MONTHLY_SAVINGS } from '../lib/demo/portfolio'

describe('preview portfolio', () => {
  beforeEach(() => {
    resetPreviewState()
  })

  it('starts from deterministic baseline spend', () => {
    const kpis = previewKpis()
    expect(kpis.monthlySpend).toBe(PREVIEW_MONTHLY_SPEND_BASE)
    expect(kpis.pendingActions).toBe(7)
    expect(kpis.risk).toBe('MEDIUM')
  })

  it('applies optimization consistently', () => {
    applyPreviewOptimization()
    const kpis = previewKpis()
    expect(kpis.monthlySpend).toBe(PREVIEW_MONTHLY_SPEND_OPTIMIZED)
    expect(kpis.savingsOpportunity).toBe(PREVIEW_MONTHLY_SAVINGS)
    expect(kpis.risk).toBe('LOW')
    const overview = buildOverviewV2({ project: '' })
    expect(overview.cost_per_task.total_cost_usd).toBe(PREVIEW_MONTHLY_SPEND_OPTIMIZED)
  })

  it('keeps action items in shared store', () => {
    expect(getPreviewState().actionItems.length).toBeGreaterThanOrEqual(7)
    expect(createInitialPreviewState().actionItems.length).toBe(7)
  })
})
