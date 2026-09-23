import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import TeamPage from '@/app/team/[project]/page'
import { api } from '@/lib/api'

vi.mock('@/lib/api', () => ({
  api: {
    metrics: {
      overview: vi.fn(),
    },
    actionItems: {
      list: vi.fn(),
    },
    scheduler: {
      status: vi.fn(),
    },
  },
}))

vi.mock('next/navigation', () => ({
  usePathname: () => '/team/checkout',
  useRouter: () => ({ push: vi.fn() }),
}))


// Mock React.use to unwrap the params Promise synchronously in tests
vi.mock('react', async () => {
  const actual = await vi.importActual('react')
  return {
    ...actual,
    use: (promise: Promise<unknown>) => {
      // In test context, params is passed as a resolved Promise
      if (promise && typeof promise.then === 'function') {
        // Return the resolved value synchronously for testing
        // This works because we pass Promise.resolve({ project: 'checkout' })
        let value: unknown
        ;(promise as Promise<unknown>).then((v) => { value = v })
        return value ?? { project: 'checkout' }
      }
      return promise
    },
  }
})

const mockParams = Promise.resolve({ project: 'checkout' })

const mockCostPerTask = {
  project: 'checkout', feature: 'all', window_from: '', window_to: '',
  cost_per_task_usd: 0.0038, total_cost_usd: 3.8, task_count: 1000, truncated: false,
}
const mockCostPerOutcome = {
  project: 'checkout', feature: 'all', window_from: '', window_to: '',
  cost_per_outcome_usd: 0.0045, successful_task_count: 800,
  task_count: 1000, outcome_threshold: 0.7, truncated: false,
}
const mockTailRiskAlert = {
  project: 'checkout', feature: 'all', window_from: '', window_to: '',
  p50_cost_usd: 0.003, p95_cost_usd: 0.008, p99_cost_usd: 0.036, max_cost_usd: 0.05,
  tail_ratio: 12.0, p99_iterations: 15, tail_alert: true, guardrail_alert: false,
  tail_ratio_threshold: 10.0, task_count: 1000, truncated: false,
}
const mockTailRiskOk = { ...mockTailRiskAlert, tail_alert: false, guardrail_alert: false, tail_ratio: 2.0 }
const mockTrend = {
  project: 'checkout', feature: 'all', window_from: '', window_to: '',
  classification: 'HEALTHY' as const, cost_growth_pct: -3.0, usage_growth_pct: 10.0,
}

const mockOverview = {
  cost_per_task: mockCostPerTask,
  cost_per_outcome: mockCostPerOutcome,
  tail_risk: mockTailRiskOk,
  unit_trend: mockTrend,
}

describe('TeamPage (UI-02)', () => {
  beforeEach(() => {
    vi.mocked(api.metrics.overview).mockResolvedValue(mockOverview)
    vi.mocked(api.actionItems.list).mockResolvedValue({ items: [], total: 0 })
    vi.mocked(api.scheduler.status).mockResolvedValue({
      last_run_at: null,
      next_run_at: null,
      last_item_count: null,
      last_error: null,
    })
  })

  it('renders [project] Economics heading with project slug', async () => {
    render(<TeamPage params={mockParams} />)
    await waitFor(() => {
      expect(screen.getByText(/checkout Economics/i)).toBeInTheDocument()
    })
  })

  it('calls api.metrics.overview with project scoped to url slug', async () => {
    render(<TeamPage params={mockParams} />)
    await waitFor(() => {
      expect(vi.mocked(api.metrics.overview)).toHaveBeenCalledWith(
        expect.objectContaining({ project: 'checkout' })
      )
    })
  })

  it('shows open action item count badge when items exist', async () => {
    const openItems = [
      { id: '1', project_id: 'checkout', kind: 'runaway_risk', scope: {}, est_savings_usd_yr: 100, quality_risk: 'none', status: 'open', payload: {}, created_at: null, resolved_at: null },
      { id: '2', project_id: 'checkout', kind: 'untagged_spend', scope: {}, est_savings_usd_yr: 50, quality_risk: 'none', status: 'open', payload: {}, created_at: null, resolved_at: null },
      { id: '3', project_id: 'checkout', kind: 'enable_cache', scope: {}, est_savings_usd_yr: 200, quality_risk: 'none', status: 'open', payload: {}, created_at: null, resolved_at: null },
    ]
    vi.mocked(api.actionItems.list).mockResolvedValue({ items: openItems, total: 3 })

    render(<TeamPage params={mockParams} />)
    await waitFor(() => {
      expect(screen.getByText(/3 open items/i)).toBeInTheDocument()
    })
  })

  it('renders tail-risk alert Callout when tail_alert=true', async () => {
    vi.mocked(api.metrics.overview).mockResolvedValue({
      ...mockOverview,
      tail_risk: mockTailRiskAlert,
    })
    render(<TeamPage params={mockParams} />)
    await waitFor(() => {
      expect(screen.getByText(/Tail-risk alert/i)).toBeInTheDocument()
    })
  })

  it('does not show open items badge when no open items', async () => {
    vi.mocked(api.actionItems.list).mockResolvedValue({
      items: [{ id: '1', project_id: 'checkout', kind: 'enable_cache', scope: {}, est_savings_usd_yr: null, quality_risk: 'none', status: 'dismissed', payload: {}, created_at: null, resolved_at: null }],
      total: 1,
    })

    render(<TeamPage params={mockParams} />)
    await waitFor(() => {
      expect(screen.queryByText(/open item/i)).not.toBeInTheDocument()
    })
  })
})
