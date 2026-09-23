import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, act, fireEvent } from '@testing-library/react'
import OverviewPage from '@/app/(demo)/overview/page'
import { api } from '@/lib/api'

vi.mock('@/lib/api', () => ({
  api: {
    metrics: {
      overviewV2: vi.fn(),
      sync: vi.fn(),
      refreshStatus: vi.fn(),
    },
    actionItems: {
      list: vi.fn(),
    },
    controlPlane: {
      listBudgets: vi.fn(),
    },
  },
}))

const { pushMock } = vi.hoisted(() => ({ pushMock: vi.fn() }))

vi.mock('@/lib/ProjectContext', () => ({
  useProject: () => ({
    project: '',
    projects: [],
    projectMap: {},
    // The application provides this after localStorage hydration. This isolated
    // page test must model that ready state so data-loading effects can run.
    hydrated: true,
    setProject: vi.fn(),
  }),
}))

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: pushMock }),
  useSearchParams: () => new URLSearchParams(),
}))

vi.mock('recharts', () => ({
  ResponsiveContainer: ({ children }: { children?: React.ReactNode }) => <div>{children}</div>,
  ComposedChart: ({ children }: { children?: React.ReactNode }) => <div>{children}</div>,
  Area: () => null,
  CartesianGrid: () => null,
  Line: () => null,
  XAxis: () => null,
  YAxis: () => null,
  Tooltip: () => null,
  PieChart: ({ children }: { children?: React.ReactNode }) => <div>{children}</div>,
  Pie: () => null,
}))

const mockOverview = {
  cost_per_task: {
    project: 'all',
    feature: 'all',
    window_from: '2026-06-17T00:00:00.000Z',
    window_to: '2026-06-24T00:00:00.000Z',
    cost_per_task_usd: 10,
    total_cost_usd: 300,
    task_count: 30,
    truncated: false,
  },
  unit_trend: {
    project: 'all',
    feature: 'all',
    window_from: '2026-06-17T00:00:00.000Z',
    window_to: '2026-06-24T00:00:00.000Z',
    classification: 'HEALTHY',
    cost_growth_pct: 15,
    usage_growth_pct: 4,
    truncated: false,
  },
  tag_compliance: {
    project: 'all',
    window_from: '2026-06-17T00:00:00.000Z',
    window_to: '2026-06-24T00:00:00.000Z',
    total_task_count: 30,
    tagged_task_count: 24,
    untagged_task_count: 6,
    tagged_pct: 80,
    untagged_pct: 20,
    total_cost_usd: 300,
    tagged_cost_usd: 240,
    dark_spend_usd: 60,
    dark_spend_pct: 20,
    by_team: [{ team: 'platform', cost_usd: 120, task_count: 12, pct_of_total: 40, tagged_pct: 100 }],
    by_agent: [{ agent_name: 'assistant-1', cost_usd: 180, task_count: 18, tagged_pct: 100 }],
    by_environment: [{ environment: 'prod', cost_usd: 300, task_count: 30, pct_of_total: 100 }],
    truncated: false,
  },
  guardrail_coverage: {
    project: 'all',
    window_from: '2026-06-17T00:00:00.000Z',
    window_to: '2026-06-24T00:00:00.000Z',
    agents: [
      { agent_name: 'assistant-1', cost_usd: 180, risk_level: 'HIGH', guardrail_count: 0 },
      { agent_name: 'assistant-2', cost_usd: 120, risk_level: 'LOW', guardrail_count: 1 },
    ],
    total_agents: 2,
    agents_with_breaches: 1,
    coverage_pct: 50,
    truncated: false,
  },
  action_items: {
    items: [
      {
        id: 'a1',
        project_id: 'all',
        kind: 'model_downgrade',
        scope: {},
        est_savings_usd_yr: 1200,
        quality_risk: 'none',
        status: 'open',
        payload: {},
        created_at: null,
        resolved_at: null,
      },
    ],
    total: 1,
  },
  model_distribution: {
    project: 'all',
    window_from: '2026-06-17T00:00:00.000Z',
    window_to: '2026-06-24T00:00:00.000Z',
    models: [
      { model: 'gemini/gemini-3.1-pro-preview', call_count: 10, cost_usd: 210, pct_calls: 33.3 },
      { model: 'gpt-3.5-turbo', call_count: 20, cost_usd: 90, pct_calls: 66.7 },
    ],
  },
  trend_series: {
    project: 'all',
    window_from: '2026-06-17T00:00:00.000Z',
    window_to: '2026-06-24T00:00:00.000Z',
    series: [{ date: '2026-06-24', cost_usd: 300, task_count: 30, token_count: 12345 }],
  },
  token_summary: {
    project: 'all',
    window_from: '2026-06-17T00:00:00.000Z',
    window_to: '2026-06-24T00:00:00.000Z',
    total_tokens: 12345,
    input_tokens: 2345,
    output_tokens: 1000,
    in_out_ratio: 2.345,
    truncated: false,
  },
  tail_risk: {
    project: 'all',
    feature: 'all',
    window_from: '2026-06-17T00:00:00.000Z',
    window_to: '2026-06-24T00:00:00.000Z',
    p50_cost_usd: 1,
    p95_cost_usd: 2,
    p99_cost_usd: 12,
    max_cost_usd: 14,
    tail_ratio: 12,
    p99_iterations: 3,
    tail_alert: true,
    guardrail_alert: false,
    tail_ratio_threshold: 10,
    task_count: 30,
    guardrail_breach_count: 1,
    truncated: false,
  },
  compression_stats: {
    project: 'all',
    window_from: '2026-06-17T00:00:00.000Z',
    window_to: '2026-06-24T00:00:00.000Z',
    compression_stats: [],
    total_calls: 30,
    eligible_calls: 30,
    compressed_calls: 18,
    eligibility_pct: 100,
    compression_coverage_pct: 60,
    avg_compression_ratio_overall: 1.6,
    total_tokens_saved: 5000,
    cache_hit_rate_overall: 60,
    truncated: false,
    note: null,
  },
  budgets: [
    { scope_type: 'project', scope_value: 'all', period: 'month', limit_usd: 600, spent_usd: 300 },
    { scope_type: 'team', scope_value: 'platform', period: 'month', limit_usd: 200, spent_usd: 120 },
  ],
  freshness: {
    computed_at: '2026-06-24T18:15:00.000Z',
    source_watermark: '2026-06-24T18:00:00.000Z',
    age_seconds: 60,
    is_stale: false,
  },
}

