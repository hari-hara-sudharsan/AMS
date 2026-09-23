import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { TailRiskPanel } from '@/components/metrics/TailRiskPanel'
import type { TailRiskResponse } from '@/lib/types'

const baseTailRisk: TailRiskResponse = {
  project: 'test', feature: 'all', window_from: '', window_to: '',
  p50_cost_usd: 0.002, p95_cost_usd: 0.006, p99_cost_usd: 0.010, max_cost_usd: 0.025,
  tail_ratio: 5.0, p99_iterations: 8, tail_alert: false, guardrail_alert: false,
  tail_ratio_threshold: 10.0, task_count: 500, truncated: false,
}

describe('TailRiskPanel (UI-02)', () => {
  it('renders nothing when data is null', () => {
    const { container } = render(<TailRiskPanel data={null} />)
    expect(container.firstChild).toBeNull()
  })

  it('renders P50/P95/P99/Max labels', () => {
    render(<TailRiskPanel data={baseTailRisk} />)
    expect(screen.getByText('P50')).toBeInTheDocument()
    expect(screen.getByText('P95')).toBeInTheDocument()
    expect(screen.getByText('P99')).toBeInTheDocument()
    expect(screen.getByText('Max')).toBeInTheDocument()
  })

  it('does NOT render tail-risk alert when tail_alert=false', () => {
    render(<TailRiskPanel data={baseTailRisk} />)
    expect(screen.queryByText(/Tail-risk alert/i)).not.toBeInTheDocument()
  })

  it('renders red Callout when tail_alert=true', () => {
    render(<TailRiskPanel data={{ ...baseTailRisk, tail_alert: true, tail_ratio: 12.5 }} />)
    expect(screen.getByText(/Tail-risk alert/i)).toBeInTheDocument()
    expect(screen.getByText(/12\.5×/)).toBeInTheDocument()
  })

  it('renders red Callout when guardrail_alert=true even if tail_alert=false', () => {
    render(<TailRiskPanel data={{ ...baseTailRisk, guardrail_alert: true }} />)
    expect(screen.getByText(/Tail-risk alert/i)).toBeInTheDocument()
  })
})
