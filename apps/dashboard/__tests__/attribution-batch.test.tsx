import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import AttributionPage from '@/app/(demo)/attribution/page'
import { api } from '@/lib/api'
import type { AttributionBreakdownResponse } from '@/lib/types'

vi.mock('@/lib/api', () => ({
  api: {
    metrics: {
      attributionBreakdown: vi.fn(),
      attributionBreakdownBatch: vi.fn(),
      chargeback: vi.fn(),
      attributionTrend: vi.fn(),
      compliance: vi.fn(),
      complianceBatch: vi.fn(),
      agentGate: vi.fn(),
    },
  },
}))

const p1Breakdown: AttributionBreakdownResponse = {
  project: 'p1',
  window_from: '',
  window_to: '',
  total_cost_usd: 100,
  total_task_count: 10,
  dimensions: {
    team: [
      { tag_value: 'platform', spend_usd: 100, pct_of_total: 100, task_count: 10, cost_per_task: 10, avg_tokens_per_task: 50, mom_pct: null, badge: null },
    ],
    feature: [],
    environment: [],
    user_segment: [],
    agent_name: [],
    usecase: [],
  },
  heatmap: { rows: [], cols: [], spend: [], cost_per_task: [] },
  truncated: false,
}

describe('AttributionPage — "All Projects" batch fan-out', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    // Project picker resolves to two projects → triggers the All-Projects path.
    global.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.includes('/api/metrics/projects')) {
        return new Response(JSON.stringify({ projects: ['p1', 'p2'] }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      }
      return new Response(JSON.stringify({}), { status: 200, headers: { 'Content-Type': 'application/json' } })
    }) as typeof fetch
  })

  it('uses one aggregate endpoint request instead of a project fan-out', async () => {
    vi.mocked(api.metrics.attributionBreakdown).mockResolvedValue(p1Breakdown)

    render(<AttributionPage />)

    await waitFor(() => expect(api.metrics.attributionBreakdown).toHaveBeenCalledTimes(1))
    expect(api.metrics.attributionBreakdown).toHaveBeenCalledWith(
      expect.objectContaining({ project: 'all' }),
    )
    expect(api.metrics.attributionBreakdownBatch).not.toHaveBeenCalled()

    // p1's tag value renders; the errored p2 entry is simply absent (no crash).
    await waitFor(() => expect(screen.getByText('platform')).toBeInTheDocument())
    expect(screen.getByText('Cost Attribution')).toBeInTheDocument()
  })

  it('keeps the aggregate request when the picker lists multiple projects', async () => {
    vi.mocked(api.metrics.attributionBreakdown).mockResolvedValue(p1Breakdown)

    render(<AttributionPage />)

    await waitFor(() => expect(api.metrics.attributionBreakdown).toHaveBeenCalledTimes(1))
    expect(api.metrics.attributionBreakdown).toHaveBeenCalledWith(
      expect.objectContaining({ project: 'all' }),
    )
    expect(api.metrics.attributionBreakdownBatch).not.toHaveBeenCalled()
    await waitFor(() => expect(screen.getByText('platform')).toBeInTheDocument())
  })
})
