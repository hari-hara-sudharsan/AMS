import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import AdminPage from '@/app/admin/page'
import { api } from '@/lib/api'

// Mock the api module
vi.mock('@/lib/api', () => ({
  api: {
    metrics: {
      overview: vi.fn(),
      costTrendSeries: vi.fn(),
      costByFeature: vi.fn(),
      modelDistribution: vi.fn(),
      routingDistribution: vi.fn(),
      compressionStats: vi.fn(),
    },
    actionItems: {
      list: vi.fn(),
    },
    scheduler: {
      status: vi.fn(),
    },
  },
}))

// Mock next/navigation
vi.mock('next/navigation', () => ({
  usePathname: () => '/admin',
}))


const mockCostPerTask = {
  project: 'all', feature: 'all', window_from: '2024-01-01', window_to: '2024-01-08',
  cost_per_task_usd: 0.0042, total_cost_usd: 4.2, task_count: 1000, truncated: false,
}
const mockCostPerOutcome = {
  project: 'all', feature: 'all', window_from: '2024-01-01', window_to: '2024-01-08',
  cost_per_outcome_usd: 0.0050, successful_task_count: 800, task_count: 1000,
  outcome_threshold: 0.7, truncated: false,
}
const mockTailRisk = {
  project: 'all', feature: 'all', window_from: '2024-01-01', window_to: '2024-01-08',
  p50_cost_usd: 0.003, p95_cost_usd: 0.008, p99_cost_usd: 0.015, max_cost_usd: 0.05,
  tail_ratio: 5.0, p99_iterations: 10, tail_alert: false, guardrail_alert: false,
  tail_ratio_threshold: 10.0, task_count: 1000, truncated: false,
}
const mockTailRiskAlert = { ...mockTailRisk, tail_alert: true, tail_ratio: 12.5 }
const mockTrend = {
  project: 'all', feature: 'all', window_from: '2024-01-01', window_to: '2024-01-08',
  classification: 'HEALTHY' as const, cost_growth_pct: -5.2, usage_growth_pct: 15.0,
}

describe('AdminPage (UI-01)', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      json: vi.fn().mockResolvedValue({ projects: ['all'], features: [] }),
    }))
    vi.mocked(api.metrics.overview).mockResolvedValue({
      cost_per_task: mockCostPerTask,
      cost_per_outcome: mockCostPerOutcome,
      tail_risk: mockTailRisk,
      unit_trend: mockTrend,
    })
    vi.mocked(api.metrics.costTrendSeries).mockResolvedValue({ project: 'all', window_from: '', window_to: '', series: [] })
    vi.mocked(api.metrics.costByFeature).mockResolvedValue({ project: 'all', window_from: '', window_to: '', features: [] })
    vi.mocked(api.metrics.modelDistribution).mockResolvedValue({ project: 'all', window_from: '', window_to: '', models: [] })
    vi.mocked(api.metrics.routingDistribution).mockResolvedValue({
      project: 'all', feature: null, window_from: '', window_to: '', routing_distribution: [],
      total_calls: 0, total_cost_actual_usd: 0, total_cost_if_frontier_usd: 0,
      cost_savings_usd: 0, cost_savings_pct: 0, router_coverage_pct: 0, truncated: false,
    })
    vi.mocked(api.metrics.compressionStats).mockResolvedValue({
      project: 'all', window_from: '', window_to: '', compression_stats: [], total_calls: 0,
      eligible_calls: 0, compressed_calls: 0, eligibility_pct: 0, compression_coverage_pct: 0,
      avg_compression_ratio_overall: 0, total_tokens_saved: 0, cache_hit_rate_overall: 0, truncated: false,
    })
    vi.mocked(api.actionItems.list).mockResolvedValue({ items: [], total: 0 })
    vi.mocked(api.scheduler.status).mockResolvedValue({
      last_run_at: null,
      next_run_at: null,
      last_item_count: null,
      last_error: null,
    })
  })

  it('renders Platform Economics heading', async () => {
    render(<AdminPage />)
    await waitFor(() => {
      expect(screen.getByText('Platform Economics')).toBeInTheDocument()
    })
  })

  it('renders Refresh Data button with correct aria-label', async () => {
    render(<AdminPage />)
    await waitFor(() => {
      const btn = screen.getByRole('button', { name: /Refresh Data/i })
      expect(btn).toBeInTheDocument()
    })
  })

  it('renders KPI card with formatted cost-per-task value', async () => {
    render(<AdminPage />)
    await waitFor(() => {
      expect(screen.getByText('$0.0042')).toBeInTheDocument()
    })
  })

  it('does NOT render tail-risk alert Callout when tail_alert=false', async () => {
    render(<AdminPage />)
    await waitFor(() => {
      expect(screen.queryByText(/Tail-risk alert/i)).not.toBeInTheDocument()
    })
  })

  it('renders tail-risk alert Callout when tail_alert=true', async () => {
    vi.mocked(api.metrics.overview).mockResolvedValue({
      cost_per_task: mockCostPerTask,
      cost_per_outcome: mockCostPerOutcome,
      tail_risk: mockTailRiskAlert,
      unit_trend: mockTrend,
    })
    render(<AdminPage />)
    await waitFor(() => {
      expect(screen.getByText(/Tail-risk alert/i)).toBeInTheDocument()
    })
  })

  it('shows empty state when task_count=0', async () => {
    vi.mocked(api.metrics.overview).mockResolvedValue({
      cost_per_task: { ...mockCostPerTask, cost_per_task_usd: null, task_count: 0 },
      cost_per_outcome: mockCostPerOutcome,
      tail_risk: mockTailRisk,
      unit_trend: mockTrend,
    })
    render(<AdminPage />)
    await waitFor(() => {
      expect(screen.getByText('No data for this window')).toBeInTheDocument()
    })
  })

  it('shows error Callout on API failure', async () => {
    vi.mocked(api.metrics.overview).mockRejectedValue(new Error('Network error'))
    render(<AdminPage />)
    await waitFor(() => {
      expect(screen.getByText(/Failed to load metrics/i)).toBeInTheDocument()
    })
  })
})
