import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import TierAutoDistributionPanel from '@/components/metrics/TierAutoDistributionPanel'
import type { TierAutoDistributionResponse } from '@/lib/types'

const WINDOW = { from: '2026-07-09T00:00:00Z', to: '2026-07-10T00:00:00Z' }

const baseResponse: TierAutoDistributionResponse = {
  project: 'test-project',
  feature: null,
  window_from: WINDOW.from,
  window_to: WINDOW.to,
  total_tier_auto_calls: 10,
  quality_routed_calls: 8,
  fallback_calls: 2,
  tiers: [
    { tier: 'tier-high', call_count: 2, pct_calls: 20.0, avg_router_score: 0.81 },
    { tier: 'tier-mid',  call_count: 4, pct_calls: 40.0, avg_router_score: 0.48 },
    { tier: 'tier-low',  call_count: 2, pct_calls: 20.0, avg_router_score: 0.12 },
    { tier: 'fallback',  call_count: 2, pct_calls: 20.0, avg_router_score: 0.0 },
  ],
  avg_router_score: 0.47,
  truncated: false,
}

function mockFetchWith(payload: TierAutoDistributionResponse) {
  vi.stubGlobal('fetch', vi.fn(async () => ({
    ok: true,
    json: async () => payload,
    text: async () => JSON.stringify(payload),
  })))
}

describe('TierAutoDistributionPanel', () => {
  beforeEach(() => {
    mockFetchWith(baseResponse)
  })
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('renders per-tier counts and percentages', async () => {
    render(<TierAutoDistributionPanel project="test-project" {...WINDOW} />)
    await waitFor(() => {
      expect(screen.getByText('tier-high')).toBeInTheDocument()
    })
    expect(screen.getByText('tier-mid')).toBeInTheDocument()
    expect(screen.getByText('tier-low')).toBeInTheDocument()
    expect(screen.getByText('fallback (load-balanced)')).toBeInTheDocument()
    expect(screen.getByText('4 · 40.0%')).toBeInTheDocument()
  })

  it('renders summary strip with totals and avg score', async () => {
    render(<TierAutoDistributionPanel project="test-project" {...WINDOW} />)
    await waitFor(() => {
      expect(screen.getByText('tier-auto calls')).toBeInTheDocument()
    })
    expect(screen.getByText('10')).toBeInTheDocument()
    expect(screen.getByText('Quality-routed')).toBeInTheDocument()
    expect(screen.getByText('0.47')).toBeInTheDocument()
  })

  it('mentions fallback calls when present', async () => {
    render(<TierAutoDistributionPanel project="test-project" {...WINDOW} />)
    await waitFor(() => {
      expect(screen.getByText(/2 calls fell back to load-balanced routing/)).toBeInTheDocument()
    })
  })

  it('requests the economics BFF route with project + window', async () => {
    render(<TierAutoDistributionPanel project="test-project" {...WINDOW} />)
    await waitFor(() => {
      expect(fetch).toHaveBeenCalled()
    })
    const url = String(vi.mocked(fetch).mock.calls[0][0])
    expect(url).toContain('/api/metrics/tier-auto-distribution')
    expect(url).toContain('project=test-project')
    expect(url).toContain('from=')
    expect(url).toContain('to=')
  })

  it('aggregates across projects when project is empty (All Projects)', async () => {
    render(
      <TierAutoDistributionPanel
        project=""
        projects={['proj-a', 'proj-b']}
        {...WINDOW}
      />
    )
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledTimes(2)
    })
    const urls = vi.mocked(fetch).mock.calls.map(c => String(c[0]))
    expect(urls.some(u => u.includes('project=proj-a'))).toBe(true)
    expect(urls.some(u => u.includes('project=proj-b'))).toBe(true)
    // Both projects return baseResponse (10 calls each) -> merged total 20
    await waitFor(() => {
      expect(screen.getByText('20')).toBeInTheDocument()
    })
  })

  it('shows empty state when there is no tier-auto traffic', async () => {
    mockFetchWith({ ...baseResponse, total_tier_auto_calls: 0, quality_routed_calls: 0, fallback_calls: 0, tiers: [], avg_router_score: null })
    render(<TierAutoDistributionPanel project="test-project" {...WINDOW} />)
    await waitFor(() => {
      expect(screen.getByText(/No tier-auto traffic in this window/)).toBeInTheDocument()
    })
  })

  it('does not fetch when no project selected and project list is empty', () => {
    render(<TierAutoDistributionPanel project="" projects={[]} {...WINDOW} />)
    expect(fetch).not.toHaveBeenCalled()
    expect(screen.getByText(/No tier-auto traffic in this window/)).toBeInTheDocument()
  })

  it('shows the zero/empty state (never an error banner) when all fetches fail', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 504, json: async () => ({ error: 'upstream timeout' }), text: async () => JSON.stringify({ error: 'upstream timeout' }) })))
    render(<TierAutoDistributionPanel project="test-project" {...WINDOW} />)
    await waitFor(() => {
      expect(screen.getByText(/No tier-auto traffic in this window/)).toBeInTheDocument()
    })
    expect(screen.queryByText(/Failed to load/)).not.toBeInTheDocument()
  })

  it('shows truncation warning when the trace scan ceiling was hit', async () => {
    mockFetchWith({ ...baseResponse, truncated: true })
    render(<TierAutoDistributionPanel project="test-project" {...WINDOW} />)
    await waitFor(() => {
      expect(screen.getByText(/1000-trace scan ceiling/)).toBeInTheDocument()
    })
  })
})