const projectsResponse = {
  projects: ['all'],
  projectMap: { all: 'all' },
}

describe('OverviewPage', () => {
  beforeEach(() => {
    pushMock.mockReset()
    vi.mocked(api.metrics.overviewV2).mockResolvedValue(mockOverview as never)
    vi.mocked(api.metrics.sync).mockResolvedValue({ rows_synced: 0, targets: 0, windows: 0, snapshots_written: 0 } as never)
    // Kept as a fallback for overview responses from older deployments that do
    // not include their action-item snapshot.
    vi.mocked(api.actionItems.list).mockResolvedValue({
      items: [
        {
          id: 'a1', project_id: 'all', kind: 'model_downgrade', scope: {},
          est_savings_usd_yr: 1200, quality_risk: 'none', status: 'open',
          payload: {}, created_at: null, resolved_at: null,
        },
      ],
      total: 1,
    } as never)
    vi.mocked(api.controlPlane.listBudgets).mockResolvedValue([] as never)

    global.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.includes('/api/metrics/projects')) {
        return new Response(JSON.stringify(projectsResponse), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      }
      return new Response(JSON.stringify({}), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    }) as typeof fetch
  })

  it('renders live overview metrics from API data without hardcoded values', async () => {
    render(<OverviewPage />)

    await waitFor(() => expect(api.metrics.overviewV2).toHaveBeenCalled())
    expect(api.metrics.overviewV2).toHaveBeenCalledWith(
      expect.objectContaining({ window: '7d' }),
      expect.any(Object),
    )

    const hasText = (text: string) => {
      const matches = screen.getAllByText((_, element) => element?.textContent?.includes(text) ?? false)
      expect(matches.length).toBeGreaterThan(0)
      return matches[0]
    }

    await waitFor(() => expect(hasText('ANNUAL SAVINGS POTENTIAL')).toBeInTheDocument())

    expect(hasText('TOTAL SPEND')).toBeInTheDocument()
    expect(hasText('$300')).toBeInTheDocument()
    expect(hasText('$10')).toBeInTheDocument()
    // KPI card and opportunity row both show the annual figure directly (no
    // more /mo conversion — see 6b70fc5 "align dashboard metric windows and totals").
    expect(hasText('$1,200.00')).toBeInTheDocument()
    expect(hasText('/yr')).toBeInTheDocument()
    expect(hasText('Sync')).toBeInTheDocument()

    // 4th KPI card — Frontier Share (frontier 210 / total 300 = 70.0% from the
    // mocked model_distribution).
    expect(hasText('FRONTIER SHARE')).toBeInTheDocument()
    expect(hasText('70.0%')).toBeInTheDocument()

    // Opportunity row: rule name + "N agents" subline (no per-agent sub-rows),
    // effort pill, and $/mo. The single model_downgrade item groups into the
    // "LLM Routing & Model Tiering" row with 1 agent, low effort.
    expect(hasText('LLM Routing & Model Tiering')).toBeInTheDocument()
    expect(hasText('1 agents')).toBeInTheDocument()
    expect(hasText('low effort')).toBeInTheDocument()

    const syncButton = screen.getByRole('button', { name: /sync/i })
    await syncButton.click()
    await waitFor(() => expect(api.metrics.sync).toHaveBeenCalled())
  })

  it('opportunity row deep-links to the Optimize Hub lever (no expandable sub-rows)', async () => {
    render(<OverviewPage />)

    await waitFor(() => expect(api.metrics.overviewV2).toHaveBeenCalled())
    await waitFor(() =>
      expect(screen.getByText('LLM Routing & Model Tiering')).toBeInTheDocument(),
    )

    // Row is a single button/link — clicking navigates to /optimize?lever=<kind>
    // instead of expanding sub-rows or opening a modal.
    const row = screen.getByText('LLM Routing & Model Tiering').closest('button')
    expect(row).not.toBeNull()
    fireEvent.click(row as HTMLButtonElement)
    expect(pushMock).toHaveBeenCalledWith('/optimize?lever=model_downgrade')
  })

  it('Sync button: 202 {started} then polls refresh-status until the cycle completes', async () => {
    // 202 async contract: sync returns {status:'started'}; the cycle runs in the
    // background and we poll refresh-status until last_run_at advances / is_running
    // flips false.
    vi.mocked(api.metrics.sync).mockReset()
    vi.mocked(api.metrics.sync).mockResolvedValue({ status: 'started' } as never)
    vi.mocked(api.metrics.refreshStatus).mockReset()
    vi.mocked(api.metrics.refreshStatus)
      // baseline read taken before the sync fires
      .mockResolvedValueOnce({ last_run_at: 'T0', is_running: false, rows_synced: null, snapshots_written: null, duration_ms: null, error: null } as never)
      // poll #1: still running, same watermark → keep polling
      .mockResolvedValueOnce({ last_run_at: 'T0', is_running: true, rows_synced: null, snapshots_written: null, duration_ms: null, error: null } as never)
      // poll #2: finished, watermark advanced → done
      .mockResolvedValueOnce({ last_run_at: 'T1', is_running: false, rows_synced: 5, snapshots_written: 3, duration_ms: 100, error: null } as never)

    render(<OverviewPage />)
    await waitFor(() => expect(api.metrics.overviewV2).toHaveBeenCalled())

    const syncButton = screen.getByRole('button', { name: /sync/i })

    vi.useFakeTimers()
    try {
      await act(async () => { fireEvent.click(syncButton) })
      // flush the baseline refresh-status read + the sync call, reach first poll wait
      await act(async () => { await vi.advanceTimersByTimeAsync(0) })
      // poll #1 (running) then poll #2 (completed)
      await act(async () => { await vi.advanceTimersByTimeAsync(3000) })
      await act(async () => { await vi.advanceTimersByTimeAsync(3000) })
    } finally {
      vi.useRealTimers()
    }

    // baseline + at least the two polls that reach the completed watermark
    expect(vi.mocked(api.metrics.refreshStatus).mock.calls.length).toBeGreaterThanOrEqual(3)
    expect(api.metrics.sync).toHaveBeenCalledTimes(1)
    // Button returns to its idle label once polling resolves.
    expect(screen.getByRole('button', { name: /sync/i }).textContent).toContain('Sync')
  })

  it('Sync button: legacy synchronous 200 summary completes without polling (deploy skew)', async () => {
    // Old backend returns the full summary (no status field) → treated as already
    // complete, so refresh-status is never polled.
    vi.mocked(api.metrics.sync).mockReset()
    vi.mocked(api.metrics.sync).mockResolvedValue({ rows_synced: 1, targets: 1, windows: 1, snapshots_written: 1, duration_ms: 10, error: null } as never)
    vi.mocked(api.metrics.refreshStatus).mockReset()
    vi.mocked(api.metrics.refreshStatus).mockResolvedValue({ last_run_at: 'T0', is_running: false, rows_synced: null, snapshots_written: null, duration_ms: null, error: null } as never)

    render(<OverviewPage />)
    await waitFor(() => expect(api.metrics.overviewV2).toHaveBeenCalled())

    const syncButton = screen.getByRole('button', { name: /sync/i })
    await act(async () => { fireEvent.click(syncButton) })
    await waitFor(() => expect(api.metrics.sync).toHaveBeenCalled())

    // Only the pre-sync baseline read happens — no polling loop for the legacy shape.
    expect(vi.mocked(api.metrics.refreshStatus).mock.calls.length).toBeLessThanOrEqual(1)
  })
})
